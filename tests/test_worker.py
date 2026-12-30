import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from screening import features, queue
from screening.models import ScreeningJob, TextResult
from screening.text import extract_in_subprocess
from screening.worker import run_one
from submissions.models import Assignment, Submission
from submissions.services import submit
from submissions.verification import verify_chain

from .conftest import pdf
from .documents import as_upload, docx_bytes, encrypt, pdf_bytes, prose
from .test_records import real_commits, triggers_back_on  # noqa: F401

LONG = prose(30)


def send(assignment, student, data, name="essay.docx"):
    kind = "video" if name.endswith("mp4") else "text"
    return submit(assignment, student, as_upload(data, name), kind, f".{name.split('.')[-1]}")[0]


def screen(assignment, student, data, name="essay.docx"):
    submission = send(assignment, student, data, name)
    run_one()
    submission.refresh_from_db()
    return submission


def test_upload_is_screened_end_to_end(client, world, assignment):
    client.force_login(world.student_a)
    client.post(f"/assignments/{assignment.pk}/", {"file": as_upload(docx_bytes(LONG), "e.docx")})
    submission = Submission.objects.get()
    assert submission.status == submission.job.status == "queued"
    call_command("run_worker", "--once")
    submission.refresh_from_db()
    assert submission.status == "complete" and submission.job.attempts == 1
    assert submission.job.finished_at >= submission.job.started_at
    result = submission.text_result
    assert result.word_count > 200 and result.sentence_count == 30
    assert set(result.features) == {feature.key for feature in features.FEATURES}
    assert result.features_version == features.VERSION
    assert result.warnings == [] and result.can_be_scored
    assert verify_chain().ok


def test_student_sees_status_but_no_analysis_before_a_decision(client, world, assignment):
    submission = screen(assignment, world.student_a, docx_bytes(prose(5)))
    assert submission.text_result.warnings == ["too_short"]
    client.force_login(world.student_a)
    page = client.get(f"/submissions/{submission.pk}/").content.decode()
    assert "Screening complete" in page
    for hidden in ("Too short", "MTLD", "Reading level", "words"):
        assert hidden not in page


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [
        (encrypt(pdf_bytes([LONG]), "x", "y"), "e.pdf", "password-protected"),
        (pdf().read(), "e.pdf", "could not be read"),
    ],
)
def test_unreadable_file_fails_once_with_a_helpful_message(
    client, world, assignment, data, name, message
):
    submission = screen(assignment, world.student_a, data, name)
    assert submission.status == "failed" and submission.job.attempts == 1
    assert not TextResult.objects.exists()
    client.force_login(world.student_a)
    assert message in client.get(f"/submissions/{submission.pk}/").content.decode()


def test_scanned_pdf_is_explained_and_never_scored(client, world, assignment):
    submission = screen(assignment, world.student_a, pdf_bytes([[]]), "scan.pdf")
    assert submission.status == "complete"
    result = submission.text_result
    assert result.warnings == ["no_text"] and result.features == {} and not result.can_be_scored
    client.force_login(world.student_a)
    page = client.get(f"/submissions/{submission.pk}/").content.decode()
    assert "No readable text found" in page


def test_other_languages_are_not_scored(world, assignment):
    swahili = "Wanafunzi wengi wanasoma vitabu vyao kila siku katika maktaba ya chuo kikuu chetu."
    submission = screen(assignment, world.student_a, docx_bytes([swahili] * 20))
    result = submission.text_result
    assert result.word_count >= 200 and result.warnings == ["not_english"]
    assert not result.can_be_scored


def test_video_waits_until_it_is_supported(world, assignment):
    Assignment.objects.update(accepts_video=True)
    submission = send(assignment, world.student_a, b"\x00\x00\x00\x18ftypisom", "a.mp4")
    assert run_one() is None
    submission.refresh_from_db()
    assert submission.status == "queued"


def test_unexpected_errors_are_retried_three_times(world, assignment, caplog):
    submission = send(assignment, world.student_a, docx_bytes(LONG))
    with patch.dict("screening.worker.SCREENERS", {"text": lambda s: 1 / 0}):
        assert [run_one().status for _ in range(3)] == ["queued", "queued", "failed"]
        assert run_one() is None
    job = ScreeningJob.objects.get(submission=submission)
    assert job.error == queue.GAVE_UP and "ZeroDivisionError" in caplog.text


def test_abandoned_job_is_recovered_and_the_late_worker_is_ignored(world, assignment):
    send(assignment, world.student_a, docx_bytes(LONG))
    lost = queue.claim(["text"])
    queue.recover_abandoned()
    assert ScreeningJob.objects.get().status == "processing"  # Too soon to give up on it.
    ScreeningJob.objects.update(started_at=timezone.now() - timedelta(hours=1))
    queue.recover_abandoned()
    second = queue.claim(["text"])
    assert second.attempts == 2
    assert not queue.complete(lost, lambda: pytest.fail("a stale result was saved"))
    assert queue.complete(second, lambda: None)


def test_slow_documents_are_stopped(world, assignment, settings):
    settings.SCREENING_TIMEOUT_SECONDS = 0.05
    started = time.monotonic()
    submission = screen(assignment, world.student_a, docx_bytes(LONG))
    assert time.monotonic() - started < 10
    assert submission.status == "failed" and "too long to read" in submission.job.error


def test_extraction_process_gets_no_secrets(tmp_path, monkeypatch):
    seen = {}

    class Done:
        returncode, stdout = 0, b'{"text": "", "excluded": []}'

    def fake_run(command, **kwargs):
        seen.update(kwargs["env"])
        return Done

    monkeypatch.setenv("RECORD_KEY", "secret")
    monkeypatch.setattr("screening.text.subprocess.run", fake_run)
    extract_in_subprocess("x.pdf")
    assert not {"RECORD_KEY", "DATABASE_URL", "DJANGO_SECRET_KEY"} & seen.keys()


def test_two_workers_never_take_the_same_job(real_commits, world, assignment):  # noqa: F811
    for number in range(12):
        send(assignment, world.student_a, docx_bytes([f"Synthetic {number}."]))

    def work(_):
        taken = []
        try:
            while job := queue.claim(["text"]):
                taken.append(job.pk)
            return taken
        finally:
            connection.close()

    with ThreadPoolExecutor(4) as pool:
        taken = [pk for batch in pool.map(work, range(4)) for pk in batch]
    assert len(taken) == 12 == len(set(taken))
