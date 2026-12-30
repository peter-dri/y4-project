"""Screen one video: take frames, find faces and, only if a model is active, score them."""

import logging
import tempfile
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction

from . import mesonet
from .isolated import run_isolated
from .models import ModelVersion, VideoFrame, VideoResult

logger = logging.getLogger(__name__)


def detector_file():
    path = Path(settings.FACE_DETECTOR_FILE)
    return str(path) if path.is_file() else ""


def active_detector():
    """The active model with its weights and threshold, or None for manual review."""
    model = ModelVersion.objects.filter(type=ModelVersion.Type.VIDEO, active=True).first()
    if model is None:
        return None
    try:
        artifact = model.load()
    except ValueError as error:
        logger.error("No video scores: %s", error)
        return None
    return model, mesonet.unpack(artifact["weights"]), artifact["threshold"]


def score_frames(frames, images, weights, threshold):
    """Score every frame in place and return how many were scored and how many flagged."""
    for frame, image in zip(frames, images, strict=True):
        frame["faces"] = mesonet.score_faces(image, frame["faces"], weights)
        scores = [face["score"] for face in frame["faces"] if face["score"] is not None]
        frame["score"] = max(scores, default=None)
    values = [frame["score"] for frame in frames if frame["score"] is not None]
    return len(values), sum(value >= threshold for value in values)


def delete_images(names):
    for name in names:
        default_storage.delete(name)


def screen(submission):
    """Do the slow work now and return a function that saves the result."""
    minutes = settings.VIDEO_TIMEOUT_SECONDS / 60
    with tempfile.TemporaryDirectory() as folder:
        found = run_isolated(
            "screening.frames",
            submission.file.path,
            folder,
            detector_file(),
            str(settings.VIDEO_MAX_FRAMES),
            str(settings.MAX_VIDEO_SECONDS),
            timeout=settings.VIDEO_TIMEOUT_SECONDS,
            too_slow=f"This video took longer than {minutes:g} minutes to read. "
            "Export it at a lower resolution and submit it again.",
        )
        frames = found["frames"]
        images = [(Path(folder) / f"{n}.jpg").read_bytes() for n in range(1, len(frames) + 1)]

    searched = found["faces_searched"]
    values = {
        "mode": VideoResult.Mode.MANUAL,
        "seconds": found["seconds"],
        "frames_sampled": len(frames),
        "frames_with_faces": sum(bool(f["faces"]) for f in frames) if searched else None,
        "frames_scored": None,
        "frames_flagged": None,
        "threshold": None,
        "model_version": None,
    }
    if searched and (active := active_detector()):
        model, weights, threshold = active
        scored, flagged = score_frames(frames, images, weights, threshold)
        values |= {
            "mode": VideoResult.Mode.MODEL,
            "frames_scored": scored,
            "frames_flagged": flagged,
            "threshold": threshold,
            "model_version": model,
        }

    def save():
        written = []
        try:
            result, _ = VideoResult.objects.update_or_create(submission=submission, defaults=values)
            old = list(result.frames.values_list("image", flat=True))
            result.frames.all().delete()
            for number, (frame, image) in enumerate(zip(frames, images, strict=True), start=1):
                name = f"frames/{uuid.uuid4().hex}.jpg"
                written.append(default_storage.save(name, ContentFile(image)))
                VideoFrame.objects.create(result=result, number=number, image=written[-1], **frame)
        except BaseException:
            delete_images(written)
            raise
        transaction.on_commit(lambda: delete_images(old))

    return save
