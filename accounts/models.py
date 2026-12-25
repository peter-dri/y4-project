from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra):
        user = self.model(email=email, **extra)
        user.set_password(password)  # None gives an unusable password.
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra["role"] = User.Role.ADMIN
        return self.create_user(email, password, **extra)

    def get_by_natural_key(self, email):
        return self.get(email=normalise_email(email))


def normalise_email(value):
    return (value or "").strip().lower()


def normalise_id_number(value):
    return (value or "").strip().upper()


class User(AbstractUser):
    """A student, lecturer or admin. People sign in with their email address."""

    class Role(models.TextChoices):
        STUDENT = "student", "Student"
        LECTURER = "lecturer", "Lecturer"
        ADMIN = "admin", "Admin"

    username = None
    first_name = None
    last_name = None
    name = models.CharField(max_length=150)
    email = models.EmailField("email address", unique=True)
    id_number = models.CharField("registration or staff number", max_length=50, unique=True)
    role = models.CharField(max_length=10, choices=Role)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name", "id_number"]

    class Meta(AbstractUser.Meta):
        constraints = [
            # Django's own admin flags must never disagree with the role.
            models.CheckConstraint(
                name="user_admin_flags_match_role",
                condition=Q(role="admin", is_staff=True, is_superuser=True)
                | (~Q(role="admin") & Q(is_staff=False, is_superuser=False)),
            ),
            models.CheckConstraint(
                name="user_role_valid", condition=Q(role__in=["student", "lecturer", "admin"])
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.id_number})"

    def get_full_name(self):
        return self.name

    def get_short_name(self):
        return self.name

    def _normalise(self):
        self.name = (self.name or "").strip()
        self.email = normalise_email(self.email)
        self.id_number = normalise_id_number(self.id_number)

    def clean(self):
        super().clean()
        self._normalise()
        if self.pk:
            old_role = User.objects.filter(pk=self.pk).values_list("role", flat=True).first()
            linked = self.enrolments.exists() or self.teaching.exists()
            if old_role != self.role and linked:
                raise ValidationError("Remove this person from all units before changing the role.")

    def save(self, *args, **kwargs):
        self._normalise()
        self.is_staff = self.is_superuser = self.role == self.Role.ADMIN
        super().save(*args, **kwargs)
