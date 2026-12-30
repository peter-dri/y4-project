from django.contrib import admin
from django.contrib.auth import get_user_model

from .models import AuditEvent, record


def without_names(message):
    """Say what kind of thing changed. The audit log is permanent, so it must not name anyone."""
    if not isinstance(message, list):
        return ""
    return [
        {action: {key: value for key, value in detail.items() if key != "object"}}
        for item in message
        for action, detail in item.items()
    ]


class AuditedAdmin(admin.ModelAdmin):
    """Copy every change made in the admin site to the audit log."""

    def log_addition(self, request, obj, message):
        record(request.user, AuditEvent.Action.ADMIN_ADD, obj, **self.details(request, message))
        return super().log_addition(request, obj, message)

    def save_formset(self, request, form, formset, change):
        """Note which accounts were linked or unlinked, by number, for the log entry."""
        super().save_formset(request, form, formset, change)
        links = [("added", link) for link in formset.new_objects]
        links += [("changed", link) for link, _ in formset.changed_objects]
        links += [("deleted", link) for link in formset.deleted_objects]
        request.audit_accounts = getattr(request, "audit_accounts", []) + [
            {"action": action, "account": getattr(link, field.attname)}
            for action, link in links
            for field in link._meta.fields
            if field.related_model is get_user_model()
        ]

    def details(self, request, message):
        accounts = getattr(request, "audit_accounts", [])
        return {"changes": without_names(message)} | ({"accounts": accounts} if accounts else {})

    def log_change(self, request, obj, message):
        record(request.user, AuditEvent.Action.ADMIN_CHANGE, obj, **self.details(request, message))
        return super().log_change(request, obj, message)

    def log_deletions(self, request, queryset):
        for obj in queryset:
            record(request.user, AuditEvent.Action.ADMIN_DELETE, obj)
        return super().log_deletions(request, queryset)


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ["time", "actor", "action", "object_type", "object_id"]
    list_filter = ["action", "time"]
    list_select_related = ["actor"]
    search_fields = ["actor__name", "actor__id_number", "object_id"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
