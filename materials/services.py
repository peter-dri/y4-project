import hashlib
import uuid

from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from audit.models import AuditEvent, record
from submissions.validation import clean_filename
from units.models import Unit

from .models import CourseMaterial
from .processing import request_comparison


def add_material(unit, assignment, uploader, upload, extension):
    """Store a validated file. Returns (material, created); the same file is not added twice."""
    digest = hashlib.sha256()
    for chunk in upload.chunks():
        digest.update(chunk)
    upload.seek(0)
    stored = default_storage.save(f"materials/{uuid.uuid4().hex}{extension}", upload)
    try:
        with transaction.atomic():
            Unit.objects.select_for_update(no_key=True).get(pk=unit.pk)
            material, created = CourseMaterial.objects.get_or_create(
                unit=unit,
                assignment=assignment,
                file_sha256=digest.hexdigest(),
                removed_at=None,
                defaults={
                    "file": stored,
                    "original_filename": clean_filename(upload.name),
                    "uploader": uploader,
                },
            )
            if created:
                record(uploader, AuditEvent.Action.MATERIAL_ADD, material)
    except BaseException:
        default_storage.delete(stored)
        raise
    if not created:
        default_storage.delete(stored)
    return material, created


@transaction.atomic
def remove_material(material, actor):
    """Stop using it for undecided work. Reports that already have a decision keep it."""
    current = CourseMaterial.objects.select_for_update().get(pk=material.pk)
    if current.removed_at:
        return
    current.removed_at = timezone.now()
    current.save(update_fields=["removed_at"])
    if current.status == CourseMaterial.Status.READY:
        request_comparison(current)
    record(actor, AuditEvent.Action.MATERIAL_REMOVE, current)
