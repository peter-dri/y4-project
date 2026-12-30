"""The tamper-evident record chain. Pure functions with no Django dependency."""

import hashlib
import hmac
import json
from datetime import UTC

GENESIS_HASH = "0" * 64


def format_time(moment):
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def pseudonym(student_pk, key):
    """A stable ID that cannot be linked to a student without the secret key."""
    return hmac.new(key.encode(), f"student:{student_pk}".encode(), hashlib.sha256).hexdigest()


def record_hash(
    *,
    sequence,
    submission_id,
    student_pseudonym,
    assignment_id,
    file_sha256,
    submitted_at,
    previous_hash,
):
    """SHA-256 of the fields as canonical JSON. Changing this breaks existing chains."""
    fields = {
        "sequence": sequence,
        "submission_id": submission_id,
        "student_pseudonym": student_pseudonym,
        "assignment_id": assignment_id,
        "file_sha256": file_sha256,
        "submitted_at": format_time(submitted_at),
        "previous_hash": previous_hash,
    }
    text = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
