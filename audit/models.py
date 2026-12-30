from django.conf import settings
from django.db import models

from core.append_only import AppendOnlyModel


class AuditEvent(AppendOnlyModel):
    """Who did what, and when. Never store submission text or password links here."""

    class Action(models.TextChoices):
        LOGIN = "login", "Signed in"
        PASSWORD_CHANGE = "password_change", "Set a password"
        PASSWORD_LINK = "password_link", "Created a password link"
        USER_IMPORT = "user_import", "Imported users"
        ADMIN_ADD = "admin_add", "Added a record"
        ADMIN_CHANGE = "admin_change", "Changed a record"
        ADMIN_DELETE = "admin_delete", "Deleted a record"
        ASSIGNMENT_ADD = "assignment_add", "Added an assignment"
        ASSIGNMENT_CHANGE = "assignment_change", "Changed an assignment"
        MATERIAL_ADD = "material_add", "Added course material"
        MATERIAL_REMOVE = "material_remove", "Removed course material"
        SUBMIT = "submit", "Submitted work"
        DOWNLOAD = "download", "Downloaded a submission"
        VERIFY = "verify", "Checked submission records"
        PURGE = "purge", "Deleted study data"
        REPORT_VIEW = "report_view", "Opened an evidence report"
        DECISION = "decision", "Recorded a decision"
        REOPEN = "reopen", "Reopened resubmission"
        RESPONSE = "response", "Responded to a report"

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=30, choices=Action)
    object_type = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=50, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    time = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-time", "-pk"]

    def __str__(self):
        return f"{self.get_action_display()} at {self.time:%Y-%m-%d %H:%M}"


def record(actor, action, obj=None, **detail):
    return AuditEvent.objects.create(
        actor=actor,
        action=action,
        object_type=obj._meta.label if obj else "",
        object_id=str(obj.pk) if obj else "",
        detail=detail,
    )
