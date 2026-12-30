from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.append_only import AppendOnlyModel
from units.models import Unit

from .validation import TEXT, VIDEO


class AssignmentQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self.filter(unit__in=Unit.objects.visible_to(user))


class Assignment(models.Model):
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="assignments")
    title = models.CharField(max_length=200)
    instructions = models.TextField(blank=True)
    due_at = models.DateTimeField("due")
    accepts_text = models.BooleanField("accept written work (PDF or DOCX)", default=True)
    accepts_video = models.BooleanField("accept video (MP4, MOV or WebM)", default=False)

    objects = AssignmentQuerySet.as_manager()

    class Meta:
        ordering = ["due_at", "pk"]
        constraints = [
            models.CheckConstraint(
                name="assignment_accepts_something",
                condition=Q(accepts_text=True) | Q(accepts_video=True),
                violation_error_message="Choose at least one type of work to accept.",
            )
        ]

    def __str__(self):
        return self.title

    @property
    def accepted_kinds(self):
        return {k for k, on in ((TEXT, self.accepts_text), (VIDEO, self.accepts_video)) if on}

    @property
    def is_past_due(self):
        return timezone.now() > self.due_at


class SubmissionQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Students see their own work, lecturers see work in their units, admins see none."""
        if not user.is_authenticated or not user.is_active:
            return self.none()
        if user.role == user.Role.STUDENT:
            return self.filter(student=user)
        if user.role == user.Role.LECTURER:
            return self.filter(assignment__in=Assignment.objects.visible_to(user))
        return self.none()


class Submission(models.Model):
    """One uploaded version. A resubmission is a new row; earlier rows are kept."""

    class Kind(models.TextChoices):
        TEXT = TEXT, "Written work"
        VIDEO = VIDEO, "Video"

    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting for screening"
        PROCESSING = "processing", "Being screened"
        COMPLETE = "complete", "Screening complete"
        FAILED = "failed", "Screening failed"

    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name="submissions")
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submissions"
    )
    file = models.FileField(max_length=200)
    original_filename = models.CharField(max_length=255)
    kind = models.CharField(max_length=10, choices=Kind)
    size = models.PositiveBigIntegerField()
    version = models.PositiveIntegerField()
    submitted_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED)

    objects = SubmissionQuerySet.as_manager()

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(
                fields=["assignment", "student", "version"], name="unique_submission_version"
            )
        ]

    def __str__(self):
        return f"Submission {self.pk}, version {self.version}"

    @property
    def is_late(self):
        return self.submitted_at > self.assignment.due_at

    @property
    def record(self):
        return SubmissionRecord.objects.filter(submission_id=self.pk).first()


class SubmissionRecord(AppendOnlyModel):
    """One link in the record chain. A database trigger also blocks changes.

    IDs are plain numbers, not foreign keys, so study data can later be deleted
    without touching the chain. No personal details belong here.
    """

    sequence = models.PositiveBigIntegerField(primary_key=True)
    submission_id = models.BigIntegerField(unique=True)
    student_pseudonym = models.CharField(max_length=64)
    assignment_id = models.BigIntegerField()
    file_sha256 = models.CharField(max_length=64)
    submitted_at = models.DateTimeField()
    # Unique, so two records can never follow the same one.
    previous_hash = models.CharField(max_length=64, unique=True)
    record_hash = models.CharField(max_length=64, unique=True)

    class Meta:
        ordering = ["sequence"]

    def __str__(self):
        return f"Record {self.sequence}"


class PurgeRecord(AppendOnlyModel):
    """Proof that a file was removed on purpose. Without one, a missing file is a problem."""

    submission_id = models.BigIntegerField(unique=True)
    admin = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
    time = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Purge of submission {self.submission_id}"
