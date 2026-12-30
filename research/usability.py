"""SUS scores, TAM averages and Cronbach's alpha from a questionnaire CSV."""

import csv
import re
from pathlib import Path
from statistics import fmean, stdev, variance

SUS = [f"sus_{number}" for number in range(1, 11)]
TAM_COLUMN = re.compile(r"(pu|peou|att|bi)_\d+")
TAM_NAMES = {
    "pu": "Perceived usefulness",
    "peou": "Perceived ease of use",
    "att": "Attitude",
    "bi": "Behavioural intention",
}


class UsabilityError(Exception):
    pass


def sus_items(answers):
    """Each item on a 0-4 scale where higher is always better."""
    return [
        answer - 1 if number % 2 else 5 - answer for number, answer in enumerate(answers, start=1)
    ]


def cronbach_alpha(rows):
    """rows: one list of item scores per person. None when it cannot be calculated."""
    if len(rows) < 2 or len(rows[0]) < 2:
        return None
    total = variance([sum(row) for row in rows])
    if total == 0:
        return None
    items = len(rows[0])
    return (
        items / (items - 1) * (1 - sum(variance(item) for item in zip(*rows, strict=True)) / total)
    )


def read_answers(path, tam_max):
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file, strict=True)
            header = reader.fieldnames or []
            rows = [(reader.line_num, row) for row in reader]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise UsabilityError(f"The file cannot be read: {exc}") from exc
    missing = [name for name in SUS if name not in header]
    if missing:
        raise UsabilityError(f"Missing columns: {', '.join(missing)}")
    if not rows:
        raise UsabilityError("The file has no answers")
    limits = {name: 5 for name in SUS} | {n: tam_max for n in header if TAM_COLUMN.fullmatch(n)}
    people, problems = [], []
    for line, row in rows:
        person = {}
        for name, highest in limits.items():
            value = (row[name] or "").strip()
            if not value.isdecimal() or not 1 <= int(value) <= highest:
                problems.append(f"Line {line}: {name} must be a whole number from 1 to {highest}")
            else:
                person[name] = int(value)
        people.append(person)
    if problems:
        raise UsabilityError("\n".join(problems[:30]))
    return people


def analyse_usability(path, tam_max=5):
    people = read_answers(path, tam_max)
    items = [sus_items([person[name] for name in SUS]) for person in people]
    scores = [sum(row) * 2.5 for row in items]
    result = {
        "participants": len(people),
        "sus": {
            "mean": fmean(scores),
            "standard_deviation": stdev(scores) if len(scores) > 1 else None,
            "lowest": min(scores),
            "highest": max(scores),
            "cronbach_alpha": cronbach_alpha(items),
        },
        "tam_scale": f"1 to {tam_max}",
        "tam": {},
    }
    for prefix, name in TAM_NAMES.items():
        columns = [column for column in people[0] if column.startswith(f"{prefix}_")]
        if columns:
            rows = [[person[column] for column in columns] for person in people]
            means = [fmean(row) for row in rows]
            result["tam"][name] = {
                "items": len(columns),
                "mean": fmean(means),
                "standard_deviation": stdev(means) if len(means) > 1 else None,
                "cronbach_alpha": cronbach_alpha(rows),
            }
    return result


def usability_markdown(result):
    def number(value):
        return "not defined" if value is None else f"{value:.2f}"

    sus = result["sus"]
    lines = [
        "# Usability results",
        "",
        f"Participants: {result['participants']}",
        "",
        "| Scale | Mean | Standard deviation | Cronbach's alpha |",
        "|---|---|---|---|",
        f"| SUS (0 to 100) | {number(sus['mean'])} | {number(sus['standard_deviation'])} "
        f"| {number(sus['cronbach_alpha'])} |",
    ]
    for name, row in result["tam"].items():
        lines.append(
            f"| {name} ({result['tam_scale']}, {row['items']} items) | {number(row['mean'])} "
            f"| {number(row['standard_deviation'])} | {number(row['cronbach_alpha'])} |"
        )
    return "\n".join([*lines, "", f"SUS scores ran from {sus['lowest']} to {sus['highest']}.", ""])
