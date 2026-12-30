"""Turn a PDF or DOCX into the prose to analyse. No Django dependency.

The worker runs this file as a separate process, so a hostile or broken document
can be stopped after a time limit and never sees the platform's secrets.
"""

import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_CHARACTERS = 2_000_000
MAX_PAGES = 1000
MEMORY_LIMIT = 1024**3

REFERENCES = re.compile(
    r"[\divx.]*\s*"
    r"(?:references?|reference list|list of references|bibliography|works cited)\s*:?",
    re.IGNORECASE,
)
PAGE_NUMBER = re.compile(r"(?:page\s*)?[\divxlc]+(?:\s*(?:of|/)\s*\d+)?", re.IGNORECASE)
CONTENTS_LINE = re.compile(r".*(?:\.\s?){4,}\s*[\divxlc]+", re.IGNORECASE)
ENDS_SENTENCE = re.compile(r"[.!?…:;][\"”’)\]]*$")


class ExtractionError(Exception):
    """A problem with the file. The message is shown to students and lecturers."""


@dataclass
class Extracted:
    text: str = ""
    excluded: list = field(default_factory=list)


def clean(text):
    text = unicodedata.normalize("NFKC", text).encode("utf-8", "ignore").decode("utf-8")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "")
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc")


def is_prose(block):
    """Headings, name lines and short list items are layout, not sentences."""
    return bool(ENDS_SENTENCE.search(block)) or len(block.split()) >= 20


def finish(blocks, excluded, prose_only):
    """Drop everything from the reference list on. For student work, keep only the prose."""
    for index in range(len(blocks) - 1, 0, -1):
        # A heading this early is more likely a contents entry than the real list.
        if REFERENCES.fullmatch(blocks[index].strip()) and index >= len(blocks) * 0.3:
            blocks, excluded = blocks[:index], [*excluded, "reference list"]
            break
    if prose_only:
        blocks = [block for block in blocks if is_prose(block)]
    return Extracted("\n\n".join(blocks), excluded)


def remove_running_lines(pages):
    """Remove page numbers, contents entries and headers or footers repeated on many pages."""

    def shape(line):
        return re.sub(r"\d+", "#", line)

    edges = Counter()
    for page in pages:
        edges.update({shape(line) for line in [*page[:2], *page[-2:]]})
    needed = max(3, len(pages) // 2)
    repeated = {line for line, count in edges.items() if count >= needed}
    return [
        [
            line
            for number, line in enumerate(page)
            if not PAGE_NUMBER.fullmatch(line)
            and not CONTENTS_LINE.fullmatch(line)
            and not (shape(line) in repeated and (number < 2 or number >= len(page) - 2))
        ]
        for page in pages
    ]


def looks_like_cover(lines):
    words = sum(len(line.split()) for line in lines)
    return words < 150 and sum(line.endswith(".") for line in lines) <= 1


def join_lines(lines):
    """Rebuild paragraphs. A PDF stores lines, not paragraphs, so this is an estimate."""
    blocks, current = [], ""
    longest = max((len(line) for line in lines), default=0)
    for index, line in enumerate(lines):
        if current.endswith("-") and line[:1].islower() and current[-2:-1].isalpha():
            current = current[:-1] + line
        else:
            current = f"{current} {line}".strip()
        following = lines[index + 1] if index + 1 < len(lines) else ""
        short = len(line) < longest * 0.75
        starts_new = not following[:1].islower()
        if REFERENCES.fullmatch(following) or REFERENCES.fullmatch(line) or (short and starts_new):
            blocks.append(current)
            current = ""
    return [*blocks, current] if current else blocks


def read_pdf(path, prose_only):
    from pypdf import PasswordType, PdfReader

    try:
        reader = PdfReader(path)
        if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
            raise ExtractionError(
                "This PDF is password-protected. Remove the password and submit it again."
            )
        if len(reader.pages) > MAX_PAGES:
            raise ExtractionError(f"This PDF has more than {MAX_PAGES} pages.")
        pages, size = [], 0
        for page in reader.pages:
            text = clean(page.extract_text() or "")
            size += len(text)
            if size > MAX_CHARACTERS:
                raise ExtractionError("This document contains too much text to screen.")
            pages.append([" ".join(line.split()) for line in text.split("\n") if line.strip()])
    except ExtractionError:
        raise
    except MemoryError:
        raise ExtractionError("This document is too complex to read.") from None
    except Exception as exc:  # Broken PDFs raise many different errors.
        print(f"pdf: {type(exc).__name__}", file=sys.stderr)
        raise ExtractionError(
            "This PDF could not be read. It may be damaged. Export it again and resubmit."
        ) from None

    excluded = []
    pages = remove_running_lines(pages)
    if len(pages) > 1 and any(pages[1:]) and pages[0] and looks_like_cover(pages[0]):
        pages, excluded = pages[1:], ["cover page"]
    return finish(join_lines([line for page in pages for line in page]), excluded, prose_only)


def read_docx(path, prose_only):
    from docx import Document

    try:
        blocks = [" ".join(clean(p.text).split()) for p in Document(path).paragraphs]
    except MemoryError:
        raise ExtractionError("This document is too complex to read.") from None
    except Exception as exc:
        print(f"docx: {type(exc).__name__}", file=sys.stderr)
        raise ExtractionError(
            "This Word document could not be read. It may be damaged. Save it again and resubmit."
        ) from None
    if sum(map(len, blocks)) > MAX_CHARACTERS:
        raise ExtractionError("This document contains too much text to screen.")
    return finish([block for block in blocks if block], [], prose_only)


def read_txt(path, prose_only):
    """Only for dataset samples: students cannot upload plain text files."""
    text = clean(Path(path).read_bytes().decode("utf-8-sig", "replace"))
    separator = r"\n\s*\n" if re.search(r"\n\s*\n", text.strip()) else r"\n"
    blocks = [" ".join(block.split()) for block in re.split(separator, text)]
    return finish([block for block in blocks if block], [], prose_only)


def extract(path, prose_only=True):
    """Course material keeps its short lines, because slides consist mostly of them."""
    readers = {".pdf": read_pdf, ".docx": read_docx, ".txt": read_txt}
    return readers[Path(path).suffix.lower()](str(path), prose_only)


def limit_memory():
    try:
        import resource
    except ImportError:  # Windows has no equivalent; the time limit still applies.
        return
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))


if __name__ == "__main__":
    limit_memory()
    try:
        output = asdict(extract(sys.argv[1], prose_only=sys.argv[2] != "all"))
    except ExtractionError as error:
        output = {"error": str(error)}
    print(json.dumps(output))  # ASCII only, so the console encoding does not matter.
