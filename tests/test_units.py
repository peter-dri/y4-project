import pytest
from django.contrib.auth.models import AnonymousUser

from units.models import Unit


@pytest.mark.parametrize(
    ("who", "expected"),
    [
        ("student_a", ["COSC 401"]),
        ("student_b", ["COSC 402"]),
        ("lecturer_a", ["COSC 401"]),
        ("lecturer_b", ["COSC 402"]),
        ("admin", ["COSC 401", "COSC 402"]),
    ],
)
def test_people_see_only_their_units(client, world, who, expected):
    user = getattr(world, who)
    assert [unit.code for unit in Unit.objects.visible_to(user)] == expected
    client.force_login(user)
    page = client.get("/dashboard/").content.decode()
    for unit in (world.unit_a, world.unit_b):
        allowed = unit.code in expected
        assert (unit.code in page) == allowed
        status = client.get(f"/units/{unit.pk}/").status_code
        assert status == (200 if allowed else 404)


def test_anonymous_and_inactive_users_see_nothing(world):
    world.lecturer_a.is_active = False
    assert not Unit.objects.visible_to(world.lecturer_a).exists()
    assert not Unit.objects.visible_to(AnonymousUser()).exists()


def test_only_staff_see_the_student_list(client, world):
    url = f"/units/{world.unit_a.pk}/"
    client.force_login(world.student_a)
    assert "Enrolled students" not in client.get(url).content.decode()
    client.force_login(world.lecturer_a)
    page = client.get(url).content.decode()
    assert "Enrolled students" in page and world.student_a.id_number in page


def test_removing_enrolment_removes_access(client, world):
    client.force_login(world.student_a)
    world.student_a.enrolments.all().delete()
    assert client.get(f"/units/{world.unit_a.pk}/").status_code == 404
