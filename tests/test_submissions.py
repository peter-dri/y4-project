import hashlib
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from audit.models import AuditEvent
from submissions.models import Assignment, Submission, SubmissionRecord
from submissions.validation import clean_filename, validate_upload

from .conftest import docx, pdf


def upload(client, assignment, file):
    return client.post(f"/assignments/{assignment.pk}/", {"file": file})


def stored_files(private_files):
    return [p for p in (private_files / "files").rglob("*") if p.is_file()]


def test_student_submits_and_gets_receipt(client, world, assignment):
    client.force_login(world.student_a)
    file = pdf()
    digest = hashlib.sha256(file.read()).hexdigest()
    file.seek(0)
    response = upload(client, assignment, file)
    submission = Submission.objects.get()
    assert response.url == f"/submissions/{submission.pk}/"
    page = client.get(response.url).content.decode()
    assert digest in page and "Your work has been received" in page
    assert submission.record.file_sha256 == digest and submission.status == "queued"
    assert "essay" not in submission.file.name  # Stored under a random name.
    assert AuditEvent.objects.filter(action="submit", object_id=str(submission.pk)).exists()


def test_resubmission_keeps_earlier_version(client, world, assignment, private_files):
    client.force_login(world.student_a)
    upload(client, assignment, pdf("one"))
    upload(client, assignment, pdf("two"))
    upload(client, assignment, pdf("two"))  # A double click adds nothing.
    assert list(Submission.objects.values_list("version", flat=True)) == [2, 1]
    assert len(stored_files(private_files)) == 2
    upload(client, assignment, pdf("one"))  # Going back to an older file is a new version.
    assert Submission.objects.count() == 3


def test_file_is_removed_if_saving_fails(client, world, assignment, private_files):
    client.force_login(world.student_a)
    client.raise_request_exception = False
    with patch("submissions.services.append_record", side_effect=RuntimeError):
        assert upload(client, assignment, pdf()).status_code == 500
    assert not Submission.objects.exists() and not stored_files(private_files)


def test_late_work_is_accepted_and_marked(client, world, assignment):
    Assignment.objects.update(due_at=timezone.now() - timedelta(hours=1))
    client.force_login(world.student_a)
    response = upload(client, assignment, pdf())
    assert "(late)" in client.get(response.url).content.decode()


@pytest.mark.parametrize(
    ("who", "page", "file"),
    [
        ("student_a", 200, 200),
        ("lecturer_a", 200, 200),
        ("student_b", 404, 404),
        ("lecturer_b", 404, 404),
        ("admin", 404, 404),
    ],
)
def test_who_can_open_a_submission(client, world, assignment, who, page, file):
    client.force_login(world.student_a)
    upload(client, assignment, pdf())
    pk = Submission.objects.get().pk
    client.force_login(getattr(world, who))
    assert client.get(f"/submissions/{pk}/").status_code == page
    response = client.get(f"/submissions/{pk}/file/")
    assert response.status_code == file
    downloads = AuditEvent.objects.filter(action="download").count()
    assert downloads == (1 if file == 200 else 0)
    if file == 200:
        assert b"".join(response.streaming_content).startswith(b"%PDF-")
        assert response["Content-Disposition"] == 'attachment; filename="essay.pdf"'
        assert response["Content-Type"] == "application/octet-stream"
        assert response["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    ("who", "status"),
    [("student_b", 404), ("lecturer_b", 404), ("lecturer_a", 403), ("admin", 403)],
)
def test_only_enrolled_students_submit(client, world, assignment, who, status):
    client.force_login(getattr(world, who))
    assert upload(client, assignment, pdf()).status_code == status
    assert not Submission.objects.exists()


def test_classmates_do_not_see_each_others_work(client, world, assignment):
    world.unit_a.students.add(world.student_b)
    client.force_login(world.student_a)
    upload(client, assignment, pdf())
    pk = Submission.objects.get().pk
    client.force_login(world.student_b)
    assert (
        f"/submissions/{pk}/" not in client.get(f"/assignments/{assignment.pk}/").content.decode()
    )
    assert client.get(f"/submissions/{pk}/").status_code == 404


