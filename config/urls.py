from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import path

from accounts import views as account_views
from core import views as core_views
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
    path("admin/login/", account_views.admin_login),
    path("admin/", admin.site.urls),
]
