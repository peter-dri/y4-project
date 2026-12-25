from django.conf import settings
from django.db import models


class UnitQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Units this person may open. Every unit-related view must start here."""
        if not user.is_authenticated or not user.is_active:
            return self.none()
        if user.role == user.Role.ADMIN:
            return self
        if user.role == user.Role.LECTURER:
            return self.filter(unitlecturer__lecturer=user)
        if user.role == user.Role.STUDENT:
            return self.filter(enrolment__student=user)
        return self.none()


class Unit(models.Model):
    code = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=200)
    lecturers = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="UnitLecturer", related_name="units_taught"
    )
    students = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="Enrolment", related_name="units_enrolled"
    )

    objects = UnitQuerySet.as_manager()

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code}: {self.title}"

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def clean(self):
        self.code = (self.code or "").strip().upper()


class UnitLecturer(models.Model):
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE)
    lecturer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="teaching",
        limit_choices_to={"role": "lecturer"},
    )

    class Meta:
        verbose_name = "lecturer"
        constraints = [
            models.UniqueConstraint(fields=["unit", "lecturer"], name="unique_unit_lecturer")
        ]

    def __str__(self):
        return f"{self.lecturer.id_number} in {self.unit.code}"


class Enrolment(models.Model):
    unit = models.ForeignKey(Unit, on_delete=models.CASCADE)
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="enrolments",
        limit_choices_to={"role": "student"},
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["unit", "student"], name="unique_enrolment")]

    def __str__(self):
        return f"{self.student.id_number} in {self.unit.code}"
