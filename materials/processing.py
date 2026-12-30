"""Background steps for the worker: read new material, then compare submissions with it.

Slow work happens without holding any lock. Each step locks and checks again before it
saves, so a decision or a change to the materials in the meantime is never overwritten.
"""

import logging

import numpy as np
from django.db import DatabaseError, transaction
from django.db.models import Exists, F, OuterRef
from django.utils import timezone

from screening.extraction import ExtractionError
from screening.models import ScreeningJob, TextResult
from screening.text import extract_in_subprocess
from submissions.models import Submission

from . import embedding
from .models import CourseChunk, CourseMatch, CourseMaterial
from .passages import closest, split_passages

logger = logging.getLogger(__name__)

Status = CourseMaterial.Status
MAX_ATTEMPTS = 3
MAX_PASSAGES = 3000
GAVE_UP = "This file could not be prepared because of a technical problem."


def results_affected_by(material):
    """Undecided work that this material applies to. Decided reports never change."""
    results = TextResult.objects.filter(
        submission__assignment__unit=material.unit_id, submission__reviews=None
    )
    if material.assignment_id:
        results = results.filter(submission__assignment=material.assignment_id)
    return results


def request_comparison(material):
    ids = list(results_affected_by(material).values_list("pk", flat=True))
    TextResult.objects.filter(pk__in=ids).update(comparison_waiting=True)


def read_material(material):
    """Return the text, its passages and their embeddings."""
    text = extract_in_subprocess(material.file.path, prose_only=False)["text"]
    embedder = embedding.get_embedder()
    passages = split_passages(text, embedder.count_tokens)
    if not passages:
        raise ExtractionError("No readable text was found in this file.")
    if len(passages) > MAX_PASSAGES:
        raise ExtractionError("This file is too long. Upload only the parts the unit uses.")
    return text, passages, embedder.embed(passages), embedder.name


def finish_material(material, status, error="", content=None):
    with transaction.atomic():
        current = (
            CourseMaterial.objects.select_for_update()
            .filter(pk=material.pk, status=Status.WAITING, removed_at=None)
            .first()
        )
        if current is None:  # Removed, or finished by another worker.
            return
        current.status, current.error = status, error
        if content:
            current.extracted_text, passages, vectors, model = content
            CourseChunk.objects.bulk_create(
                CourseChunk(
                    material=current,
                    position=position,
                    text=passage,
                    embedding=vector.astype("<f4").tobytes(),
                    embedding_model=model,
                )
                for position, (passage, vector) in enumerate(
                    zip(passages, vectors, strict=True), start=1
                )
            )
        current.save()
        if status == Status.READY:
            request_comparison(current)


def prepare_next_material():
    """Prepare the oldest waiting material. Returns it, or None if there is nothing to do."""
    if not embedding.available():
        return None
    waiting = CourseMaterial.objects.filter(status=Status.WAITING, removed_at=None)
    material = waiting.order_by("pk").first()
    if material is None:
        return None
    if material.attempts >= MAX_ATTEMPTS:  # It stopped the worker each time.
        finish_material(material, Status.FAILED, GAVE_UP)
    else:
        CourseMaterial.objects.filter(pk=material.pk).update(attempts=F("attempts") + 1)
        try:
            finish_material(material, Status.READY, content=read_material(material))
        except ExtractionError as error:
            finish_material(material, Status.FAILED, str(error))
        except DatabaseError:
            raise
        except Exception as error:
            logger.error("Course material %s: %s", material.pk, type(error).__name__)
            if material.attempts + 1 >= MAX_ATTEMPTS:
                finish_material(material, Status.FAILED, GAVE_UP)
    material.refresh_from_db()
    return material


def find_matches(result, material_ids):
    """The closest passages as unsaved rows."""
    if not material_ids or not result.extracted_text:
        return []
    embedder = embedding.get_embedder()
    passages = split_passages(result.extracted_text, embedder.count_tokens)
    chunks = list(
        CourseChunk.objects.filter(
            material__in=material_ids, embedding_model=embedder.name
        ).values_list("pk", "embedding")
    )
    if not passages or not chunks:
        return []
    others = np.stack([np.frombuffer(vector, dtype="<f4") for _, vector in chunks])
    return [
        CourseMatch(
            result=result,
            submission_passage=passages[own],
            chunk_id=chunks[other][0],
            similarity=similarity,
        )
        for own, other, similarity in closest(embedder.embed(passages), others)
    ]


def material_ids_for(submission):
    usable = CourseMaterial.objects.usable_for(submission.assignment)
    return sorted(usable.values_list("pk", flat=True))


def save_comparison(result, material_ids, matches):
    """Save the outcome. A count of None means that the comparison did not work."""
    with transaction.atomic():
        # The same lock as recording a decision, so the evidence cannot change under it.
        submission = Submission.objects.select_for_update().filter(pk=result.submission_id).first()
        if submission is None:  # Purged meanwhile.
            return
        current = TextResult.objects.select_for_update().get(pk=result.pk)
        if submission.reviews.exists():
            TextResult.objects.filter(pk=result.pk).update(comparison_waiting=False)
            return
        if material_ids is not None and material_ids != material_ids_for(submission):
            return  # The materials changed meanwhile, so it stays waiting.
        if current.extracted_text != result.extracted_text:
            return
        changed = bool(matches) or current.matches.exists()
        current.matches.all().delete()
        CourseMatch.objects.bulk_create(matches)
        current.comparison_waiting = False
        current.compared_materials = None if material_ids is None else len(material_ids)
        current.save(update_fields=["comparison_waiting", "compared_materials"])
        if changed:  # Lecturers must open the report again before deciding.
            ScreeningJob.objects.filter(submission=submission).update(finished_at=timezone.now())


def compare_next_result():
    """Compare the oldest waiting submission. Returns its result, or None."""
    waiting = TextResult.objects.filter(comparison_waiting=True)
    if not embedding.available():
        # Work without any material needs no model, so only that can be finished.
        same_unit = CourseMaterial.objects.filter(
            unit=OuterRef("submission__assignment__unit"), status=Status.READY, removed_at=None
        )
        waiting = waiting.exclude(Exists(same_unit))
    result = waiting.select_related("submission__assignment").order_by("pk").first()
    if result is None:
        return None
    try:
        material_ids = material_ids_for(result.submission)
        matches = find_matches(result, material_ids)
    except DatabaseError:
        raise
    except Exception as error:
        logger.error("Comparing submission %s: %s", result.submission_id, type(error).__name__)
        material_ids, matches = None, []
    save_comparison(result, material_ids, matches)
    return result
