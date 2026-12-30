import hashlib
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import connection, transaction
from django.utils import timezone

from audit.models import AuditEvent, record
from reviews.rules import is_closed
from screening.models import ScreeningJob

from .chain import GENESIS_HASH, pseudonym, record_hash
from .models import Submission, SubmissionRecord
from .validation import clean_filename

CHAIN_LOCK = 7_301_001  # Any fixed number, used only for this lock.


class SubmissionsClosed(Exception):
    """A decision has been recorded, so this student cannot submit another version."""


class TooManyVersions(Exception):
    """This student has reached the daily limit for this assignment."""


def append_record(submission, file_sha256):
    """Add the next record. The caller must hold the chain lock in this transaction."""
    last = SubmissionRecord.objects.order_by("-sequence").first()
    fields = {
        "sequence": last.sequence + 1 if last else 1,
        "submission_id": submission.pk,
        "student_pseudonym": pseudonym(submission.student_id, settings.RECORD_KEY),
        "assignment_id": submission.assignment_id,
        "file_sha256": file_sha256,
        "submitted_at": submission.submitted_at,
        "previous_hash": last.record_hash if last else GENESIS_HASH,
    }
    return SubmissionRecord.objects.create(**fields, record_hash=record_hash(**fields))


def submit(assignment, student, upload, kind, extension):
    """Store a validated upload and its record. Returns (submission, created).

    Sending the same file twice in a row, such as by a double click, returns the
    existing submission instead of making a new version.
    """
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    file_sha256 = digest.hexdigest()
    upload.seek(0)
    # Slow work happens before the lock, so others wait only for a few quick queries.
    stored = default_storage.save(f"submissions/{uuid.uuid4().hex}{extension}", upload)
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CHAIN_LOCK])
            if is_closed(assignment, student):
                raise SubmissionsClosed
            latest = Submission.objects.filter(assignment=assignment, student=student).first()
            last_record = latest.record if latest else None
            created = last_record is None or last_record.file_sha256 != file_sha256
            if created:
                since = timezone.now() - timedelta(days=1)
                recent = Submission.objects.filter(
                    assignment=assignment, student=student, submitted_at__gt=since
                )
                if recent.count() >= settings.MAX_VERSIONS_PER_DAY:
                    raise TooManyVersions
                latest = Submission.objects.create(
                    assignment=assignment,
                    student=student,
                    file=stored,
                    original_filename=clean_filename(upload.name),
                    kind=kind,
                    size=upload.size,
                    version=latest.version + 1 if latest else 1,
                    submitted_at=timezone.now(),
                )
                append_record(latest, file_sha256)
                ScreeningJob.objects.create(submission=latest)
                record(student, AuditEvent.Action.SUBMIT, latest)
    except BaseException:
        default_storage.delete(stored)
        raise
    if not created:
        default_storage.delete(stored)
    return latest, created
