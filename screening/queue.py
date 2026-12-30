"""A work queue in the database. Several workers can run safely at the same time."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from submissions.models import Submission

from .models import ScreeningJob

Status = Submission.Status
MAX_ATTEMPTS = 3
GAVE_UP = "Screening did not finish because of a technical problem. Your file is stored safely."


def set_status(job, status, **fields):
    for name, value in {"status": status, **fields}.items():
        setattr(job, name, value)
    job.save()
    Submission.objects.filter(pk=job.submission_id).update(status=status)


@transaction.atomic
def claim(kinds):
    """Take the oldest waiting job, or return None. Locked rows are left to other workers."""
    job = (
        ScreeningJob.objects.select_for_update(skip_locked=True, of=("self",))
        .select_related("submission")
        .filter(status=Status.QUEUED, submission__kind__in=kinds)
        .order_by("pk")
        .first()
    )
    if job:
        started = {"attempts": job.attempts + 1, "started_at": timezone.now()}
        set_status(job, Status.PROCESSING, error="", finished_at=None, **started)
    return job


def still_ours(job):
    """Lock the job again, or return None if it was handed to another worker meanwhile."""
    return (
        ScreeningJob.objects.select_for_update()
        .filter(pk=job.pk, status=Status.PROCESSING, attempts=job.attempts)
        .first()
    )


@transaction.atomic
def complete(job, save_result):
    current = still_ours(job)
    if current:
        save_result()
        set_status(current, Status.COMPLETE, finished_at=timezone.now())
    return bool(current)


@transaction.atomic
def fail(job, message):
    """The file itself is the problem, so trying again would not help."""
    current = still_ours(job)
    if current:
        set_status(current, Status.FAILED, error=message, finished_at=timezone.now())


@transaction.atomic
def retry_or_give_up(job):
    """Something unexpected happened, so try again a limited number of times."""
    current = still_ours(job)
    if current and current.attempts < MAX_ATTEMPTS:
        set_status(current, Status.QUEUED)
    elif current:
        set_status(current, Status.FAILED, error=GAVE_UP, finished_at=timezone.now())


def recover_abandoned():
    """Release jobs whose worker stopped in the middle, such as after a power cut."""
    longest = max(settings.SCREENING_TIMEOUT_SECONDS, settings.VIDEO_TIMEOUT_SECONDS)
    cutoff = timezone.now() - timedelta(seconds=longest + 300)
    stuck = ScreeningJob.objects.filter(status=Status.PROCESSING, started_at__lt=cutoff)
    for job in stuck:
        retry_or_give_up(job)
