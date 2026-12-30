import textwrap

import pytest

from screening.extraction import ExtractionError, extract, is_prose
from screening.features import Analysis, extract_features

from .documents import docx_bytes, encrypt, pdf_bytes, prose

COVER = ["Synthetic University", "Name: Example Student", "Reg: EX/001", "January 2027"]
BODY = [
    "1. Introduction",
    "The river near our village floods every year and the farmers have learned",
    "to plan for it, because the inter-",
    "national forecast is often late.",
    "They now listen to one another.",
]
REFERENCES = ["References", "Kamau, J. (2019). Rivers. Nairobi: Example Press."]


@pytest.fixture
def save(tmp_path):
    def write(data, name):
        path = tmp_path / name
        path.write_bytes(data)
        return str(path)

    return write


def test_pdf_leaves_out_cover_headings_and_references(save):
    result = extract(save(pdf_bytes([COVER, BODY, REFERENCES]), "a.pdf"))
    text = " ".join(result.text.split())
    assert "farmers have learned to plan for it, because the international forecast" in text
    assert text.endswith("They now listen to one another.")
    for left_out in ("Example Student", "Kamau", "Synthetic University"):
        assert left_out not in text
    assert result.excluded == ["cover page", "reference list"]


def test_pdf_leaves_out_running_headers_and_page_numbers(save):
    pages = [["Essay on rivers.", *BODY, str(number)] for number in range(1, 5)]
    text = extract(save(pdf_bytes(pages), "a.pdf")).text
    assert "Essay on rivers" not in text and "4" not in text


def test_docx(save):
    blocks = [*COVER, "Introduction", *prose(10), *REFERENCES]
    result = extract(save(docx_bytes(blocks), "a.docx"))
    assert result.text == "\n\n".join(prose(10))
    assert result.excluded == ["reference list"]


def test_a_sentence_about_references_is_kept(save):
    blocks = [*prose(5), "References to rivers appear in many songs.", *prose(5)]
    result = extract(save(docx_bytes(blocks), "a.docx"))
    assert "many songs" in result.text and result.excluded == []


def test_scanned_pdf_has_no_text(save):
    assert extract(save(pdf_bytes([[], []]), "a.pdf")).text == ""


def test_password_protected_pdf(save):
    locked = encrypt(pdf_bytes([BODY]), "secret", "owner")
    with pytest.raises(ExtractionError, match="password-protected"):
        extract(save(locked, "a.pdf"))


def test_pdf_with_only_editing_restrictions_is_read(save):
    restricted = encrypt(pdf_bytes([BODY]), "", "owner")
    assert "farmers" in extract(save(restricted, "a.pdf")).text


@pytest.mark.parametrize("name", ["a.pdf", "a.docx"])
def test_corrupt_files(save, name):
    with pytest.raises(ExtractionError, match="could not be read"):
        extract(save(b"%PDF-1.7 broken PK", name))


def test_control_characters_are_removed(save):
    path = save(pdf_bytes([["This has a \x00\x07 hidden character inside it."]]), "a.pdf")
    assert not any(ord(c) < 32 and c != "\n" for c in extract(path).text)


def test_what_counts_as_prose():
    assert is_prose("A short sentence.") and is_prose("He said “yes.”")
    assert is_prose(" ".join(["word"] * 20))
    assert not is_prose("Chapter Two") and not is_prose("Example Student EX/001")


def test_pdf_and_docx_of_the_same_essay_agree(save):
    paragraphs = prose(30)
    lines = [line for block in paragraphs for line in textwrap.wrap(block, 90)]
    from_pdf = extract(save(pdf_bytes([lines[:15], lines[15:]]), "a.pdf")).text
    from_docx = extract(save(docx_bytes(paragraphs), "a.docx")).text
    assert extract_features(Analysis(from_pdf)) == pytest.approx(
        extract_features(Analysis(from_docx))
    )
