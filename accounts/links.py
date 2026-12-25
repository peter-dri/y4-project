"""One-time links that let a person choose their own password."""

import csv
import io
from urllib.parse import quote

from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode


def password_link(request, user):
    path = reverse(
        "password_set",
        kwargs={
            "uidb64": urlsafe_base64_encode(force_bytes(user.pk)),
            "token": default_token_generator.make_token(user),
        },
    )
    return request.build_absolute_uri(path)


def spreadsheet_safe(value):
    """Stop a spreadsheet from running a cell as a formula."""
    return f"'{value}" if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def links_as_data_uri(people):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["name", "email", "id_number", "link"])
    for user, link in people:
        cells = [user.name, user.email, user.id_number, link]
        writer.writerow([spreadsheet_safe(cell) for cell in cells])
    return "data:text/csv;charset=utf-8," + quote(output.getvalue())
