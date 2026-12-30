"""Recalculate the whole record chain and compare it with the outside copy."""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from django.core.files.storage import default_storage
from django.db.models import Exists, OuterRef
from django.utils import timezone

from .chain import GENESIS_HASH, format_time, pseudonym, record_hash
from .models import PurgeRecord, Submission, SubmissionRecord


@dataclass
class Report:
    records: int = 0
    purged: int = 0
    problems: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.problems


def read_exports():
    """Every exported (sequence, hash), oldest first. Raises ValueError if unreadable."""
    path = Path(settings.CHAIN_EXPORT_FILE)
    if not path.is_file():
        return []
    try:
        lines = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
        return [(int(line["sequence"]), str(line["record_hash"])) for line in lines]
    except (OSError, UnicodeDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"The outside copy cannot be read: {exc}") from exc


def compare_exports(exports, hashes):
    problems = []
    for sequence, exported in exports:
        if sequence not in hashes:
            problems.append(f"Record {sequence} is in the outside copy but not in the database")
        elif hashes[sequence] != exported:
            problems.append(f"Record {sequence} differs from the outside copy")
    return problems


def stored_file_hash(name):
    with default_storage.open(name, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def check_file(row, submission, purged, report):
    if submission and submission.file and default_storage.exists(submission.file.name):
        try:
            if stored_file_hash(submission.file.name) != row.file_sha256:
                report.problems.append(f"Record {row.sequence}: the file has been changed")
        except OSError:
            report.problems.append(f"Record {row.sequence}: the file cannot be read")
    elif row.submission_id in purged:
        report.purged += 1
    else:
        missing = "file" if submission else "submission"
        report.problems.append(f"Record {row.sequence}: the {missing} is missing")


def verify_chain():
    report = Report()
    # Read the outside copy first, so a submission made meanwhile cannot look like a mismatch.
    try:
        exports = read_exports()
    except ValueError as exc:
        exports = []
        report.problems.append(str(exc))
    else:
        if not exports:
            report.warnings.append(
                "There is no outside copy to compare with. Run export_latest_hash."
            )

    rows = list(SubmissionRecord.objects.order_by("sequence"))
    submissions = Submission.objects.in_bulk()
    purged = set(PurgeRecord.objects.values_list("submission_id", flat=True))
    report.records = len(rows)

    expected_sequence, previous_hash = 1, GENESIS_HASH
    for row in rows:
        where = f"Record {row.sequence}"
        if row.sequence != expected_sequence:
            report.problems.append(f"Records are missing before record {row.sequence}")
        if row.previous_hash != previous_hash:
            report.problems.append(f"{where}: the link to the previous record is broken")
        fields = {
            name: getattr(row, name)
            for name in (
                "sequence",
                "submission_id",
                "student_pseudonym",
                "assignment_id",
                "file_sha256",
                "submitted_at",
                "previous_hash",
            )
        }
        if record_hash(**fields) != row.record_hash:
            report.problems.append(f"{where}: the record has been changed")
        submission = submissions.get(row.submission_id)
        if submission and (
            pseudonym(submission.student_id, settings.RECORD_KEY),
            submission.assignment_id,
            submission.submitted_at,
        ) != (row.student_pseudonym, row.assignment_id, row.submitted_at):
            report.problems.append(f"{where}: the submission's details do not match the record")
        check_file(row, submission, purged, report)
        expected_sequence, previous_hash = row.sequence + 1, row.record_hash

    recorded = SubmissionRecord.objects.filter(submission_id=OuterRef("pk"))
    for pk in Submission.objects.filter(~Exists(recorded)).values_list("pk", flat=True):
        report.problems.append(f"Submission {pk} has no record")
    report.problems += compare_exports(exports, {row.sequence: row.record_hash for row in rows})
    return report


def export_latest():
    """Append the latest hash to the outside copy. Returns the record, or None if none exist.

    Refuses if the database no longer matches earlier exports, so a scheduled export
    cannot hide tampering by adding a fresh hash on top.
    """
    exports = read_exports()
    hashes = dict(
        SubmissionRecord.objects.filter(sequence__in=[s for s, _ in exports]).values_list(
            "sequence", "record_hash"
        )
    )
    problems = compare_exports(exports, hashes)
    if problems:
        raise ValueError("; ".join(problems))
    last = SubmissionRecord.objects.order_by("-sequence").first()
    if last and (not exports or exports[-1][0] != last.sequence):
        path = Path(settings.CHAIN_EXPORT_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        line = {
            "sequence": last.sequence,
            "record_hash": last.record_hash,
            "exported_at": format_time(timezone.now()),
        }
        with path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(line) + "\n")
    return last
