from django.contrib import admin

from .models import AuditEvent, record


class AuditedAdmin(admin.ModelAdmin):
    """Copy every change made in the admin site to the audit log."""

    def log_addition(self, request, obj, message):
        record(request.user, AuditEvent.Action.ADMIN_ADD, obj, changes=message)
        return super().log_addition(request, obj, message)

    def log_change(self, request, obj, message):
        record(request.user, AuditEvent.Action.ADMIN_CHANGE, obj, changes=message)
        return super().log_change(request, obj, message)

    def log_deletions(self, request, queryset):
        for obj in queryset:
            record(request.user, AuditEvent.Action.ADMIN_DELETE, obj, name=str(obj))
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
