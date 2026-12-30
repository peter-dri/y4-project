from django.contrib import admin

from .models import ModelVersion


@admin.register(ModelVersion)
class ModelVersionAdmin(admin.ModelAdmin):
    """Read-only. Models are trained, evaluated and activated from the command line."""

    list_display = ["version", "type", "trained_at", "active"]
    fields = [
        *("version", "type", "trained_at", "active", "configuration", "metrics"),
        *("artifact", "artifact_sha256"),
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
