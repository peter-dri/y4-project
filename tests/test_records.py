import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier

import pytest
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction
from django.test import Client
from django.utils import timezone

from accounts.models import User
from core.append_only import AppendOnlyError
from submissions.chain import GENESIS_HASH, record_hash
from submissions.models import Assignment, PurgeRecord, Submission, SubmissionRecord
from submissions.services import submit
from submissions.verification import verify_chain
from units.models import Enrolment, Unit

from .conftest import pdf

TABLE = "submissions_submissionrecord"


@pytest.fixture
def chain(world, assignment):
    """Three records: two versions by one student and one by another."""
    world.unit_a.students.add(world.student_b)
    for student, text in ((world.student_a, "1"), (world.student_a, "2"), (world.student_b, "3")):
        submit(assignment, student, pdf(text), "text", ".pdf")
    return list(SubmissionRecord.objects.all())


def tamper(sql, *params):
    """Act as someone with full database access who switches the protection off."""
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE {TABLE} DISABLE TRIGGER USER")
        cursor.execute(sql, params)
        cursor.execute(f"ALTER TABLE {TABLE} ENABLE TRIGGER USER")


def problems():
    return "\n".join(verify_chain().problems)


def test_record_hash_matches_hand_built_json():
    text = (
        '{"assignment_id":3,"file_sha256":"ff","previous_hash":"' + "0" * 64 + '",'
        '"sequence":1,"student_pseudonym":"ab","submission_id":2,'
        '"submitted_at":"2027-01-02T03:04:05.000006Z"}'
    )
    assert (
        record_hash(
            sequence=1,
            submission_id=2,
            student_pseudonym="ab",
            assignment_id=3,
            file_sha256="ff",
            submitted_at=datetime(2027, 1, 2, 3, 4, 5, 6, tzinfo=UTC),
            previous_hash=GENESIS_HASH,
        )
        == hashlib.sha256(text.encode()).hexdigest()
    )


def test_clean_chain_passes(chain, world):
    assert [r.sequence for r in chain] == [1, 2, 3]
    assert chain[0].previous_hash == GENESIS_HASH
    assert chain[2].previous_hash == chain[1].record_hash
    assert chain[0].student_pseudonym == chain[1].student_pseudonym != chain[2].student_pseudonym
    call_command("export_latest_hash")
    report = verify_chain()
    assert report.ok and report.records == 3 and not report.warnings
    call_command("verify_records")


def test_records_hold_no_personal_details(chain, world):
    row = str(SubmissionRecord.objects.values().first())
    for detail in (world.student_a.name, world.student_a.email, world.student_a.id_number):
        assert detail not in row


@pytest.mark.parametrize(
    "sql",
    [f"UPDATE {TABLE} SET file_sha256 = 'x'", f"DELETE FROM {TABLE}", f"TRUNCATE {TABLE}"],
)
def test_database_blocks_changes(chain, sql):
    with pytest.raises(DatabaseError, match="cannot be changed or deleted"):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert verify_chain().ok


def test_application_blocks_changes(chain):
    for change in (chain[0].save, chain[0].delete, SubmissionRecord.objects.all().delete):
        with pytest.raises(AppendOnlyError):
            change()
    with pytest.raises(AppendOnlyError):
        SubmissionRecord.objects.update(sequence=9)


def test_detects_changed_and_missing_files(chain):
    first, second = Submission.objects.order_by("pk")[:2]
    Path(default_storage.path(first.file.name)).write_bytes(b"%PDF- altered")
    default_storage.delete(second.file.name)
    found = verify_chain().problems
    assert found == ["Record 1: the file has been changed", "Record 2: the file is missing"]
    with pytest.raises(CommandError, match="2 problems"):
        call_command("verify_records")


def test_detects_edited_record(chain):
    tamper(f"UPDATE {TABLE} SET file_sha256 = %s WHERE sequence = 2", "0" * 64)
    assert "Record 2: the record has been changed" in problems()


def test_detects_edit_with_recalculated_hash(chain):
    row = chain[1]
    fields = {
        "sequence": 2,
        "submission_id": row.submission_id,
        "student_pseudonym": row.student_pseudonym,
        "assignment_id": row.assignment_id,
        "file_sha256": "0" * 64,
        "submitted_at": row.submitted_at,
        "previous_hash": row.previous_hash,
    }
    tamper(
        f"UPDATE {TABLE} SET file_sha256 = %s, record_hash = %s WHERE sequence = 2",
        "0" * 64,
        record_hash(**fields),
    )
    assert "Record 3: the link to the previous record is broken" in problems()


