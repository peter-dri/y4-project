import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import CommandError
from django.utils import timezone

SPLIT = "split.json"


def folder():
    path = Path(settings.RESEARCH_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_split():
    path = folder() / SPLIT
    if not path.is_file():
        raise CommandError("There is no saved split. Run split_dataset first.")
    return json.loads(path.read_text("utf-8"))


def write_report(name, data, text):
    """Save JSON and Markdown under a new name each time, so earlier results are kept."""
    base = folder() / f"{name}-{timezone.now():%Y%m%d-%H%M%S-%f}"
    base.with_suffix(".json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    base.with_suffix(".md").write_text(text, encoding="utf-8")
    return base
