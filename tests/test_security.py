import pytest
from django.conf import settings as django_settings
from django.core.management import CommandError, call_command
from django.test import RequestFactory
from django.urls import URLPattern, get_resolver, reverse

from accounts.models import User
from audit.models import AuditEvent
from core.network import client_ip
from submissions.models import Submission
from submissions.services import TooManyVersions
from submissions.verification import verify_chain
from units.models import Unit

from .conftest import docx
from .documents import docx_bytes, prose
from .test_reviews import text_of
from .test_worker import send

PUBLIC = {"home", "healthz", "login", "logout", "password_set"}


def test_every_page_needs_a_login(client, db):
    names = [p for p in get_resolver().url_patterns if isinstance(p, URLPattern) and p.name]
    checked = 0
    for pattern in names:
        if pattern.name in PUBLIC:
            continue
        values = {name: 1 for name in pattern.pattern.converters}
        for method in (client.get, client.post):
            response = method(reverse(pattern.name, kwargs=values))
            assert response.status_code == 302 and "/login/" in response["Location"], pattern.name
        checked += 1
    assert checked >= 15


def test_pages_restrict_what_may_load(client, world):
    policy = client.get("/")["Content-Security-Policy"]
    assert "default-src 'none'" in policy and "unsafe" not in policy
    client.force_login(world.admin)
    pages = ["/dashboard/", "/records/check/", "/admin/", "/admin/accounts/user/import/"]
    for page in pages:
        response = client.get(page)
        body = response.content.decode()
        assert (
            response["Content-Security-Policy"] == policy
            and "no-store" in response["Cache-Control"]
        )
        # The policy would silently break these.
        assert "<style" not in body and " style=" not in body and " onclick=" not in body


def test_forwarded_addresses_are_used_only_behind_our_proxy(settings):
    request = RequestFactory().get(
        "/", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="1.1.1.1, 2.2.2.2"
    )
    assert client_ip(request) == "10.0.0.1"
    settings.TRUST_PROXY = True
    assert client_ip(request) == "2.2.2.2"  # The first one could be invented by the visitor.


def test_a_made_up_address_does_not_avoid_the_login_limit(client, world):
    for number in range(6):
        response = client.post(
            "/login/",
            {"username": "student-a@example.org", "password": "wrong"},
            HTTP_X_FORWARDED_FOR=f"9.9.9.{number}",
        )
    assert response.status_code == 429


def test_daily_limit_on_versions(client, world, assignment, settings):
    settings.MAX_VERSIONS_PER_DAY = 2
    world.unit_a.students.add(world.student_b)
    for number in (5, 10):
        send(assignment, world.student_a, docx_bytes(prose(number)))
    with pytest.raises(TooManyVersions):
        send(assignment, world.student_a, docx_bytes(prose(15)))
    client.force_login(world.student_a)
    page = client.post(f"/assignments/{assignment.pk}/", {"file": docx()}, follow=True)
    assert "Try tomorrow" in text_of(page)
    send(assignment, world.student_b, docx_bytes(prose(5)))
    assert Submission.objects.count() == 3 and verify_chain().ok


def test_audit_log_never_names_people(client, world):
    client.force_login(world.admin)
    address = f"/admin/units/unit/{world.unit_a.pk}/change/"
    link = world.unit_a.enrolment_set.get()
    lecturer = world.unit_a.unitlecturer_set.get()
    data = {
        "code": "COSC 401",
        "title": "Unit A",
        "unitlecturer_set-TOTAL_FORMS": 1,
        "unitlecturer_set-INITIAL_FORMS": 1,
        "unitlecturer_set-0-id": lecturer.pk,
        "unitlecturer_set-0-unit": world.unit_a.pk,
        "unitlecturer_set-0-lecturer": world.lecturer_a.pk,
        "enrolment_set-TOTAL_FORMS": 1,
        "enrolment_set-INITIAL_FORMS": 1,
        "enrolment_set-0-id": link.pk,
        "enrolment_set-0-unit": world.unit_a.pk,
        "enrolment_set-0-student": world.student_a.pk,
        "enrolment_set-0-DELETE": "on",
    }
    assert client.post(address, data).status_code == 302
    event = AuditEvent.objects.get(action="admin_change")
    assert event.detail == {
        "changes": [{"deleted": {"name": "enrolment"}}],
        "accounts": [{"action": "deleted", "account": world.student_a.pk}],
    }


def test_demo_data(client, db, settings, capsys):
    with pytest.raises(CommandError, match="only for development"):
        call_command("load_demo_data")
    settings.DEBUG = True
    call_command("load_demo_data")
    out = capsys.readouterr().out
    unit = Unit.objects.get()
    assert "made-up" in unit.title and Submission.objects.count() == 3
    assert set(Submission.objects.values_list("status", flat=True)) == {"complete"}
    assert verify_chain().ok
    passwords = dict(line.split() for line in out.splitlines() if line.startswith("  demo-"))
    client.post(
        "/login/",
        {
            "username": "demo-student1@example.org",
            "password": passwords["demo-student1@example.org"],
        },
    )
    decided = Submission.objects.get(student__email="demo-student1@example.org", kind="text")
    page = text_of(client.get(f"/submissions/{decided.pk}/report/"))
    assert "Demo note" in page and "Demo response" in page and "no trained model" in page
    call_command("load_demo_data")  # Safe to repeat: only the passwords change.
    assert Submission.objects.count() == 3 and User.objects.count() == 5
    assert django_settings.DEBUG
