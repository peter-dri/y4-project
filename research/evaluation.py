"""Measure a trained model on samples it has never seen."""

from collections import Counter
from math import sqrt

from sklearn.metrics import roc_auc_score

from screening.scoring import TITLES, is_flagged, score, show_rate

from .dataset import measure

Z = 1.959963984540054  # 95% confidence.


def wilson(count, total):
    """A rate with its 95% Wilson confidence interval, or None when there are no samples."""
    if total == 0:
        return None
    rate = count / total
    spread = Z * sqrt(rate * (1 - rate) / total + Z**2 / (4 * total**2))
    centre, scale = rate + Z**2 / (2 * total), 1 + Z**2 / total
    return {
        "count": count,
        "total": total,
        "rate": rate,
        "low": max(0.0, (centre - spread) / scale),
        "high": min(1.0, (centre + spread) / scale),
    }


def summarise(part, rows):
    """rows: (is AI, was edited, features)"""
    scored = [(is_ai, edited, score(part, values)[0]) for is_ai, edited, values in rows]
    flagged = [(is_ai, edited, is_flagged(part, value)) for is_ai, edited, value in scored]

    def count(is_ai, flag, edited=(True, False)):
        return sum(a == is_ai and f == flag and e in edited for a, e, f in flagged)

    tp, fn = count(True, True), count(True, False)
    fp, tn = count(False, True), count(False, False)
    both = tp + fn and fp + tn
    return {
        **{"tp": tp, "tn": tn, "fp": fp, "fn": fn},
        "accuracy": wilson(tp + tn, len(rows)),
        "false_positive_rate": wilson(fp, fp + tn),
        "false_negative_rate": wilson(fn, fn + tp),
        "roc_auc": float(roc_auc_score([a for a, _, _ in scored], [v for _, _, v in scored]))
        if both
        else None,
        "false_negative_rate_unedited_ai": wilson(
            count(True, False, (False,)), sum(a and not e for a, e, _ in flagged)
        ),
        "false_negative_rate_edited_ai": wilson(
            count(True, False, (True,)), sum(a and e for a, e, _ in flagged)
        ),
    }


def evaluate(artifact, samples):
    usable, left_out = measure(samples)
    rows = [(sample.is_ai, sample.edited, values) for sample, values, _ in usable]
    not_scored = Counter(sample.label for sample, _ in left_out)
    return {
        "model": summarise(artifact["model"], rows),
        "baseline": summarise(artifact["baseline"], rows),
        "not_scored": {label: not_scored[label] for label in ("human", "ai")},
    }


NAMES = {
    "accuracy": "Accuracy",
    "false_positive_rate": "False-positive rate",
    "false_negative_rate": "False-negative rate",
    "false_negative_rate_unedited_ai": "False-negative rate, unedited AI",
    "false_negative_rate_edited_ai": "False-negative rate, edited AI",
}


def markdown(model_version, results, notes):
    lines = [f"# Evaluation of {model_version.version}", ""]
    if model_version.is_synthetic:
        lines += ["**SYNTHETIC TEST DATA. These are not research results.**", ""]
    lines += [f"- {note}" for note in notes] + ([""] if notes else [])
    for name, result in results.items():
        model, baseline = result["model"], result["baseline"]
        lines += [f"## {TITLES[name]}", ""]
        if name == "local":
            lines += [
                "Local results are preliminary. Read each rate with its sample count and interval.",
                "",
            ]
        lines += ["| Measure | Model | Single-feature baseline |", "|---|---|---|"]
        for key, label in (("tp", "TP"), ("tn", "TN"), ("fp", "FP"), ("fn", "FN")):
            lines.append(f"| {label} | {model[key]} | {baseline[key]} |")
        for key, label in NAMES.items():
            lines.append(f"| {label} | {show_rate(model[key])} | {show_rate(baseline[key])} |")
        aucs = [
            "not defined" if part["roc_auc"] is None else f"{part['roc_auc']:.3f}"
            for part in (model, baseline)
        ]
        lines += [f"| ROC AUC | {aucs[0]} | {aucs[1]} |", ""]
        left_out = result["not_scored"]
        lines += [f"Not scored: {left_out['human']} human, {left_out['ai']} AI.", ""]
    return "\n".join(lines)
