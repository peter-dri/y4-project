import re

import pytest
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import IntegrityError
from django.utils.html import strip_tags

from audit.models import AuditEvent
from core.append_only import AppendOnlyError
from reviews.models import Review, StudentResponse
from screening.features import FEATURES
from submissions.models import Assignment, Submission
from submissions.services import SubmissionsClosed, submit

from .conftest import docx, pdf
from .documents import docx_bytes, prose
from .test_worker import screen, send


@pytest.fixture
def work(world, assignment):
    return screen(assignment, world.student_a, docx_bytes(prose(30)))


def url(submission, action="report"):
    return f"/submissions/{submission.pk}/{action}/"


def text_of(response):
    return " ".join(strip_tags(response.content.decode()).split())


def decide(client, submission, decision="no_action", notes=""):
    return client.post(url(submission, "decision"), {"decision": decision, "notes": notes})


def open_and_decide(client, lecturer, submission, *args):
    client.force_login(lecturer)
    client.get(url(submission))
    return decide(client, submission, *args)


def test_whole_workflow(client, world, assignment):
    client.force_login(world.student_a)
    client.post(f"/assignments/{assignment.pk}/", {"file": docx()})
    call_command("run_worker", "--once")
    work = Submission.objects.get()

    client.force_login(world.lecturer_a)
    assert "Awaiting review" in text_of(client.get(f"/assignments/{assignment.pk}/"))
    client.get(url(work))
    assert decide(client, work, "discuss", "Please bring your drafts.").status_code == 302

    client.force_login(world.student_a)
    page = text_of(client.get(url(work)))
    assert "Request discussion" in page and "Please bring your drafts." in page
    client.post(url(work, "response"), {"text": "I have my drafts <here>."})

    client.force_login(world.lecturer_a)
    page = client.get(url(work)).content.decode()
    assert "I have my drafts &lt;here&gt;." in page
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"submit", "report_view", "decision", "response"} <= actions
    details = str(list(AuditEvent.objects.values_list("detail", flat=True)))
    assert "drafts" not in details  # The log never holds what people wrote.


def test_report_explains_itself_without_a_model(client, world, work):
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(work)))
    assert "These results are screening indicators. They are not proof of authorship" in page
    assert "Risk score not available: no trained model" in page
    assert "Not yet evaluated" in page and "first language is not English" in page
    assert "The stored file and record 1 match" in page
    for feature in FEATURES:
        assert feature.label in page and feature.explanation in page


def test_report_sections_are_in_the_required_order(client, world, work):
    client.force_login(world.lecturer_a)
    headings = re.findall(r"<h2[^>]*>(.*?)</h2>", client.get(url(work)).content.decode())
    assert headings == [
        "Submission details",
        "Risk score",
        "Writing-style features",
        "Closest course-material passages",
        "Known limits",
        "Measured accuracy",
        "Lecturer decision",
    ]


def test_wording_never_accuses(client, world, work):
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(work))).lower()
    for phrase in ("cheat", "guilty", "innocent", "plagiar", "is ai-generated", "written by ai"):
        assert phrase not in page


def test_student_cannot_open_report_before_a_decision(client, world, work):
    client.force_login(world.student_a)
    assert client.get(url(work)).status_code == 403
    assert client.post(url(work, "response"), {"text": "x"}).status_code == 403
    receipt = client.get(f"/submissions/{work.pk}/").content.decode()
    assert url(work) not in receipt and "once your lecturer has recorded" in receipt
    open_and_decide(client, world.lecturer_a, work)
    client.force_login(world.student_a)
    assert client.get(url(work)).status_code == 200


@pytest.mark.parametrize("who", ["student_b", "lecturer_b", "admin"])
def test_outsiders_find_nothing(client, world, work, who):
    open_and_decide(client, world.lecturer_a, work)
    world.unit_a.students.add(world.student_b)  # Even a classmate.
    client.force_login(getattr(world, who))
    assert client.get(url(work)).status_code == 404
    for action in ("decision", "reopen", "response"):
        assert client.post(url(work, action), {}).status_code == 404
    assert Review.objects.count() == 1


def test_students_cannot_decide_and_lecturers_cannot_respond(client, world, work):
    open_and_decide(client, world.lecturer_a, work)
    assert client.post(url(work, "response"), {"text": "x"}).status_code == 403
    client.force_login(world.student_a)
    assert decide(client, work).status_code == 403
    assert client.post(url(work, "reopen")).status_code == 403


def test_decision_needs_the_report_to_be_opened(client, world, assignment, work):
    client.force_login(world.lecturer_a)
    page = text_of(client.post(url(work, "decision"), {"decision": "no_action"}, follow=True))
    assert "Read the finished evidence report" in page and not Review.objects.exists()
    # Being sent to the report counts as opening it, but only for this version and person.
    second = screen(assignment, world.student_a, docx_bytes(prose(35)))
    decide(client, second)
    assert not Review.objects.exists()
    decide(client, work)
    assert Review.objects.get().submission == work


