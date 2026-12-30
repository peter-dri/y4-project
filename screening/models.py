import hashlib
import json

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
    # All three are empty together. A score is never saved without its explanation.
    risk_score = models.FloatField(null=True, blank=True)
    contributions = models.JSONField(default=dict, blank=True)
    model_version = models.ForeignKey(
        "ModelVersion", null=True, blank=True, on_delete=models.PROTECT, related_name="results"
    )
    # Course-material comparison runs after screening. The count is empty until it has worked.
    comparison_waiting = models.BooleanField(default=True, db_index=True)
    compared_materials = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="score_has_model",
                condition=models.Q(risk_score=None, model_version=None)
                | models.Q(risk_score__range=(0, 100), model_version__isnull=False),
            )
        ]

    def __str__(self):
        return f"Text result for submission {self.submission_id}"

    @property
    def can_be_scored(self):
        """Any warning, or a feature that could not be calculated, rules out a risk score."""
        return not self.warnings and bool(self.features) and None not in self.features.values()

    @property
    def warning_labels(self):
        return [self.Warning(code).label for code in self.warnings]


class ModelVersion(models.Model):
    """A trained model. The artifact holds the scaler, coefficients, threshold and ranges."""

    class Type(models.TextChoices):
        TEXT = "text", "Text"
        VIDEO = "video", "Video"

    type = models.CharField(max_length=10, choices=Type)
    version = models.CharField(max_length=50, unique=True)
    trained_at = models.DateTimeField()
    configuration = models.JSONField(default=dict)
    # One entry per test set, such as "public" and "local". Empty until evaluated.
    metrics = models.JSONField(default=dict, blank=True)
    # Kept as text, so the hash always covers exactly what was saved.
    artifact = models.TextField()
    artifact_sha256 = models.CharField(max_length=64)
    active = models.BooleanField(default=False)

    class Meta:
        ordering = ["-trained_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["type"], condition=models.Q(active=True), name="one_active_model_per_type"
            )
        ]

    def __str__(self):
        return self.version

    @property
    def is_synthetic(self):
        return bool(self.configuration.get("synthetic"))

    def load(self):
        if hashlib.sha256(self.artifact.encode()).hexdigest() != self.artifact_sha256:
            raise ValueError(f"Model {self.version} has been changed since it was trained")
        return json.loads(self.artifact)


class TestSetUse(models.Model):
    """Every use of a test set. Reusing one makes later results look better than they are."""

    __test__ = False  # Not a pytest class.

    model_version = models.ForeignKey(ModelVersion, on_delete=models.PROTECT, related_name="uses")
    test_set = models.CharField(max_length=20)
    fingerprint = models.CharField(max_length=64)
    time = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.test_set} set used by {self.model_version}"
