import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.urls import reverse

from accounts.models import User
from audit.models import AuditEvent
from core.append_only import AppendOnlyError
from units.models import Unit

from .conftest import PASSWORD

LOGIN = "/login/"


def sign_in(client, email, password=PASSWORD, **extra):
    return client.post(LOGIN, {"username": email, "password": password}, **extra)


def test_login_ignores_email_case_and_is_audited(client, world):
    response = sign_in(client, "Student-A@Example.org")
    assert response.status_code == 302 and response.url == reverse("dashboard")
    event = AuditEvent.objects.get(action="login")
    assert event.actor == world.student_a


def test_inactive_user_cannot_sign_in(client, world):
    world.student_a.is_active = False
    world.student_a.save()
    assert sign_in(client, world.student_a.email).status_code == 200
    assert "_auth_user_id" not in client.session


def test_login_is_limited_per_person_and_address(client, world):
    for attempt in range(5):
        # Changing letter case must not give extra attempts.
        email = "student-a@example.org" if attempt % 2 else "STUDENT-A@example.org"
        response = sign_in(client, email, "wrong")
    assert response.status_code == 429
    assert sign_in(client, "student-a@example.org").status_code == 429
    # Others at the same address, and the same person elsewhere, are unaffected.
    assert sign_in(client, "student-b@example.org").status_code == 302
    client.logout()
    assert sign_in(client, "student-a@example.org", REMOTE_ADDR="10.0.0.9").status_code == 302


def test_login_does_not_redirect_to_other_sites(client, world):
    response = client.post(
        LOGIN, {"username": world.student_a.email, "password": PASSWORD, "next": "//evil.example"}
    )
    assert response.url == reverse("dashboard")


@pytest.mark.parametrize("path", ["/dashboard/", "/units/1/", "/password/", "/admin/"])
def test_private_pages_need_login(client, db, path):
    response = client.get(path, follow=True)
    assert response.redirect_chain[-1][0].startswith(LOGIN)


@pytest.mark.parametrize("path", ["/register/", "/signup/", "/accounts/signup/"])
def test_no_public_registration(client, db, path):
    assert client.get(path).status_code == 404


def test_admin_flags_follow_role(world):
    assert world.admin.is_staff and world.admin.is_superuser
    world.student_a.is_superuser = True
    world.student_a.save()
    assert not world.student_a.is_superuser


def test_database_rejects_admin_flags_on_other_roles(world):
    with pytest.raises(IntegrityError):
        User.objects.filter(pk=world.student_a.pk).update(is_superuser=True)


def test_role_cannot_change_while_linked_to_units(world):
    world.student_a.role = "lecturer"
    with pytest.raises(ValidationError):
        world.student_a.full_clean()


def test_audit_events_are_append_only(world, client):
    client.force_login(world.student_a)
    event = AuditEvent.objects.get()
    for change in (event.save, event.delete, AuditEvent.objects.all().delete):
        with pytest.raises(AppendOnlyError):
            change()
    with pytest.raises(AppendOnlyError):
        AuditEvent.objects.update(action="other")


def test_change_password(client, world):
    client.force_login(world.student_a)
    data = {"old_password": PASSWORD, "new_password1": "New-synthetic-9", "new_password2": ""}
    assert client.post("/password/", data).status_code == 200
    data["new_password2"] = data["new_password1"]
    assert client.post("/password/", data).status_code == 302
    world.student_a.refresh_from_db()
    assert world.student_a.check_password("New-synthetic-9")
    assert AuditEvent.objects.filter(action="password_change").count() == 1


@pytest.mark.parametrize("who", ["student_a", "lecturer_a"])
@pytest.mark.parametrize("path", ["", "login/", "accounts/user/", "accounts/user/import/"])
def test_only_admins_reach_admin_site(client, world, who, path):
    client.force_login(getattr(world, who))
    assert client.get(f"/admin/{path}", follow=True).status_code == 403


def test_admin_pages_open(client, world):
    client.force_login(world.admin)
    paths = [
        "/admin/",
        "/admin/accounts/user/",
        "/admin/accounts/user/add/",
        "/admin/accounts/user/import/",
        f"/admin/accounts/user/{world.student_a.pk}/change/",
        f"/admin/units/unit/{world.unit_a.pk}/change/",
        "/admin/audit/auditevent/",
    ]
    for path in paths:
        assert client.get(path).status_code == 200, path


def test_admin_adds_user_and_issues_working_link(client, world):
    client.force_login(world.admin)
    data = {
        "name": "New Student",
        "email": "New@Example.org",
        "id_number": "id/new",
        "role": "student",
        "is_active": "on",
    }
    assert client.post("/admin/accounts/user/add/", data).status_code == 302
    user = User.objects.get(email="new@example.org")
    assert user.id_number == "ID/NEW" and not user.has_usable_password()
    assert AuditEvent.objects.filter(action="admin_add", object_id=str(user.pk)).exists()

    response = client.post(
        "/admin/accounts/user/", {"action": "issue_password_links", "_selected_action": user.pk}
    )
    assert response.status_code == 200 and "no-store" in response["Cache-Control"]
    link = response.context["people"][0][1]
    client.logout()

    form_url = client.get(link, follow=True).redirect_chain[-1][0]
    passwords = {"new_password1": "Chosen-synthetic-9", "new_password2": "Chosen-synthetic-9"}
    assert client.post(form_url, passwords).url == LOGIN
    assert sign_in(client, "new@example.org", "Chosen-synthetic-9").status_code == 302
    client.logout()
    assert "no longer works" in client.get(link, follow=True).content.decode()


def test_admin_cannot_demote_self_or_delete_users(client, world):
    client.force_login(world.admin)
    url = f"/admin/accounts/user/{world.admin.pk}/change/"
    data = {"name": "Admin", "email": world.admin.email, "id_number": "ID/ADMIN", "role": "student"}
    client.post(url, data)
    world.admin.refresh_from_db()
    assert world.admin.role == "admin" and world.admin.is_active
    url = f"/admin/accounts/user/{world.student_a.pk}/delete/"
    assert client.post(url, {"post": "yes"}).status_code == 403


def test_unit_form_rejects_wrong_role_and_audits_enrolment(client, world):
    client.force_login(world.admin)
    unit = Unit.objects.create(code="cosc 403", title="Unit C")
    assert unit.code == "COSC 403"

    def enrol(person):
        return client.post(
            f"/admin/units/unit/{unit.pk}/change/",
            {
                "code": unit.code,
                "title": unit.title,
                "unitlecturer_set-TOTAL_FORMS": 0,
                "unitlecturer_set-INITIAL_FORMS": 0,
                "enrolment_set-TOTAL_FORMS": 1,
                "enrolment_set-INITIAL_FORMS": 0,
                "enrolment_set-0-student": person.pk,
            },
        )

    assert enrol(world.lecturer_a).status_code == 200
    assert not unit.students.exists()
    assert enrol(world.student_a).status_code == 302
    assert unit.students.get() == world.student_a
    event = AuditEvent.objects.get(action="admin_change")
    assert event.detail["accounts"] == [{"action": "added", "account": world.student_a.pk}]
    assert world.student_a.id_number not in str(event.detail)
