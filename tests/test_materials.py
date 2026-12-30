import re

import numpy as np
import pytest
from django.core.files.storage import default_storage
from django.core.management import call_command

from audit.models import AuditEvent
from materials import embedding, processing
from materials.models import CourseChunk, CourseMatch, CourseMaterial
from materials.passages import closest, split_passages
from materials.processing import compare_next_result, prepare_next_material
from screening.extraction import extract
from screening.models import TextResult
from screening.worker import run_one
from submissions.models import Assignment

from .conftest import pdf
from .documents import as_upload, docx_bytes, pdf_bytes, prose
from .test_reviews import decide, open_and_decide, text_of, url
from .test_worker import screen, send

NOTES = [
    "Soil erosion happens when wind or water carries away the fertile top layer of a field.",
    "A database transaction groups several changes so that all of them happen or none of them do.",
]


def count_words(text):
    return len(text.split())


class FakeEmbedder:
    """Synthetic stand-in: passages that share words are similar."""

    name = "fake"
    count_tokens = staticmethod(count_words)

    def embed(self, passages):
        vectors = np.zeros((len(passages), 4096), dtype="<f4")
        for row, passage in zip(vectors, passages, strict=True):
            for word in re.findall(r"\w+", passage.lower()):
                row[int.from_bytes(word.encode()[-6:], "big") % 4093] += 1
            row /= np.linalg.norm(row)
        return vectors


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(embedding, "available", lambda: True)
    monkeypatch.setattr(embedding, "get_embedder", FakeEmbedder)


@pytest.fixture
def no_model(monkeypatch):
    monkeypatch.setattr(embedding, "available", lambda: False)


def materials_page(unit):
    return f"/units/{unit.pk}/materials/"


def add(client, world, blocks=NOTES, name="notes.docx", assignment=""):
    client.force_login(world.lecturer_a)
    data = {"file": as_upload(docx_bytes(blocks), name), "assignment": assignment}
    response = client.post(materials_page(world.unit_a), data)
    assert response.status_code == 302
    return CourseMaterial.objects.latest("pk")


def run_all():
    call_command("run_worker", "--once")


# Passages


def test_passages_stay_within_the_limit_and_lose_nothing():
    text = "\n\n".join(prose(30))
    passages = split_passages(text, count_words, limit=40)
    assert all(8 <= count_words(p) <= 40 for p in passages)
    assert " ".join(passages).split() == text.split()


def test_bullet_points_share_a_passage_on_separate_lines():
    slide = "Causes of soil erosion\n\nHeavy rain\n\nSteep slopes without any plant cover"
    assert split_passages(slide, count_words) == [slide.replace("\n\n", "\n")]


def test_long_sentences_and_unreadable_words_are_handled():
    long = " ".join(["word"] * 95)
    passages = split_passages(long, count_words, limit=40)
    assert [count_words(p) for p in passages] == [40, 40, 15]
    by_letters = split_passages("x" * 500 + " " + "some plain words here " * 3, len, limit=126)
    assert by_letters and all("xx" not in p for p in by_letters)


@pytest.mark.parametrize("text", ["", "   \n\n ", "Introduction", "1.2.3 ..."])
def test_fragments_give_no_passages(text):
    assert split_passages(text, count_words) == []


def test_closest_picks_the_best_partner_for_each_passage():
    own = np.array([[1, 0], [0, 1], [0.6, 0.8]], dtype="<f4")
    others = np.array([[0, 1], [0.8, 0.6]], dtype="<f4")
    found = closest(own, others, shown=2)
    assert [(i, j) for i, j, _ in found] == [(1, 0), (2, 1)]
    assert found[0][2] == pytest.approx(1) and found[1][2] == pytest.approx(0.96)
    assert closest(own, others[:0]) == [] == closest(own[:0], others)