def test_detects_deleted_record_in_the_middle(chain):
    tamper(f"DELETE FROM {TABLE} WHERE sequence = 2")
    found = problems()
    assert "Records are missing before record 3" in found and "has no record" in found


def test_detects_deleted_last_record_from_outside_copy(chain):
    call_command("export_latest_hash")
    last = Submission.objects.get(pk=chain[2].submission_id)
    tamper(f"DELETE FROM {TABLE} WHERE sequence = 3")
    last.delete()  # The attacker removes every trace from the database.
    assert problems() == "Record 3 is in the outside copy but not in the database"
    with pytest.raises(CommandError, match="Nothing was exported"):
        call_command("export_latest_hash")


def test_detects_changed_submission_details(chain, world):
    Submission.objects.filter(pk=chain[0].submission_id).update(
        submitted_at=timezone.now() - timedelta(days=30)
    )
    assert problems() == "Record 1: the submission's details do not match the record"


def test_purged_file_is_not_reported_as_tampering(chain, world):
    submission = Submission.objects.get(pk=chain[0].submission_id)
    default_storage.delete(submission.file.name)
    PurgeRecord.objects.create(submission_id=submission.pk, admin=world.admin, reason="Study over")
    report = verify_chain()
    assert report.ok and report.purged == 1


def test_export_adds_a_line_only_when_there_is_something_new(chain, settings):
    call_command("export_latest_hash")
    call_command("export_latest_hash")
    lines = Path(settings.CHAIN_EXPORT_FILE).read_text().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["record_hash"] == chain[2].record_hash


def test_unreadable_outside_copy_is_a_problem(chain, settings):
    path = Path(settings.CHAIN_EXPORT_FILE)
    path.parent.mkdir(parents=True)
    path.write_text("not json")
    assert "cannot be read" in problems()
    with pytest.raises(CommandError):
        call_command("export_latest_hash")


def test_only_admins_run_the_check(client, chain, world):
    client.force_login(world.admin)
    assert "No problems found" in client.post("/records/check/").content.decode()
    for user in (world.student_a, world.lecturer_a):
        client.force_login(user)
        assert client.post("/records/check/").status_code == 403


@pytest.fixture
def triggers_back_on(django_db_setup, django_db_blocker):
    yield
    with django_db_blocker.unblock(), connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE {TABLE} ENABLE TRIGGER USER")
        cursor.execute("ALTER TABLE submissions_purgerecord ENABLE TRIGGER USER")


@pytest.fixture
def real_commits(triggers_back_on, transactional_db):
    """Real transactions. pytest empties the tables afterwards, which the triggers block."""
    yield
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE {TABLE} DISABLE TRIGGER USER")
        cursor.execute("ALTER TABLE submissions_purgerecord DISABLE TRIGGER USER")


def test_150_students_submitting_together_keep_one_chain(real_commits):
    people, at_once = 150, 30  # 30 connections stay well below PostgreSQL's limit of 100.
    unit = Unit.objects.create(code="LOAD 100", title="Synthetic load test")
    task = Assignment.objects.create(unit=unit, title="T", due_at=timezone.now())
    students = [
        User.objects.create_user(
            f"s{n}@example.org", name=f"S{n}", id_number=f"N{n}", role="student"
        )
        for n in range(people)
    ]
    Enrolment.objects.bulk_create(Enrolment(unit=unit, student=s) for s in students)
    clients = []
    for student in students:
        client = Client()
        client.force_login(student)
        clients.append(client)
    barrier = Barrier(at_once)

    def send(number):
        try:
            if number < at_once:
                barrier.wait(timeout=20)
            response = clients[number].post(f"/assignments/{task.pk}/", {"file": pdf(str(number))})
            return response.status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(at_once) as pool:
        statuses = list(pool.map(send, range(people)))
    assert statuses == [302] * people
    sequences = list(SubmissionRecord.objects.values_list("sequence", flat=True))
    assert sequences == list(range(1, people + 1))
    assert Submission.objects.values("student").distinct().count() == people
    assert verify_chain().ok


def test_same_student_double_clicking_creates_one_version(real_commits, world, assignment):
    def send(_):
        try:
            return submit(assignment, world.student_a, pdf("same"), "text", ".pdf")[1]
        finally:
            connection.close()

    with ThreadPoolExecutor(8) as pool:
        created = list(pool.map(send, range(8)))
    assert created.count(True) == 1 and Submission.objects.count() == 1
