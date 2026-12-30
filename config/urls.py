from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import path

from accounts import views as account_views
from core import views as core_views
from reviews import views as review_views
from submissions import views as submission_views
from units import views as unit_views

urlpatterns = [
    path("", core_views.home, name="home"),
    path("healthz/", core_views.healthz, name="healthz"),
    path("login/", account_views.LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("password/", account_views.PasswordChangeView.as_view(), name="password_change"),
    path(
        "password/set/<uidb64>/<token>/",
        account_views.PasswordSetView.as_view(),
        name="password_set",
    ),
    path("dashboard/", unit_views.dashboard, name="dashboard"),
    path("units/<int:pk>/", unit_views.unit_detail, name="unit_detail"),
    path(
        "units/<int:unit_pk>/assignments/add/",
        submission_views.assignment_create,
        name="assignment_create",
    ),
    path("assignments/<int:pk>/", submission_views.assignment_detail, name="assignment_detail"),
    path("assignments/<int:pk>/edit/", submission_views.assignment_edit, name="assignment_edit"),
    path("submissions/<int:pk>/", submission_views.submission_detail, name="submission_detail"),
    path("submissions/<int:pk>/file/", submission_views.submission_file, name="submission_file"),
    path("submissions/<int:pk>/report/", review_views.report, name="report"),
    path("submissions/<int:pk>/decision/", review_views.decide, name="decide"),
    path("submissions/<int:pk>/reopen/", review_views.reopen, name="reopen"),
    path("submissions/<int:pk>/response/", review_views.respond, name="respond"),
    path("records/check/", submission_views.verify, name="verify_records"),
    path("admin/login/", account_views.admin_login),
    path("admin/", admin.site.urls),
]