def test_material_keeps_short_lines_but_student_work_does_not(tmp_path):
    path = tmp_path / "slides.docx"
    path.write_bytes(docx_bytes(["Causes of soil erosion", *NOTES]))
    assert "Causes of soil erosion" in extract(path, prose_only=False).text
    assert "Causes of soil erosion" not in extract(path).text


# Adding and removing files


def test_material_is_read_and_matched_end_to_end(client, world, assignment, model):
    material = add(client, world)
    assert material.status == "waiting" and "Waiting to be read" in text_of(
        client.get(materials_page(world.unit_a))
    )
    work = send(assignment, world.student_a, docx_bytes([*prose(5), NOTES[0]]))
    run_all()
    material.refresh_from_db()
    assert material.status == "ready" and material.chunks.count() >= 1
    chunk = material.chunks.first()
    assert chunk.position == 1 and chunk.embedding_model == "fake"
    assert np.linalg.norm(np.frombuffer(chunk.embedding, "<f4")) == pytest.approx(1)

    page = text_of(client.get(url(work)))
    assert "notes.docx, passage 1" in page and "Similarity" in page
    assert "A low match does not indicate misuse." in page
    assert "separate from the risk score" in page and "Compared with 1 course file." in page
    best = work.text_result.matches.first()
    assert "Soil erosion" in best.submission_passage and "Soil erosion" in best.chunk.text
    assert work.text_result.risk_score is None  # Matching never creates a score.
    assert decide(client, work).status_code == 302 and work.reviews.exists()
    client.force_login(world.student_a)
    assert "notes.docx, passage 1" in text_of(client.get(url(work)))


def test_only_the_units_lecturers_manage_materials(client, world, model):
    material = add(client, world)
    page, file = materials_page(world.unit_a), f"/materials/{material.pk}/file/"
    remove = f"/materials/{material.pk}/remove/"
    response = client.get(file)
    assert response.status_code == 200
    assert response["Content-Type"] == "application/octet-stream"
    assert client.get(remove).status_code == 405
    for who, expected in (("student_a", 403), ("admin", 403), ("student_b", 404)):
        client.force_login(getattr(world, who))
        assert client.get(page).status_code == expected
        assert client.post(page, {"file": pdf()}).status_code == expected
    for who in ("student_a", "admin", "lecturer_b"):
        client.force_login(getattr(world, who))
        assert client.get(file).status_code == client.post(remove).status_code == 404
    client.force_login(world.lecturer_b)
    assert client.get(page).status_code == 404
    client.logout()
    assert client.get(page).status_code == client.get(file).status_code == 302
    material.refresh_from_db()
    assert material.removed_at is None and CourseMaterial.objects.count() == 1


def test_uploads_are_checked(client, world):
    client.force_login(world.lecturer_a)
    page = materials_page(world.unit_a)
    for bad in (as_upload(b"hello", "a.txt"), as_upload(b"hello", "a.pdf")):
        assert client.post(page, {"file": bad}).status_code == 200
    other = Assignment.objects.create(unit=world.unit_b, title="B", due_at="2027-01-01T00:00Z")
    client.post(page, {"file": pdf(), "assignment": other.pk})
    assert not CourseMaterial.objects.exists()


def test_the_same_file_is_added_once(client, world, assignment):
    data = docx_bytes(NOTES)
    client.force_login(world.lecturer_a)
    for target in ("", "", assignment.pk, assignment.pk):
        client.post(
            materials_page(world.unit_a),
            {"file": as_upload(data, "n.docx"), "assignment": target},
        )
    assert CourseMaterial.objects.count() == 2
    assert len(default_storage.listdir("materials")[1]) == 2  # No leftover copies.
    assert AuditEvent.objects.filter(action="material_add").count() == 2


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [
        (pdf().read(), "a.pdf", "could not be read"),
        (pdf_bytes([[]]), "scan.pdf", "No readable text was found"),
    ],
)
def test_unusable_files_are_explained(client, world, model, data, name, message):
    client.force_login(world.lecturer_a)
    client.post(materials_page(world.unit_a), {"file": as_upload(data, name)})
    assert prepare_next_material().status == "failed"
    assert message in text_of(client.get(materials_page(world.unit_a)))
    assert prepare_next_material() is None and not CourseChunk.objects.exists()


