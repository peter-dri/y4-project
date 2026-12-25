import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from accounts.importing import ImportFailed, import_users
from accounts.links import spreadsheet_safe
from accounts.models import User
from audit.models import AuditEvent

HEADER = "name,email,id_number,role,units\n"


def test_import_creates_accounts_and_links(world):
    result = import_users(
        "\ufeff".encode()
        + (
            HEADER
            + "Synthetic One,One@example.org,s/1,student,cosc 401;COSC 402\n"
            + "Synthetic Two,two@example.org,L/2,Lecturer,COSC 401\n"
        ).encode()
    )
    assert len(result.created) == 2 and result.links_added == 3
    student = User.objects.get(email="one@example.org")
    assert student.id_number == "S/1" and not student.has_usable_password()
    assert student.units_enrolled.count() == 2
    assert User.objects.get(id_number="L/2").units_taught.get() == world.unit_a


def test_import_adds_existing_person_to_new_unit(world):
    before = User.objects.count()
    row = f"Other Name,{world.student_a.email},{world.student_a.id_number},student,COSC 402\n"
    result = import_users((HEADER + row).encode())
    assert result.created == [] and result.links_added == 1
    assert User.objects.count() == before
    world.student_a.refresh_from_db()
    assert world.student_a.name == "Student-A" and world.student_a.has_usable_password()


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("X,x@example.org,X/1,admin,", "role must be"),
        ("X,not-an-email,X/1,student,", "valid email"),
        (",x@example.org,X/1,student,", "blank"),
        ("X,x@example.org,,student,", "blank"),
        ("X,x@example.org,X/1,student,NOPE 1", "unknown unit NOPE 1"),
        ("X,student-a@example.org,X/1,student,", "different details"),
        ("X,x@example.org,X/1,student", "number of columns"),
        ("X,x@example.org,X/1,student,,extra", "number of columns"),
    ],
)
def test_one_bad_row_cancels_the_whole_import(world, row, message):
    before = User.objects.count()
    good = "Good,good@example.org,G/1,student,COSC 401\n"
    with pytest.raises(ImportFailed) as caught:
        import_users((HEADER + good + row + "\n").encode())
    assert len(caught.value.errors) == 1
    assert "Line 3" in caught.value.errors[0] and message in caught.value.errors[0]
    assert User.objects.count() == before


@pytest.mark.parametrize(
    "raw", [b"", b"a,b\n1,2\n", HEADER.encode(), b"\xff\xfe\x00", b"PK\x00\x00", b'name,"x']
)
def test_unreadable_files_are_rejected(db, raw):
    with pytest.raises(ImportFailed):
        import_users(raw)


def test_import_page(client, world):
    client.force_login(world.admin)
    url = "/admin/accounts/user/import/"
    bad = SimpleUploadedFile("u.csv", (HEADER + "<b>,bad,X,student,\n").encode())
    page = client.post(url, {"file": bad}).content.decode()
    assert "Nothing was imported" in page

    good = SimpleUploadedFile("u.csv", (HEADER + "=1+1,n@example.org,N/1,student,\n").encode())
    response = client.post(url, {"file": good})
    assert "no-store" in response["Cache-Control"]
    assert "/password/set/" in response.content.decode()
    assert AuditEvent.objects.filter(action="user_import").count() == 2
    assert "password/set" not in str(list(AuditEvent.objects.values_list("detail", flat=True)))


def test_oversized_import_is_rejected(client, world):
    client.force_login(world.admin)
    big = SimpleUploadedFile("u.csv", b"x" * (1024 * 1024 + 1))
    page = client.post("/admin/accounts/user/import/", {"file": big}).content.decode()
    assert "larger than 1 MB" in page


def test_spreadsheet_formulas_are_disabled():
    assert spreadsheet_safe("=1+1") == "'=1+1"
    assert spreadsheet_safe("Jane") == "Jane"
