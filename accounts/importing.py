"""Create accounts and unit links from a CSV file. All rows succeed or none do."""

import csv
import io
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q

from units.models import Enrolment, Unit, UnitLecturer

from .models import User, normalise_email, normalise_id_number

COLUMNS = ["name", "email", "id_number", "role", "units"]
MAX_ROWS = 2000


class ImportFailed(Exception):
    def __init__(self, errors):
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass
class ImportResult:
    created: list = field(default_factory=list)
    links_added: int = 0


def read_rows(raw):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFailed(["Save the file as CSV UTF-8 and try again."]) from None
    if "\0" in text:
        raise ImportFailed(["This does not look like a CSV file."])
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        header = [(name or "").strip().lower() for name in reader.fieldnames or []]
        if sorted(header) != sorted(COLUMNS):
            raise ImportFailed([f"The first line must be: {','.join(COLUMNS)}"])
        reader.fieldnames = header
        rows = []
        for row in reader:
            rows.append((reader.line_num, row))
            if len(rows) > MAX_ROWS:
                raise ImportFailed([f"Import at most {MAX_ROWS} rows at a time."])
    except csv.Error as exc:
        raise ImportFailed([f"The CSV file could not be read: {exc}"]) from None
    if not rows:
        raise ImportFailed(["The file has no rows."])
    return rows


def get_or_create_user(row, result):
    email = normalise_email(row["email"])
    id_number = normalise_id_number(row["id_number"])
    role = row["role"].strip().lower()
    if role not in (User.Role.STUDENT, User.Role.LECTURER):
        raise ValidationError("role must be student or lecturer")

    existing = list(User.objects.filter(Q(email=email) | Q(id_number=id_number)))
    if existing:
        user = existing[0]
        if len(existing) > 1 or (user.email, user.id_number, user.role) != (email, id_number, role):
            raise ValidationError("email or ID number belongs to an account with different details")
        if not user.is_active:
            raise ValidationError("this account is deactivated")
        return user

    user = User(name=row["name"], email=email, id_number=id_number, role=role)
    user.set_unusable_password()
    user.full_clean()
    user.save()
    result.created.append(user)
    return user


def import_users(raw):
    rows = read_rows(raw)
    units = {unit.code: unit for unit in Unit.objects.all()}
    result, errors = ImportResult(), []
    try:
        with transaction.atomic():
            for line, row in rows:
                if None in row or None in row.values():
                    errors.append(f"Line {line}: wrong number of columns")
                    continue
                codes = {code.strip().upper() for code in row["units"].split(";") if code.strip()}
                unknown = sorted(codes - units.keys())
                if unknown:
                    errors.append(f"Line {line}: unknown unit {', '.join(unknown)}")
                    continue
                try:
                    user = get_or_create_user(row, result)
                except ValidationError as exc:
                    errors.append(f"Line {line}: {' '.join(exc.messages)}")
                    continue
                for code in codes:
                    if user.role == User.Role.STUDENT:
                        _, added = Enrolment.objects.get_or_create(unit=units[code], student=user)
                    else:
                        _, added = UnitLecturer.objects.get_or_create(
                            unit=units[code], lecturer=user
                        )
                    result.links_added += added
            if errors:
                raise ImportFailed(errors)
    except IntegrityError:
        raise ImportFailed(["Accounts changed during the import. Please try again."]) from None
    return result