def test_very_long_material_is_refused(client, world, model, monkeypatch):
    monkeypatch.setattr(processing, "MAX_PASSAGES", 1)
    add(client, world, prose(100))
    assert "too long" in prepare_next_material().error


def test_technical_problems_are_tried_three_times(client, world, model, monkeypatch, caplog):
    add(client, world)
    monkeypatch.setattr(FakeEmbedder, "embed", lambda self, passages: 1 / 0)
    assert [prepare_next_material().status for _ in range(3)] == ["waiting", "waiting", "failed"]
    assert "ZeroDivisionError" in caplog.text and "erosion" not in caplog.text


def test_material_that_stops_the_worker_does_not_block_it_forever(client, world, model):
    material = add(client, world)
    CourseMaterial.objects.update(attempts=processing.MAX_ATTEMPTS)
    assert prepare_next_material() == material
    assert prepare_next_material() is None


def test_removed_while_being_read(client, world, model, monkeypatch):
    material = add(client, world)
    read = processing.read_material

    def remove_first(item):
        client.post(f"/materials/{material.pk}/remove/")
        return read(item)

    monkeypatch.setattr(processing, "read_material", remove_first)
    prepare_next_material()
    assert not CourseChunk.objects.exists() and prepare_next_material() is None


# Which material applies, and when reports change


def test_material_applies_only_where_it_should(client, world, assignment, model):
    second = Assignment.objects.create(
        unit=world.unit_a, title="Essay Two", due_at=assignment.due_at
    )
    elsewhere = Assignment.objects.create(
        unit=world.unit_b, title="Other", due_at=assignment.due_at
    )
    add(client, world, assignment=assignment.pk)
    works = [
        send(assignment, world.student_a, docx_bytes(prose(5))),
        send(second, world.student_a, docx_bytes(prose(5))),
        send(elsewhere, world.student_b, docx_bytes(prose(5))),
    ]
    run_all()
    assert [w.text_result.compared_materials for w in works] == [1, 0, 0]
    add(client, world, [NOTES[1]], "all.docx")
    run_all()
    counts = [TextResult.objects.get(submission=w).compared_materials for w in works]
    assert counts == [2, 1, 0]


def test_new_material_updates_undecided_work_only(client, world, assignment, model):
    world.unit_a.students.add(world.student_b)
    decided = send(assignment, world.student_a, docx_bytes(prose(5)))
    undecided = send(assignment, world.student_b, docx_bytes(prose(5)))
    run_all()
    open_and_decide(client, world.lecturer_a, decided)
    client.get(url(undecided))  # Opened before the new material arrived.
    add(client, world)
    run_all()
    assert not decided.text_result.matches.exists()
    assert "No course materials were available" in text_of(client.get(url(decided)))
    assert undecided.text_result.matches.exists()
    decide(client, undecided)
    assert not undecided.reviews.exists()  # The report changed, so it must be opened again.
    client.get(url(undecided))
    decide(client, undecided)
    assert undecided.reviews.exists()


def test_removing_material(client, world, assignment, model):
    world.unit_a.students.add(world.student_b)
    material = add(client, world)
    decided = send(assignment, world.student_a, docx_bytes(prose(5)))
    undecided = send(assignment, world.student_b, docx_bytes(prose(5)))
    run_all()
    open_and_decide(client, world.lecturer_a, decided)
    client.post(f"/materials/{material.pk}/remove/")
    assert "waiting to be updated" in text_of(client.get(url(undecided)))
    assert "notes.docx" not in text_of(client.get(materials_page(world.unit_a)))
    run_all()
    assert not undecided.text_result.matches.exists()
    assert "notes.docx, passage 1" in text_of(client.get(url(decided)))
    assert add(client, world).pk != material.pk  # The same file can be added again.


