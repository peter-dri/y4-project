import io
import os
import zipfile
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from accounts.models import User
from submissions.models import Assignment
from units.models import Enrolment, Unit, UnitLecturer

# Tests run side by side, so each process should use one maths thread.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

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


@pytest.fixture(autouse=True)
def private_files(settings, tmp_path):
    """Keep test uploads and exports out of the real folders."""
    settings.MEDIA_ROOT = tmp_path / "files"
    settings.CHAIN_EXPORT_FILE = str(tmp_path / "outside" / "latest.jsonl")
    return tmp_path


def pdf(text="one", name="essay.pdf"):
    """Synthetic: just enough to look like a PDF."""
    return SimpleUploadedFile(name, f"%PDF-1.7\nsynthetic {text}\n%%EOF".encode())


def docx(name="essay.docx", members=("[Content_Types].xml", "word/document.xml")):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member in members:
            archive.writestr(member, "<synthetic/>")
    return SimpleUploadedFile(name, buffer.getvalue())


@pytest.fixture
def assignment(world):
    return Assignment.objects.create(
        unit=world.unit_a, title="Essay One", due_at=timezone.now() + timedelta(days=7)
    )
