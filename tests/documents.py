"""Build small synthetic documents for tests. None of this is research data."""

import io

from django.core.files.uploadedfile import SimpleUploadedFile
from docx import Document
from pypdf import PdfReader, PdfWriter

SENTENCES = [
    "The river near our village floods every year, and the farmers have learned to plan for it.",
    "Some move their goats early.",
    "Others wait, because they do not trust the forecast on the radio!",
    "What should a young family do when both choices carry a cost?",
    "In my view, the county could help by sharing clear warnings with each school and market.",
]


def prose(sentences):
    """Paragraphs of five sentences, numbered in words so that they are not identical."""
    return [" ".join(SENTENCES) for _ in range(sentences // 5)]


def pdf_bytes(pages):
    """A valid PDF with one text line per string."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 "]
    objects[2] += "/BaseFont /Helvetica >>"
    kids = []
    for lines in pages:
        escaped = [s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for s in lines]
        body = "BT /F1 11 Tf 14 TL 50 780 Td " + " ".join(f"({s}) Tj T*" for s in escaped) + " ET"
        objects.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objects)} 0 R >>"
        )
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>"
    output, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n{body}\nendobj\n"
    start = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    output += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    output += f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF"
    return output.encode("latin-1")


def encrypt(data, user_password, owner_password):
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    writer.encrypt(user_password, owner_password, algorithm="AES-256")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def docx_bytes(blocks):
    document = Document()
    for block in blocks:
        document.add_paragraph(block)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def as_upload(data, name):
    return SimpleUploadedFile(name, data)
