from django.contrib import admin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.template.response import TemplateResponse
from django.urls import path

from audit.admin import AuditedAdmin
from audit.models import AuditEvent, record

from .forms import UserImportForm
from .importing import COLUMNS, ImportFailed, import_users
from .links import links_as_data_uri, password_link
from .models import User

admin.site.site_header = admin.site.site_title = "Academic Integrity Platform"
admin.site.index_title = "Manage accounts and units"
admin.site.unregister(Group)  # Roles replace groups.


@admin.register(User)
class UserAdmin(AuditedAdmin):
    fields = ["name", "email", "id_number", "role", "is_active", "last_login", "date_joined"]
    list_display = ["name", "id_number", "email", "role", "is_active", "last_login"]
    list_filter = ["role", "is_active"]
    search_fields = ["name", "email", "id_number"]
    ordering = ["name"]
    actions = ["issue_password_links"]

    def get_readonly_fields(self, request, obj=None):
        # Admins cannot lock themselves out by accident.
        own = ["role", "is_active"] if obj and obj.pk == request.user.pk else []
        return ["last_login", "date_joined", *own]

    def has_delete_permission(self, request, obj=None):
        return False  # Deactivate instead, so history keeps its owner.

    def save_model(self, request, obj, form, change):
        if not change:
            obj.set_unusable_password()
        super().save_model(request, obj, form, change)

    def get_urls(self):
        view = self.admin_site.admin_view(self.import_view)
        return [path("import/", view, name="accounts_user_import"), *super().get_urls()]

    def render_links(self, request, users, title):
        people = [(user, password_link(request, user)) for user in users]
        context = {
            **self.admin_site.each_context(request),
            "opts": self.opts,
            "title": title,
            "people": people,
            "download": links_as_data_uri(people),
        }
        response = TemplateResponse(request, "admin/accounts/user/links.html", context)
        response["Cache-Control"] = "no-store"
        return response

    @admin.action(description="Create password links for selected users", permissions=["change"])
    def issue_password_links(self, request, queryset):
        users = list(queryset.filter(is_active=True))
        with transaction.atomic():
            for user in users:
                record(request.user, AuditEvent.Action.PASSWORD_LINK, user)
        return self.render_links(request, users, "Password links")

    def import_view(self, request):
        if not self.has_add_permission(request):
            raise PermissionDenied
        form = UserImportForm(request.POST or None, request.FILES or None)
        errors = []
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
                    result = import_users(form.cleaned_data["file"].read())
                    for user in result.created:
                        record(request.user, AuditEvent.Action.USER_IMPORT, user)
                    record(
                        request.user,
                        AuditEvent.Action.USER_IMPORT,
                        created=len(result.created),
                        unit_links=result.links_added,
                    )
            except ImportFailed as exc:
                errors = exc.errors
            else:
                title = (
                    f"Import complete: {len(result.created)} accounts created, "
                    f"{result.links_added} unit links added"
                )
                return self.render_links(request, result.created, title)
        context = {
            **self.admin_site.each_context(request),
            "opts": self.opts,
            "title": "Import users",
            "form": form,
            "errors": errors[:50],
            "more_errors": max(len(errors) - 50, 0),
            "columns": ",".join(COLUMNS),
        }
        return TemplateResponse(request, "admin/accounts/user/import.html", context)
