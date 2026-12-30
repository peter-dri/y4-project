"""Who may see a report, decide on it, or submit again. Every view must use these."""

from audit.models import AuditEvent
from submissions.models import Submission

from .models import Reopening, Review


def can_open_report(user, submission):
    """The caller has already checked that the submission is visible to this person."""
    if user.role == user.Role.LECTURER:
        return True
    return user.role == user.Role.STUDENT and submission.reviews.exists()


def screening_finished(submission):
    return submission.status in (Submission.Status.COMPLETE, Submission.Status.FAILED)


def has_opened_report(lecturer, submission):
    """True only if they opened it after screening finished, when there was evidence to read."""
    return (
        screening_finished(submission)
        and AuditEvent.objects.filter(
            actor=lecturer,
            action=AuditEvent.Action.REPORT_VIEW,
            object_type=submission._meta.label,
            object_id=str(submission.pk),
            time__gte=submission.job.finished_at,
        ).exists()
    )


def is_closed(assignment, student):
    """A decision on any version closes resubmission until a lecturer reopens it."""
    mine = {"submission__assignment": assignment, "submission__student": student}
    decided = Review.objects.filter(**mine).values_list("time", flat=True).first()
    reopened = Reopening.objects.filter(**mine).values_list("time", flat=True).first()
    return decided is not None and (reopened is None or reopened < decided)
