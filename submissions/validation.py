"""Check uploads by size, extension and content. Never trusts the browser's content type."""

import re
import zipfile
from pathlib import PurePath

from django.conf import settings
from django.core.exceptions import ValidationError

TEXT, VIDEO = "text", "video"
KINDS = {".pdf": TEXT, ".docx": TEXT, ".mp4": VIDEO, ".mov": VIDEO, ".webm": VIDEO}
MAX_DOCX_ENTRIES = 5000
MAX_DOCX_UNPACKED = 200 * 1024 * 1024
OLD_MOV_ATOMS = {b"moov", b"mdat", b"wide", b"free", b"skip"}


def clean_filename(name):
    name = re.sub(r"[\x00-\x1f\x7f]", "", PurePath(name.replace("\\", "/")).name).strip()
    stem, suffix = PurePath(name).stem, PurePath(name).suffix
    return f"{stem[: 200 - len(suffix)]}{suffix}"


def check_docx(file):
    """Look only at the zip index, so a zip bomb is never unpacked here."""
    try:
        with zipfile.ZipFile(file) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, NotImplementedError, OSError, ValueError):
        return False
    if len(entries) > MAX_DOCX_ENTRIES or sum(e.file_size for e in entries) > MAX_DOCX_UNPACKED:
        raise ValidationError("This document unpacks to an unusually large size.")
    return {"[Content_Types].xml", "word/document.xml"} <= {e.filename for e in entries}


def content_matches(file, extension):
    file.seek(0)
    head = file.read(4096)
    file.seek(0)
    if extension == ".pdf":
        return b"%PDF-" in head[:1024]
    if extension == ".docx":
        return check_docx(file)
    if extension == ".mp4":
        return head[4:8] == b"ftyp"
    if extension == ".mov":
        return head[4:8] == b"ftyp" or head[4:8] in OLD_MOV_ATOMS
    if extension == ".webm":
        return head.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in head
    return False


def validate_upload(file, accepted_kinds):
    """Return the kind and extension, or raise ValidationError with a helpful message."""
    extension = PurePath(file.name).suffix.lower()
    allowed = [ext for ext, kind in KINDS.items() if kind in accepted_kinds]
    if extension not in allowed:
        names = ", ".join(ext[1:].upper() for ext in allowed)
        raise ValidationError(f"This assignment accepts these file types: {names}.")
    kind = KINDS[extension]
    limit = settings.MAX_VIDEO_BYTES if kind == VIDEO else settings.MAX_TEXT_BYTES
    if not file.size:
        raise ValidationError("The file is empty.")
    if file.size > limit:
        raise ValidationError(f"The file is larger than the {limit // (1024 * 1024)} MB limit.")
    try:
        matches = content_matches(file, extension)
    finally:
        file.seek(0)
    if not matches:
        raise ValidationError(
            f"The file's content does not look like {extension[1:].upper()}. "
            "It may be damaged or have the wrong file extension."
        )
    return kind, extension