def test_opening_before_screening_finishes_does_not_count(client, world, assignment):
    work = send(assignment, world.student_a, docx_bytes(prose(30)))
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(work)))
    assert "Screening has not finished" in page and "Record your decision" not in page
    decide(client, work)
    call_command("run_worker", "--once")
    client.post(url(work, "decision"), {"decision": "no_action"})
    assert not Review.objects.exists()


@pytest.mark.parametrize("decision", ["discuss", "concern"])
def test_notes_are_required(client, world, work, decision):
    response = open_and_decide(client, world.lecturer_a, work, decision, "   ")
    assert response.status_code == 422
    assert "Explain the reason" in response.content.decode()
    assert decide(client, work, "").status_code == 422  # No decision is chosen for them.
    assert not Review.objects.exists()
    with pytest.raises(IntegrityError):
        Review.objects.create(submission=work, lecturer=world.lecturer_a, decision=decision)


def test_history_is_kept(client, world, work):
    open_and_decide(client, world.lecturer_a, work, "concern", "First view.")
    decide(client, work, "concern", "First view.")  # Pressed twice.
    decide(client, work, "no_action", "After talking.")
    assert [r.decision for r in work.reviews.all()] == ["no_action", "concern"]
    assert "earlier decision" in text_of(client.get(url(work)))
    with pytest.raises(AppendOnlyError):
        work.reviews.first().delete()


def test_decision_closes_resubmission_until_reopened(client, world, assignment, work):
    page = f"/assignments/{assignment.pk}/"
    open_and_decide(client, world.lecturer_a, work)
    client.force_login(world.student_a)
    assert "cannot submit another version" in text_of(client.get(page))
    assert "is closed" in text_of(client.post(page, {"file": pdf("new")}, follow=True))
    with pytest.raises(SubmissionsClosed):
        submit(assignment, world.student_a, pdf("new"), "text", ".pdf")
    assert Submission.objects.count() == 1

    client.force_login(world.lecturer_a)
    client.post(url(work, "reopen"))
    second = send(assignment, world.student_a, docx_bytes(prose(35)))
    assert second.version == 2
    client.force_login(world.student_a)
    assert client.get(url(second)).status_code == 403  # Its own decision is still to come.
    assert "newer version" in text_of(client.get(url(work)))
    call_command("run_worker", "--once")
    open_and_decide(client, world.lecturer_a, second)
    with pytest.raises(SubmissionsClosed):
        submit(assignment, world.student_a, pdf("again"), "text", ".pdf")


def test_one_students_decision_does_not_close_it_for_others(client, world, assignment, work):
    world.unit_a.students.add(world.student_b)
    open_and_decide(client, world.lecturer_a, work)
    assert send(assignment, world.student_b, docx_bytes(prose(5))).version == 1


def test_responses(client, world, work):
    open_and_decide(client, world.lecturer_a, work)
    client.force_login(world.student_a)
    assert client.post(url(work, "response"), {"text": " "}).status_code == 422
    assert client.post(url(work, "response"), {"text": "x" * 5001}).status_code == 422
    for text in ("One", "One", "Two"):
        client.post(url(work, "response"), {"text": text})
    assert [r.text for r in StudentResponse.objects.all()] == ["One", "Two"]


def test_report_warns_when_the_file_was_changed(client, world, work):
    with open(default_storage.path(work.file.name), "ab") as file:
        file.write(b"altered")
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(work)))
    assert "Problem found. The file has been changed" in page


def test_unscored_and_failed_reports(client, world, assignment):
    short = screen(assignment, world.student_a, docx_bytes(prose(5)))
    client.force_login(world.lecturer_a)
    assert "Too short for a risk score" in text_of(client.get(url(short)))
    broken = screen(assignment, world.student_a, pdf().read(), "broken.pdf")
    page = text_of(client.get(url(broken)))
    assert "could not be screened" in page and "no features to show" in page
    assert decide(client, broken).status_code == 302 and broken.reviews.exists()


def test_video_report(client, world, assignment):
    Assignment.objects.update(accepts_video=True)
    video = send(assignment, world.student_a, b"\x00\x00\x00\x18ftypisom", "a.mp4")
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(video)))
    assert "Automatic video screening is not enabled." in page and "Risk score" not in page


def test_analysed_text_is_escaped(client, world, assignment):
    work = screen(assignment, world.student_a, docx_bytes(["<script>alert(1)</script> is text."]))
    client.force_login(world.lecturer_a)
    page = client.get(url(work)).content.decode()
    assert "<script>" not in page and "&lt;script&gt;" in page


def test_submissions_are_listed_by_name(client, world, assignment, work):
    world.unit_a.students.add(world.student_b)
    send(assignment, world.student_b, docx_bytes(prose(5)))
    client.force_login(world.lecturer_a)
    page = client.get(f"/assignments/{assignment.pk}/").content.decode()
    assert page.index("Student-A") < page.index("Student-B")