FORM = {"title": "New", "instructions": "<b>x</b>", "due_at": "2027-02-01T17:00"}


@pytest.mark.parametrize(
    ("who", "status"),
    [("lecturer_a", 302), ("lecturer_b", 404), ("student_a", 403), ("admin", 403)],
)
def test_only_the_units_lecturers_manage_assignments(client, world, assignment, who, status):
    client.force_login(getattr(world, who))
    data = {**FORM, "accepts_video": "on"}
    assert client.post(f"/units/{world.unit_a.pk}/assignments/add/", data).status_code == status
    assert client.post(f"/assignments/{assignment.pk}/edit/", data).status_code == status
    assert Assignment.objects.count() == (2 if status == 302 else 1)


def test_assignment_form(client, world):
    client.force_login(world.lecturer_a)
    url = f"/units/{world.unit_a.pk}/assignments/add/"
    assert "at least one type" in client.post(url, FORM).content.decode()
    client.post(url, {**FORM, "accepts_text": "on"})
    created = Assignment.objects.get()
    assert created.due_at.isoformat() == "2027-02-01T14:00:00+00:00"  # Entered in Nairobi time.
    page = client.get(f"/assignments/{created.pk}/").content.decode()
    assert "&lt;b&gt;" in page and "<b>x" not in page
    assert client.get(f"/units/{world.unit_a.pk}/").status_code == 200


def fake(name, content):
    return SimpleUploadedFile(name, content)


FTYP = b"\x00\x00\x00\x18ftypisom0000"


@pytest.mark.parametrize(
    ("file", "kind"),
    [
        (pdf(), "text"),
        (docx(), "text"),
        (pdf(name="ESSAY.PDF"), "text"),
        (fake("a.mp4", FTYP), "video"),
        (fake("a.mov", FTYP), "video"),
        (fake("a.webm", b"\x1a\x45\xdf\xa3....webm"), "video"),
    ],
)
def test_valid_files(file, kind):
    assert validate_upload(file, {"text", "video"})[0] == kind


@pytest.mark.parametrize(
    ("file", "message"),
    [
        (fake("a.pdf", b""), "empty"),
        (fake("a.exe", b"MZ"), "accepts these file types"),
        (fake("noextension", b"%PDF-"), "accepts these file types"),
        (fake("a.mp4", FTYP), "accepts these file types"),
        (fake("a.pdf", b"MZ disguised program"), "does not look like PDF"),
        (fake("a.docx", b"not a zip"), "does not look like DOCX"),
        (fake("a.docx", b"PK\x03\x04 truncated"), "does not look like DOCX"),
        (docx(members=["other.xml"]), "does not look like DOCX"),
    ],
)
def test_bad_files_are_refused(file, message):
    with pytest.raises(ValidationError, match=message):
        validate_upload(file, {"text"})


def test_size_limits_and_zip_bombs(settings):
    settings.MAX_TEXT_BYTES = 10
    with pytest.raises(ValidationError, match="larger than"):
        validate_upload(pdf(), {"text"})
    settings.MAX_TEXT_BYTES = 10**6
    with patch("submissions.validation.MAX_DOCX_UNPACKED", 5):
        with pytest.raises(ValidationError, match="unusually large"):
            validate_upload(docx(), {"text"})


def test_empty_upload_shows_error_and_stores_nothing(client, world, assignment):
    client.force_login(world.student_a)
    page = upload(client, assignment, fake("a.pdf", b"MZ")).content.decode()
    assert "does not look like PDF" in page
    assert not SubmissionRecord.objects.exists()


def test_filenames_are_cleaned():
    assert clean_filename("C:\\Users\\me\\my\r\n essay.pdf") == "my essay.pdf"
    assert clean_filename("../../etc/x.pdf") == "x.pdf"
    assert len(clean_filename("a" * 400 + ".pdf")) == 200
