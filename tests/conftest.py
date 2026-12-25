import pytest

from accounts.models import User
from units.models import Enrolment, Unit, UnitLecturer

PASSWORD = "synthetic-pass-123"


@pytest.fixture(autouse=True)
def fast_passwords(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def make_user(db):
    def make(name, role):
        return User.objects.create_user(
            f"{name}@example.org", PASSWORD, name=name.title(), id_number=f"ID/{name}", role=role
        )

    return make


@pytest.fixture
def world(make_user):
    """Two units with one lecturer and one student each, plus an admin. All synthetic."""

    class World:
        admin = make_user("admin", "admin")
        lecturer_a = make_user("lecturer-a", "lecturer")
        lecturer_b = make_user("lecturer-b", "lecturer")
        student_a = make_user("student-a", "student")
        student_b = make_user("student-b", "student")
        unit_a = Unit.objects.create(code="COSC 401", title="Unit A")
        unit_b = Unit.objects.create(code="COSC 402", title="Unit B")

    for unit, lecturer, student in (
        (World.unit_a, World.lecturer_a, World.student_a),
        (World.unit_b, World.lecturer_b, World.student_b),
    ):
        UnitLecturer.objects.create(unit=unit, lecturer=lecturer)
        Enrolment.objects.create(unit=unit, student=student)
    return World
