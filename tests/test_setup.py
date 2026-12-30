import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import OperationalError
from django.urls import reverse

ROOT = Path(__file__).resolve().parent.parent


def load_settings(**overrides):
    """Import settings in a clean process, so environment changes take effect."""
    code = (
        "import json, config.settings as s; "
        "print(json.dumps({k: getattr(s, k, None) for k in "
        "('DEBUG', 'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE', 'SECURE_SSL_REDIRECT')}))"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={**os.environ, **overrides},
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_home_shows_screening_notice(client):
    response = client.get(reverse("home"))
    assert response.status_code == 200
    assert "They are not proof of authorship or misconduct." in response.content.decode()


@pytest.mark.django_db
def test_healthz_ok(client):
    response = client.get(reverse("healthz"))
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_healthz_reports_database_failure_without_details(client):
    with patch("core.views.connection.cursor", side_effect=OperationalError("secret-host")):
        response = client.get(reverse("healthz"))
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


@pytest.mark.django_db
def test_custom_user_password_is_hashed():
    user = get_user_model().objects.create_user(
        "synthetic@example.org", "synthetic-pass-123", name="S", id_number="S/1", role="student"
    )
    assert user._meta.label == "accounts.User"
    assert user.password != "synthetic-pass-123"
    assert user.check_password("synthetic-pass-123")


@pytest.mark.parametrize("key", ["", "change-me"])
def test_settings_reject_missing_secret_key(key):
    result = load_settings(DJANGO_SECRET_KEY=key)
    assert result.returncode != 0
    assert "Set DJANGO_SECRET_KEY" in result.stderr


def test_settings_reject_missing_record_key():
    result = load_settings(RECORD_KEY="change-me")
    assert result.returncode != 0
    assert "Set RECORD_KEY" in result.stderr


def test_settings_reject_other_databases():
    result = load_settings(DATABASE_URL="sqlite:///test.sqlite3")
    assert result.returncode != 0
    assert "must point to PostgreSQL" in result.stderr


def test_production_settings_are_secure():
    result = load_settings(DJANGO_DEBUG="false", DJANGO_SECURE_SSL_REDIRECT="true")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "DEBUG": False,
        "SESSION_COOKIE_SECURE": True,
        "CSRF_COOKIE_SECURE": True,
        "SECURE_SSL_REDIRECT": True,
    }