@pytest.mark.parametrize("event", ["decision", "new material"])
def test_changes_during_a_comparison_are_respected(
    client, world, assignment, model, monkeypatch, event
):
    add(client, world)
    prepare_next_material()
    work = screen(assignment, world.student_a, docx_bytes(prose(5)))
    find = processing.find_matches

    def interrupted(*args):
        matches = find(*args)
        monkeypatch.setattr(processing, "find_matches", find)
        if event == "decision":
            open_and_decide(client, world.lecturer_a, work)
        else:
            add(client, world, [NOTES[1]], "second.docx")
            prepare_next_material()
        return matches

    monkeypatch.setattr(processing, "find_matches", interrupted)
    compare_next_result()
    result = TextResult.objects.get(submission=work)
    assert not result.matches.exists() and result.compared_materials is None
    if event == "decision":
        assert not result.comparison_waiting
        assert "has not been compared" in text_of(client.get(url(work)))
    else:
        assert result.comparison_waiting
        compare_next_result()
        result.refresh_from_db()
        assert result.compared_materials == 2


def test_failed_comparison_does_not_stop_the_review(
    client, world, assignment, model, monkeypatch, caplog
):
    add(client, world)
    prepare_next_material()
    work = screen(assignment, world.student_a, docx_bytes(prose(5)))
    monkeypatch.setattr(processing, "find_matches", lambda *args: 1 / 0)
    compare_next_result()
    assert compare_next_result() is None and "ZeroDivisionError" in caplog.text
    open_and_decide(client, world.lecturer_a, work)
    assert "has not been compared" in text_of(client.get(url(work)))
    assert work.reviews.exists()


# Without the model


def test_platform_works_without_the_model(client, world, assignment, no_model, capsys):
    before = send(assignment, world.student_a, docx_bytes(prose(5)))
    run_all()
    assert before.text_result.compared_materials == 0
    material = add(client, world)
    work = send(assignment, world.student_a, docx_bytes(prose(10)))
    run_all()
    material.refresh_from_db()
    work.refresh_from_db()
    assert material.status == "waiting" and work.status == "complete"
    assert not CourseMatch.objects.exists()


def test_work_waits_if_the_model_disappears(client, world, assignment, model, monkeypatch):
    add(client, world)
    prepare_next_material()
    work = screen(assignment, world.student_a, docx_bytes(prose(5)))
    monkeypatch.setattr(embedding, "available", lambda: False)
    assert compare_next_result() is None
    assert "comparison has not finished" in text_of(client.get(url(work)))


def test_damaged_model_files_are_refused(settings, tmp_path):
    settings.EMBEDDING_MODEL_DIR = str(tmp_path)
    embedding.get_embedder.cache_clear()
    (tmp_path / embedding.WEIGHTS).write_bytes(b"synthetic")
    with pytest.raises(ValueError, match="damaged"):
        embedding.get_embedder()


@pytest.mark.skipif(not embedding.available(), reason="the matching model is not installed")
def test_the_real_model(client, world, assignment):
    embedder = embedding.get_embedder()
    passages = split_passages("\n\n".join([*prose(30), *NOTES]), embedder.count_tokens)
    lengths = [len(ids) for ids in embedder.model.tokenizer(passages)["input_ids"]]
    assert max(lengths) <= 128 <= embedder.model.max_seq_length
    reworded = "Fertile ground is lost when rain and strong winds strip the surface of farmland."
    own = embedder.embed([reworded])
    assert np.linalg.norm(own[0]) == pytest.approx(1, abs=1e-5)
    [(_, other, similarity)] = closest(own, embedder.embed(NOTES))
    assert other == 0 and similarity > 0.5
    add(client, world)
    prepare_next_material()
    screen(assignment, world.student_a, docx_bytes([reworded] * 3))
    assert run_one() is None
    assert "erosion" in compare_next_result().matches.first().chunk.text
