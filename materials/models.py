from django.conf import settings
from django.db import models
from django.db.models import Q

from screening.models import TextResult
from submissions.models import Assignment
from units.models import Unit


class CourseMaterialQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Only a unit's lecturers. Students see single passages, in their own reports."""
        if not user.is_authenticated or not user.is_active or user.role != user.Role.LECTURER:
            return self.none()
        return self.filter(unit__in=Unit.objects.visible_to(user))

    def usable_for(self, assignment):
        """Material for the whole unit, or for this assignment."""
        return self.filter(
            Q(assignment=None) | Q(assignment=assignment),
            unit=assignment.unit_id,
            status=CourseMaterial.Status.READY,
            removed_at=None,
        )


class CourseMaterial(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting to be read"
        READY = "ready", "Ready"
        FAILED = "failed", "Could not be used"

    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="materials")
    assignment = models.ForeignKey(
        Assignment, null=True, blank=True, on_delete=models.PROTECT, related_name="materials"
    )
    file = models.FileField(max_length=200)
    original_filename = models.CharField(max_length=255)
    file_sha256 = models.CharField(max_length=64)
    extracted_text = models.TextField(blank=True)
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.WAITING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    # Removed material is kept, because finished reports may quote it.
    removed_at = models.DateTimeField(null=True, blank=True)

    objects = CourseMaterialQuerySet.as_manager()

    class Meta:
        ordering = ["original_filename", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["unit", "assignment", "file_sha256"],
                condition=Q(removed_at=None),
                nulls_distinct=False,
                name="unique_current_material",
            )
        ]

    def __str__(self):
        return self.original_filename


class CourseChunk(models.Model):
    """One short passage of course material and the numbers that represent its meaning."""

    material = models.ForeignKey(CourseMaterial, on_delete=models.CASCADE, related_name="chunks")
    position = models.PositiveIntegerField()
    text = models.TextField()
    embedding = models.BinaryField()  # 32-bit floats, little-endian, length 1.
    embedding_model = models.CharField(max_length=150)

    class Meta:
        ordering = ["material", "position"]
        constraints = [
            models.UniqueConstraint(fields=["material", "position"], name="unique_chunk_position")
        ]

    def __str__(self):
        return f"Passage {self.position} of material {self.material_id}"


class CourseMatch(models.Model):
    result = models.ForeignKey(TextResult, on_delete=models.CASCADE, related_name="matches")
    submission_passage = models.TextField()
    # Protected, so evidence behind a decision cannot vanish.
    chunk = models.ForeignKey(CourseChunk, on_delete=models.PROTECT, related_name="matches")
    similarity = models.FloatField()

    class Meta:
        ordering = ["-similarity", "pk"]

    def __str__(self):
        return f"Match for result {self.result_id}"
