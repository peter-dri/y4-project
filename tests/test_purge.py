import csv
from pathlib import Path

import pytest
from django.contrib.admin.models import LogEntry
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command

from accounts.models import User
from audit.models import AuditEvent
from materials.processing import save_comparison
from research import purge
from reviews.models import Review, StudentResponse
from screening import queue
from screening.models import ScreeningJob, TextResult, VideoFrame
from screening.worker import run_one
from submissions.models import Assignment, PurgeRecord, Submission, SubmissionRecord
from submissions.verification import verify_chain

from .documents import docx_bytes, prose
from .test_reviews import open_and_decide, url
from .test_video import make_video, no_detector  # noqa: F401
from .test_worker import screen, send


@pytest.fixture
def study(client, world, assignment, make_video, no_detector, settings, tmp_path):  # noqa: F811
    """Student A has a decided essay and a video. Classmate B has one undecided essay."""
    settings.RESEARCH_DIR = str(tmp_path / "research")
    Assignment.objects.update(accepts_video=True)
    world.unit_a.students.add(world.student_b)
    essay = screen(assignment, world.student_a, docx_bytes(prose(30)))
    open_and_decide(client, world.lecturer_a, essay, "discuss", "Private note.")
    client.force_login(world.student_a)
    client.post(url(essay, "response"), {"text": "Private answer."})
    second = Assignment.objects.create(
        unit=world.unit_a, title="Talk", due_at=assignment.due_at, accepts_video=True
    )
    video = screen(second, world.student_a, make_video().read_bytes(), "talk.mp4")
    other = screen(assignment, world.student_b, docx_bytes(prose(10)))
    return essay, video, other


def run(capsys, *scope, confirm=None, admin="admin@example.org", reason="Study ended"):
    extra = ["--confirm", confirm] if confirm else []
    call_command("purge_study_data", *scope, "--admin", admin, "--reason", reason, *extra)
    return capsys.readouterr().out


def files():
    return {
        name
        for folder in ("submissions", "frames")
        if default_storage.exists(folder)
        for name in default_storage.listdir(folder)[1]
    }


def test_dry_run_changes_nothing(study, capsys):
    before = files()
    out = run(capsys, "--all")
    assert "DRY RUN" in out and "Submissions to delete: 3 (2 without a decision)" in out
    assert "Student accounts to anonymise: 2" in out
    assert Submission.objects.count() == 3 and files() == before
    assert not PurgeRecord.objects.exists() and User.objects.filter(is_active=False).count() == 0


def test_purging_one_student(client, world, study, capsys):
    essay, video, other = study
    old_records = list(SubmissionRecord.objects.values())
    LogEntry.objects.create(
        user=world.admin, action_flag=2, object_repr="Unit", change_message="Added ID/STUDENT-A"
    )
    code = run(capsys, "--student", "id/student-a").split("--confirm ")[1].strip()
    out = run(capsys, "--student", "id/student-a", confirm=code)
    assert "Deleted." in out and "backups" in out

    assert list(Submission.objects.all()) == [other]
    assert not (Review.objects.exists() or StudentResponse.objects.exists())
    assert not VideoFrame.objects.exists() and TextResult.objects.count() == 1
    assert files() == {Path(other.file.name).name}
    assert list(SubmissionRecord.objects.values()) == old_records
    report = verify_chain()
    assert report.ok and report.purged == 2
    assert {(p.admin, p.reason) for p in PurgeRecord.objects.all()} == {
        (world.admin, "Study ended")
    }

    person = User.objects.get(pk=world.student_a.pk)
    assert person.name == "Removed student" and not person.is_active
    assert not person.has_usable_password() and not person.enrolments.exists()
    assert not LogEntry.objects.exists()
    everything = str(list(User.objects.values())) + str(list(AuditEvent.objects.values()))
    assert "student-a" not in everything.lower()
    assert User.objects.get(pk=world.student_b.pk).is_active

    client.force_login(world.lecturer_a)
    assert client.get(url(essay)).status_code == 404


def test_kept_results_are_anonymous(world, study, capsys, settings):
    code = run(capsys, "--all").split("--confirm ")[1].strip()
    run(capsys, "--all", confirm=code)
    [path] = Path(settings.RESEARCH_DIR).glob("*.csv")
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert sorted(row["kind"] for row in rows) == ["text", "text", "video"]
    decided = next(row for row in rows if row["latest_decision"])
    assert (decided["latest_decision"], decided["responses"]) == ("discuss", "1")
    assert float(decided["reading_level"]) and decided["risk_score"] == ""
    text = path.read_text("utf-8").lower()
    for private in ("student", "example.org", "cosc", "private", "essay", "docx", "2026", "2027"):
        assert private not in text
    assert "There is nothing to delete" in run(capsys, "--all")


def test_unit_purge_keeps_accounts(world, study, capsys):
    code = run(capsys, "--unit", "cosc 401").split("--confirm ")[1].strip()
    run(capsys, "--unit", "cosc 401", confirm=code)
    assert not Submission.objects.exists()
    assert User.objects.get(pk=world.student_a.pk).is_active
    assert world.unit_a.students.count() == 2


def test_purge_refuses_bad_requests(world, assignment, study, capsys):
    code = run(capsys, "--all").split("--confirm ")[1].strip()
    send(assignment, world.student_b, docx_bytes(prose(15)))
    for scope, options, message in (
        (["--all"], {"confirm": code}, "changed since the dry run"),
        (["--all"], {"confirm": "yes"}, "changed since the dry run"),
        (["--all"], {"admin": "lecturer-a@example.org"}, "active admin"),
        (["--all"], {"reason": "  "}, "Give a reason"),
        (["--student", "ID/STUDENT-A"], {"reason": "Student-A asked"}, "must not name"),
        (["--student", "ID/LECTURER-A"], {}, "No student"),
        (["--unit", "NONE"], {}, "No unit"),
        ([], {}, "required"),
    ):
        with pytest.raises(CommandError, match=message):
            run(capsys, *scope, **options)
    assert Submission.objects.count() == 4 and not PurgeRecord.objects.exists()


def test_a_failure_deletes_nothing(world, study, capsys, monkeypatch, settings):
    before = files()
    code = run(capsys, "--all").split("--confirm ")[1].strip()
    monkeypatch.setattr(purge, "anonymise", lambda student: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        run(capsys, "--all", confirm=code)
    assert Submission.objects.count() == 3 and files() == before and verify_chain().purged == 0
    assert not Path(settings.RESEARCH_DIR).exists()


def test_files_that_cannot_be_deleted_are_named(study, capsys, monkeypatch):
    code = run(capsys, "--all").split("--confirm ")[1].strip()

    def locked(name):
        raise PermissionError

    monkeypatch.setattr(default_storage, "delete", locked)
    with pytest.raises(CommandError, match="by hand") as error:
        run(capsys, "--all", confirm=code)
    assert study[0].file.name in str(error.value)


def test_worker_survives_a_purge_in_the_middle(world, assignment, monkeypatch):
    work = screen(assignment, world.student_a, docx_bytes(prose(5)))
    result = work.text_result
    work.delete()
    save_comparison(result, [], [])

    second = send(assignment, world.student_b, docx_bytes(prose(5)))

    def purged_meanwhile(submission):
        Submission.objects.filter(pk=second.pk).delete()
        return lambda: pytest.fail("saved a result for deleted work")

    monkeypatch.setitem(__import__("screening.worker").worker.SCREENERS, "text", purged_meanwhile)
    assert run_one() is not None and not ScreeningJob.objects.exists()
    assert queue.claim(["text"]) is None
