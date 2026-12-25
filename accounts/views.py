from django.contrib import admin, messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy

from audit.models import AuditEvent, record

from .forms import EmailLoginForm


class LoginView(auth_views.LoginView):
    form_class = EmailLoginForm


@login_not_required
def admin_login(request):
    """Send admin sign-ins through the main login page, so one set of limits applies."""
    if admin.site.has_permission(request):
        return redirect("admin:index")
    if request.user.is_authenticated:
        raise PermissionDenied
    return redirect_to_login(request.GET.get("next") or reverse("admin:index"))


class PasswordSetView(auth_views.PasswordResetConfirmView):
    template_name = "registration/password_form.html"
    success_url = reverse_lazy("login")
    extra_context = {"heading": "Choose your password"}

    def form_valid(self, form):
        response = super().form_valid(form)
        record(self.user, AuditEvent.Action.PASSWORD_CHANGE, self.user)
        messages.success(self.request, "Your password is set. You can now sign in.")
        return response


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "registration/password_form.html"
    success_url = reverse_lazy("dashboard")
    extra_context = {"heading": "Change your password", "validlink": True}

    def form_valid(self, form):
        response = super().form_valid(form)
        record(self.request.user, AuditEvent.Action.PASSWORD_CHANGE, self.request.user)
        messages.success(self.request, "Your password has been changed.")
        return response
