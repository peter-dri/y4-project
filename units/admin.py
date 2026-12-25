from django.contrib import admin

from audit.admin import AuditedAdmin

from .models import Enrolment, Unit, UnitLecturer


class LecturerInline(admin.TabularInline):
    model = UnitLecturer
    autocomplete_fields = ["lecturer"]
    extra = 0


class EnrolmentInline(admin.TabularInline):
    model = Enrolment
    autocomplete_fields = ["student"]
    extra = 0


@admin.register(Unit)
class UnitAdmin(AuditedAdmin):
    list_display = ["code", "title"]
    search_fields = ["code", "title"]
    inlines = [LecturerInline, EnrolmentInline]
