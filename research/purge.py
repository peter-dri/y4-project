"""Delete students' study data. The record chain stays, because it holds no personal details."""

import csv
import random
from dataclasses import dataclass, field

from axes.models import AccessAttempt
from django.contrib.admin.models import LogEntry
from django.core.files.storage import default_storage
from django.db import connection, transaction
from django.db.models import Max, Q

from accounts.models import User
from audit.models import AuditEvent, record
from screening.features import FEATURES
from screening.models import ScreeningJob, VideoFrame
from submissions.models import PurgeRecord, Submission
from submissions.services import CHAIN_LOCK
from units.models import Enrolment

COLUMNS = [
    *("kind", "words", *(feature.key for feature in FEATURES)),
    *("risk_score", "text_model", "closest_course_match"),
    *("video_mode", "frames_sampled", "frames_with_faces", "frames_scored", "frames_flagged"),
    *("latest_decision", "decisions", "responses"),
]


class PurgeRefused(Exception):
    pass


@dataclass
class Scope:
    submissions: object
    students: list = field(default_factory=list)  # Their accounts are anonymised too.

    @property
    def code(self):
        """Typed back to confirm. It changes if anything is added after the dry run."""
        latest = self.submissions.aggregate(latest=Max("pk"))["latest"] or 0
        return f"{self.submissions.count()}-{len(self.students)}-{latest}"


def find_scope(*, student=None, unit=None, everyone=False):
    submissions = Submission.objects.order_by("pk")
    if everyone:
        students = User.objects.filter(role=User.Role.STUDENT)
        return Scope(submissions, list(students.exclude(email__endswith="@removed.invalid")))
    if unit:
        return Scope(submissions.filter(assignment__unit=unit))
    return Scope(submissions.filter(student=student), [student])


def anonymous_row(submission):
    """What may be kept: no names, IDs, file names, dates, units, notes or text."""
    text = getattr(submission, "text_result", None)
    video = getattr(submission, "video_result", None)
    decisions = [review.decision for review in submission.reviews.all()]
    row = {
        "kind": submission.kind,
        "latest_decision": decisions[0] if decisions else "",
        "decisions": len(decisions),
        "responses": submission.responses.count(),
    }
    if text:
        best = text.matches.first()
        row |= {"words": text.word_count, "risk_score": text.risk_score, **text.features}
        row |= {"text_model": text.model_version or ""}
        row |= {"closest_course_match": best.similarity if best else ""}
    if video:
        row |= {"video_mode": video.mode}
        row |= {name: getattr(video, name) for name in COLUMNS if name.startswith("frames_")}
    return row


def save_results(rows, path):
    random.shuffle(rows)  # The order would otherwise show who submitted first.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def anonymise(student):
    """The row stays, because audit events point to it, but nothing in it names the person."""
    names = Q(object_repr__contains=student.id_number) | Q(
        change_message__contains=student.id_number
    )
    LogEntry.objects.filter(
        names | Q(object_id=str(student.pk), content_type__model="user")
    ).delete()
    AccessAttempt.objects.filter(username=student.email).delete()
    Enrolment.objects.filter(student=student).delete()
    student.name = "Removed student"
    student.email = f"{student.pk}@removed.invalid"
    student.id_number = f"REMOVED-{student.pk}"
    student.is_active = False
    student.last_login = None
    student.set_unusable_password()
    student.save()


def purge(find, code, admin, reason, results_path):
    """Delete everything in scope or nothing. Returns files that could not be deleted."""
    with transaction.atomic():
        with connection.cursor() as cursor:  # Nothing can be submitted meanwhile.
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CHAIN_LOCK])
        scope = find()
        if scope.code != code:
            raise PurgeRefused(
                "The data changed since the dry run. Run it again without --confirm."
            )
        # Wait for results being saved now, so their files are deleted as well.
        list(ScreeningJob.objects.select_for_update().filter(submission__in=scope.submissions))
        submissions = list(
            scope.submissions.select_related(
                "text_result__model_version", "video_result"
            ).prefetch_related("reviews")
        )
        files = [submission.file.name for submission in submissions]
        files += VideoFrame.objects.filter(result__submission__in=scope.submissions).values_list(
            "image", flat=True
        )
        rows = [anonymous_row(submission) for submission in submissions]
        for submission in submissions:
            if not PurgeRecord.objects.filter(submission_id=submission.pk).exists():
                PurgeRecord.objects.create(submission_id=submission.pk, admin=admin, reason=reason)
            record(admin, AuditEvent.Action.PURGE, submission)
            submission.delete()
        for student in scope.students:
            anonymise(student)
            record(admin, AuditEvent.Action.PURGE, student)
        if rows:
            save_results(rows, results_path)
    failed = []
    for name in files:  # Only after the database has agreed to everything.
        try:
            default_storage.delete(name)
        except OSError:
            failed.append(name)
    return failed
