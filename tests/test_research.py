"""All samples here are synthetic. Their results say nothing about real writing."""

import csv
import json
import random
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from research.dataset import (
    COLUMNS,
    DatasetError,
    group_samples,
    read_manifest,
    split_public,
    take_side,
)
from research.training import train
from reviews.models import Review
from screening import activation, features
from screening.features import ENGLISH_WORDS
from screening.models import ModelVersion, TestSetUse
from submissions.models import Submission

from .documents import docx_bytes, prose
from .test_reviews import open_and_decide, text_of, url
from .test_worker import screen

WORDS = sorted(ENGLISH_WORDS) + [f"{a}{b}ing" for a in "bdfglmprst" for b in ("all", "end", "old")]


def essay(rng, ai):
    """Two made-up styles: one has even sentences and more commas."""
    sentences = []
    for _ in range(24):
        length = rng.randint(11, 15) if ai else rng.randint(4, 24)
        words = [rng.choice(WORDS) for _ in range(length)]
        if rng.random() < (0.7 if ai else 0.3):
            words[2] += ","
        sentences.append(" ".join(words).capitalize() + rng.choice([".", ".", ".", "?"]))
    return "\n\n".join(" ".join(sentences[i : i + 6]) for i in range(0, 24, 6))


class Manifest:
    def __init__(self, folder):
        self.folder, self.rows, self.rng = folder, [], random.Random(1)
        folder.mkdir()

    def add(self, sample_id, label, text=None, /, **fields):
        (self.folder / f"{sample_id}.txt").write_text(
            text or essay(self.rng, label == "ai"), encoding="utf-8"
        )
        row = dict.fromkeys(COLUMNS, "") | {
            "sample_id": sample_id,
            "file": f"{sample_id}.txt",
            "set": "public",
            "dataset": "synthetic-test",
            "licence": "none needed",
            "label": label,
            "edited": "no",
            "topic": "rivers",
        }
        self.rows.append(row | fields)

    def save(self):
        path = self.folder / "manifest.csv"
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, COLUMNS)
            writer.writeheader()
            writer.writerows(self.rows)
        return str(path)


@pytest.fixture
def manifest(tmp_path, settings):
    settings.RESEARCH_DIR = str(tmp_path / "research")
    data = Manifest(tmp_path / "data")
    for n in range(45):  # Two essays by each human author.
        data.add(f"h{n}", "human", author_id=f"author-{n // 2}")
    for n in range(30):
        data.add(f"a{n}", "ai", prompt=f"prompt {n}")
    for n in range(15):  # Edited copies of earlier AI samples.
        data.add(f"e{n}", "ai", edited="yes", source_sample_id=f"a{n}")
    return data


@pytest.fixture
def trained(db, manifest):
    path = manifest.save()
    call_command("split_dataset", path)
    call_command("train_text_model", path, "--max-fpr", "0.1")
    return ModelVersion.objects.get()


def test_no_author_source_or_duplicate_is_on_both_sides(manifest):
    manifest.add("copy", "human", (manifest.folder / "h0.txt").read_text(), author_id="someone")
    samples = read_manifest(manifest.save())
    split = split_public(samples, seed=3)
    sides = {name: item["side"] for name, item in split["samples"].items()}
    for n in range(44):
        assert sides[f"h{n}"] == sides[f"h{n - n % 2}"]
    for n in range(15):
        assert sides[f"e{n}"] == sides[f"a{n}"]
    assert sides["copy"] == sides["h0"]
    held_out = split["counts"]["held_out"]
    assert 0.25 < sum(held_out.values()) / len(samples) < 0.42
    assert held_out["human"] > 8 and held_out["ai"] > 8
    assert split == split_public(samples, seed=3)  # The same seed gives the same split.


def test_ai_samples_from_one_prompt_stay_together(manifest):
    manifest.rows.clear()
    for n, prompt in enumerate(["Write about rivers", "write  about RIVERS", "Another"]):
        manifest.add(f"p{n}", "ai", prompt=prompt)
    groups = group_samples(read_manifest(manifest.save()))
    assert groups[0] == groups[1] != groups[2]


def test_split_with_a_leak_is_refused(manifest):
    samples = read_manifest(manifest.save())
    split = split_public(samples, seed=3)
    side = split["samples"]["h0"]["side"]
    split["samples"]["h0"]["side"] = "held_out" if side == "development" else "development"
    with pytest.raises(DatasetError, match="both sides"):
        take_side(samples, split, "development")


def test_training_rejects_local_samples(manifest):
    manifest.add("mine", "human", set="local", author_id="T1")
    samples = read_manifest(manifest.save())
    with pytest.raises(DatasetError, match="public samples only"):
        train(samples, seed=1, max_false_positive_rate=0.05)
    assert "mine" not in split_public(samples, seed=1)["samples"]


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"label": "robot"}, "label must be one of"),
        ({"licence": ""}, "licence is blank"),
        ({"file": "missing.txt"}, "file is missing"),
        ({"set": "local"}, "need an anonymous author_id"),
        ({"source_sample_id": "nobody"}, "not in the manifest"),
        ({"source_sample_id": "h0", "set": "extra"}, "in another set"),
        ({"file": "a0.txt"}, "different label"),
    ],
)
def test_manifest_problems_are_reported(manifest, fields, message):
    manifest.add("bad", "human", **fields)
    with pytest.raises(DatasetError, match=message):
        read_manifest(manifest.save())


def test_split_is_not_replaced_by_accident(manifest):
    path = manifest.save()
    call_command("split_dataset", path)
    with pytest.raises(CommandError, match="already saved"):
        call_command("split_dataset", path)


