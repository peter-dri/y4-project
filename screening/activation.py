import logging

from django.db import transaction
from django.utils import timezone

from submissions.models import Submission

from . import features, scoring
from .models import ModelVersion, ScreeningJob, TextResult

logger = logging.getLogger(__name__)


def active_model():
    return ModelVersion.objects.filter(type=ModelVersion.Type.TEXT, active=True).first()


def score_fields(values, scorable):
    """Fields to save with a result. All empty when there is no usable model or text."""
    empty = {"risk_score": None, "contributions": {}, "model_version": None}
    model = active_model()
    if model is None or not scorable:
        return empty
    try:
        artifact = model.load()
    except ValueError as error:
        logger.error("No risk score: %s", error)
        return empty
    if artifact["features_version"] != features.VERSION:
        return empty
    risk, parts = scoring.score(artifact["model"], values)
    return {"risk_score": risk, "contributions": parts, "model_version": model}


@transaction.atomic
def activate(model):
    artifact = model.load()
    if artifact["features_version"] != features.VERSION:
        raise ValueError("This model was trained with an older version of the features.")
    ModelVersion.objects.filter(type=model.type, active=True).update(active=False)
    model.active = True
    model.save(update_fields=["active"])


def rescore_undecided():
    """Score earlier work with the active model. Anything already decided stays as it was."""
    count = 0
    waiting = TextResult.objects.filter(
        submission__reviews=None, features_version=features.VERSION
    ).values_list("submission_id", flat=True)
    for submission_id in list(waiting):
        with transaction.atomic():
            # The same lock as recording a decision, so the evidence cannot change under it.
            submission = Submission.objects.select_for_update().get(pk=submission_id)
            if submission.reviews.exists():
                continue
            result = submission.text_result
            scores = score_fields(result.features, result.can_be_scored)
            for name, value in scores.items():
                setattr(result, name, value)
            result.save(update_fields=list(scores))
            # Lecturers must open the changed report again before deciding.
            ScreeningJob.objects.filter(submission=submission).update(finished_at=timezone.now())
            count += result.risk_score is not None
    return count
