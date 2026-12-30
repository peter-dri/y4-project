from django.db import models

from submissions.models import Submission


class ScreeningJob(models.Model):
    """One entry in the work queue per submission. Change its status only through queue.py."""

    submission = models.OneToOneField(Submission, on_delete=models.CASCADE, related_name="job")
    status = models.CharField(
        max_length=10, choices=Submission.Status, default=Submission.Status.QUEUED, db_index=True
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    # Shown to students and lecturers, so it must never contain technical details.
    error = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Job {self.pk}: {self.status}"


class TextResult(models.Model):
    class Warning(models.TextChoices):
        NO_TEXT = "no_text", "No readable text found"
        TOO_SHORT = "too_short", "Too short for a risk score"
        NOT_ENGLISH = "not_english", "This does not appear to be in English"

    submission = models.OneToOneField(
        Submission, on_delete=models.CASCADE, related_name="text_result"
    )
    extracted_text = models.TextField(blank=True)
    excluded = models.JSONField(default=list, blank=True)
    word_count = models.PositiveIntegerField()
    sentence_count = models.PositiveIntegerField()
    features = models.JSONField(default=dict, blank=True)
    features_version = models.PositiveSmallIntegerField()
    warnings = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Text result for submission {self.submission_id}"

    @property
    def can_be_scored(self):
        """Any warning, or a feature that could not be calculated, rules out a risk score."""
        return not self.warnings and bool(self.features) and None not in self.features.values()

    @property
    def warning_labels(self):
        return [self.Warning(code).label for code in self.warnings]