def test_training_saves_an_explained_inactive_model(trained):
    artifact = trained.load()
    keys = {feature.key for feature in features.FEATURES}
    assert set(artifact["model"]["weights"]) == set(artifact["ranges"]) == keys
    assert len(artifact["baseline"]["weights"]) == 1
    assert 0 < artifact["model"]["threshold"] <= 100.0001
    assert not trained.active and trained.is_synthetic and trained.metrics == {}
    config = trained.configuration
    split = json.loads((Path(trained_dir()) / "split.json").read_text())
    counts = split["counts"]["development"]
    assert config["development_human"] == counts["human"]
    assert config["development_ai"] == counts["ai"]
    assert any("Only" in warning for warning in config["warnings"])


def trained_dir():
    from django.conf import settings

    return settings.RESEARCH_DIR


def test_evaluation_keeps_sets_apart_and_reports_reuse(trained, manifest, capsys):
    for n in range(6):
        manifest.add(f"l{n}", "human", set="local", author_id=f"T{n}")
        manifest.add(f"x{n}", "human", set="extra")
    path = manifest.save()
    call_command("evaluate_text_model", trained.version, path)
    trained.refresh_from_db()
    assert set(trained.metrics) == {"public", "local", "extra"}
    held_out = json.loads((Path(trained_dir()) / "split.json").read_text())["counts"]["held_out"]
    result = trained.metrics["public"]["model"]
    assert result["tp"] + result["fn"] == held_out["ai"]
    assert result["fp"] + result["tn"] == held_out["human"]
    assert result["roc_auc"] > 0.8  # The made-up styles are easy to tell apart.
    local = trained.metrics["local"]["model"]
    assert local["false_positive_rate"]["total"] == 6 and local["false_negative_rate"] is None
    text = capsys.readouterr().out
    assert "SYNTHETIC TEST DATA" in text and "preliminary" in text and "already" not in text

    call_command("evaluate_text_model", trained.version, path)
    assert "had already been used 1 time(s)" in capsys.readouterr().out
    assert TestSetUse.objects.count() == 6
    assert len(list(Path(trained_dir()).glob("evaluation-*.json"))) == 2


def test_changed_data_is_refused(trained, manifest):
    (manifest.folder / "h0.txt").write_text(essay(random.Random(9), False))
    with pytest.raises(CommandError, match="changed since the split"):
        call_command("evaluate_text_model", trained.version, manifest.save())


def test_synthetic_models_cannot_be_activated(trained):
    with pytest.raises(CommandError, match="synthetic"):
        call_command("activate_text_model", trained.version)
    assert activation.active_model() is None


def test_report_explains_the_score(client, world, assignment, trained, manifest):
    call_command("evaluate_text_model", trained.version, manifest.save())
    trained.refresh_from_db()
    activation.activate(trained)
    work = screen(assignment, world.student_a, docx_bytes(prose(30)))
    result = work.text_result
    assert result.model_version == trained and 0 <= result.risk_score <= 100
    assert set(result.contributions) == set(result.features)

    client.force_login(world.student_a)
    receipt = text_of(client.get(f"/submissions/{work.pk}/"))
    assert "Risk score" not in receipt and "out of 100" not in receipt
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(work)))
    for part in (
        f"{result.risk_score:.1f} out of 100",
        "This is not the probability that the student used AI.",
        trained.version,
        "about 10% of the human development samples",
        "may not reflect Tharaka students",
        "Public held-out samples",
        "False-positive rate:",
        "95% CI",
        "trained on synthetic test data",
    ):
        assert part in page
    assert page.count("s score (") + page.count("no effect (0.00)") == len(features.FEATURES)
    assert "score (0.00)" not in page and "score (+0.00)" not in page
    assert "Not yet evaluated" not in page


def test_short_text_gets_no_score_even_with_a_model(world, assignment, trained):
    activation.activate(trained)
    work = screen(assignment, world.student_a, docx_bytes(prose(5)))
    assert work.text_result.risk_score is None and work.text_result.model_version is None


def test_changed_or_outdated_models_are_not_used(world, assignment, trained, monkeypatch):
    activation.activate(trained)
    monkeypatch.setattr(features, "VERSION", 99)
    assert activation.score_fields({}, True)["risk_score"] is None
    with pytest.raises(ValueError, match="older version"):
        activation.activate(trained)
    monkeypatch.undo()
    ModelVersion.objects.update(artifact=trained.artifact.replace("1", "2", 1))
    work = screen(assignment, world.student_a, docx_bytes(prose(30)))
    assert work.status == "complete" and work.text_result.risk_score is None


def test_rescoring_leaves_decided_work_alone(client, world, assignment, trained):
    world.unit_a.students.add(world.student_b)
    decided = screen(assignment, world.student_a, docx_bytes(prose(30)))
    open_and_decide(client, world.lecturer_a, decided)
    waiting = screen(assignment, world.student_b, docx_bytes(prose(30)))
    client.get(url(waiting))
    activation.activate(trained)
    assert activation.rescore_undecided() == 1
    decided.text_result.refresh_from_db()
    waiting = Submission.objects.get(pk=waiting.pk)
    assert decided.text_result.risk_score is None
    assert waiting.text_result.risk_score is not None
    # The evidence changed, so it must be opened again before deciding.
    client.post(url(waiting, "decision"), {"decision": "no_action"})
    assert not Review.objects.filter(submission=waiting).exists()


def test_only_one_model_is_active(trained):
    other = ModelVersion.objects.create(
        type="text",
        version="other",
        trained_at=trained.trained_at,
        configuration=trained.configuration,
        artifact=trained.artifact,
        artifact_sha256=trained.artifact_sha256,
    )
    activation.activate(trained)
    activation.activate(other)
    assert list(ModelVersion.objects.filter(active=True)) == [other]
