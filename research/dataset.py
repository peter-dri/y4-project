"""Read the sample manifest and split it without leaking authors, sources or duplicates."""

import csv
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from screening.extraction import ExtractionError, extract
from screening.text import analyse

COLUMNS = (
    *("sample_id", "file", "set", "dataset", "licence", "label", "edited", "topic"),
    *("author_id", "source_sample_id", "tool", "prompt", "generated_date"),
)
ALLOWED = {"set": {"public", "local", "extra"}, "label": {"human", "ai"}, "edited": {"yes", "no"}}
FILE_TYPES = {".txt", ".pdf", ".docx"}


class DatasetError(Exception):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else problems
        shown = "\n".join(self.problems[:30])
        more = len(self.problems) - 30
        super().__init__(f"{shown}\n...and {more} more" if more > 0 else shown)


@dataclass
class Sample:
    """One manifest row. A blank author means the author is unknown."""

    sample_id: str
    path: Path
    sha256: str
    set: str
    dataset: str
    licence: str
    label: str
    edited: bool
    topic: str
    author_id: str
    source_sample_id: str
    prompt: str

    @property
    def is_ai(self):
        return self.label == "ai"


def read_manifest(path):
    path = Path(path)
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file, strict=True)
            missing = set(COLUMNS) - set(reader.fieldnames or [])
            if missing:
                raise DatasetError(f"The manifest has no column: {', '.join(sorted(missing))}")
            rows = [(reader.line_num, row) for row in reader]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise DatasetError(f"The manifest cannot be read: {exc}") from exc

    samples, problems, seen, hashes = [], [], set(), {}
    for line, row in rows:
        if None in row or None in row.values():
            problems.append(f"Line {line}: wrong number of columns")
            continue
        row = {key: value.strip() for key, value in row.items()}
        file = path.parent / row["file"]
        found = [
            f"{column} must be one of: {', '.join(sorted(allowed))}"
            for column, allowed in ALLOWED.items()
            if row[column] not in allowed
        ]
        found += [f"{name} is blank" for name in ("sample_id", "dataset", "topic") if not row[name]]
        if row["set"] != "local" and not row["licence"]:
            found.append("licence is blank")
        if row["label"] == "human" and row["set"] == "local" and not row["author_id"]:
            found.append("local human samples need an anonymous author_id")
        if row["sample_id"] in seen:
            found.append("sample_id is used twice")
        if file.suffix.lower() not in FILE_TYPES or not file.is_file():
            found.append("file is missing or is not TXT, PDF or DOCX")
        seen.add(row["sample_id"])
        if found:
            problems += [f"Line {line}: {problem}" for problem in found]
            continue
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        first = hashes.setdefault(digest, row)
        if first["label"] != row["label"]:
            problems.append(f"Line {line}: same file as {first['sample_id']}, different label")
        if first["set"] != row["set"]:
            problems.append(f"Line {line}: same file as {first['sample_id']}, in another set")
        fields = ("sample_id", "set", "dataset", "licence", "label", "topic", "author_id")
        samples.append(
            Sample(
                path=file,
                sha256=digest,
                edited=row["edited"] == "yes",
                source_sample_id=row["source_sample_id"],
                prompt=row["prompt"],
                **{name: row[name] for name in fields},
            )
        )
    sets = {sample.sample_id: sample.set for sample in samples}
    for sample in samples:
        source = sample.source_sample_id
        if source and source not in seen:
            problems.append(f"{sample.sample_id}: source_sample_id {source} is not in the manifest")
        elif source and sets.get(source, sample.set) != sample.set:
            problems.append(f"{sample.sample_id}: its source sample is in another set")
    if problems:
        raise DatasetError(problems)
    if not samples:
        raise DatasetError("The manifest has no samples")
    return samples


def group_samples(samples):
    """Number the groups of samples that must stay together."""
    parent = {}

    def find(key):
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for sample in samples:
        own = ("sample", sample.sample_id)
        keys = [("content", sample.sha256)]
        if sample.author_id:
            keys.append(("author", sample.dataset, sample.author_id))
        if sample.source_sample_id:
            keys.append(("sample", sample.source_sample_id))
        elif sample.is_ai and sample.prompt and not sample.author_id:
            keys.append(("prompt", " ".join(sample.prompt.lower().split())))
        for key in keys:
            parent[find(key)] = find(own)
    numbers = {}
    return [
        numbers.setdefault(find(("sample", sample.sample_id)), len(numbers)) for sample in samples
    ]


def split_public(samples, seed):
    """Two-thirds development and one-third held-out, balanced by label as far as groups allow."""
    from sklearn.model_selection import StratifiedGroupKFold

    public = [sample for sample in samples if sample.set == "public"]
    labels = [sample.is_ai for sample in public]
    groups = group_samples(public)
    for label, name in ((False, "human"), (True, "AI")):
        count = len({g for g, is_ai in zip(groups, labels, strict=True) if is_ai is label})
        if count < 3:
            raise DatasetError(f"Splitting needs at least 3 separate groups of {name} samples")
    folds = StratifiedGroupKFold(n_splits=3, shuffle=True, random_state=seed)
    _, held_out = next(folds.split(public, labels, groups))
    held_out = set(held_out)
    sides = {
        sample.sample_id: {
            "side": "held_out" if index in held_out else "development",
            "sha256": sample.sha256,
        }
        for index, sample in enumerate(public)
    }
    counts = Counter((sides[s.sample_id]["side"], s.label) for s in public)
    return {
        "seed": seed,
        "groups": len(set(groups)),
        "counts": {
            side: {label: counts[side, label] for label in ("human", "ai")}
            for side in ("development", "held_out")
        },
        "samples": sides,
    }


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def take_side(samples, split, side):
    """The public samples on one side. Refuses if the data changed after it was split."""
    public = [sample for sample in samples if sample.set == "public"]
    saved = split["samples"]
    if {s.sample_id: s.sha256 for s in public} != {k: v["sha256"] for k, v in saved.items()}:
        raise DatasetError("The public samples have changed since the split was saved")
    sides = [saved[s.sample_id]["side"] for s in public]
    placed = {}
    for group, where in zip(group_samples(public), sides, strict=True):
        if placed.setdefault(group, where) != where:
            raise DatasetError("An author or source sample is on both sides. Split the data again")
    return [sample for sample, where in zip(public, sides, strict=True) if where == side]


def measure(samples):
    """Features for each usable sample, and the reason for every sample left out."""
    usable, left_out = [], []
    for sample in samples:
        try:
            result = analyse(extract(sample.path).text)
        except ExtractionError as error:
            left_out.append((sample, str(error)))
            continue
        if result["warnings"]:
            left_out.append((sample, ", ".join(result["warnings"])))
        elif None in result["features"].values():
            left_out.append((sample, "a feature could not be calculated"))
        else:
            usable.append((sample, result["features"], result["word_count"]))
    return usable, left_out
