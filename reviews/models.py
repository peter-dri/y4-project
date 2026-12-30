from django.conf import settings
from django.db import models
from django.db.models import Q

from core.append_only import AppendOnlyModel
from submissions.models import Submission


class Review(AppendOnlyModel):
    """One lecturer decision. A change of mind is a new row, so the history is kept."""

    class Decision(models.TextChoices):
        NO_ACTION = "no_action", "No action"
        DISCUSS = "discuss", "Request discussion"
        CONCERN = "concern", "Record concern"

    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="reviews")
    lecturer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    decision = models.CharField(max_length=10, choices=Decision)
    notes = models.TextField(blank=True, max_length=5000)
    time = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-time", "-pk"]
        constraints = [
            models.CheckConstraint(
                name="review_notes_required", condition=Q(decision="no_action") | ~Q(notes="")
            )
        ]

    def __str__(self):
        return f"{self.get_decision_display()} for submission {self.submission_id}"


class Reopening(AppendOnlyModel):
    """A lecturer lets a student submit again after a decision."""

    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="reopenings")
    lecturer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    time = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-time", "-pk"]


class StudentResponse(AppendOnlyModel):
    submission = models.ForeignKey(Submission, on_delete=models.CASCADE, related_name="responses")
    text = models.TextField(max_length=5000)
    time = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["time", "pk"]

    def __str__(self):
        return f"Response to submission {self.submission_id}"
