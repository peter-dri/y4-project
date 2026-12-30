import json
from datetime import timedelta

import cv2
import numpy as np
import pytest
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from scipy.signal import correlate2d

from screening import downloads, frames, mesonet, video
from screening.management.commands import video_scoring
from screening.models import ModelVersion, VideoFrame, VideoResult
from screening.worker import run_one
from submissions.models import Assignment, Submission

from .test_reviews import decide, open_and_decide, text_of, url
from .test_worker import screen, send

FACE = {
    "box": [0.25, 0.25, 0.5, 0.5],
    "points": [0.4, 0.4, 0.6, 0.4, 0.5, 0.5, 0.42, 0.62, 0.58, 0.62],
    "confidence": 0.95,
}


@pytest.fixture(scope="session")
def make_video(tmp_path_factory):
    """Synthetic: a square moving over a plain background."""
    folder = tmp_path_factory.mktemp("videos")

    def make(seconds=3, name="a.mp4", codec="mp4v", fps=10, size=(320, 240)):
        path = folder / f"{seconds}-{fps}-{size[0]}-{name}"
        if not path.exists():
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*codec), fps, size)
            assert writer.isOpened()
            for number in range(int(seconds * fps)):
                image = np.full((size[1], size[0], 3), 90, "u1")
                x = number * 3 % (size[0] - 60)
                image[60:120, x : x + 60] = (40, 180, 220)
                writer.write(image)
            writer.release()
        return path

    return make


@pytest.fixture
def no_detector(settings, tmp_path):
    settings.FACE_DETECTOR_FILE = str(tmp_path / "missing.onnx")


@pytest.fixture
def accepts_video(assignment):
    Assignment.objects.update(accepts_video=True)
    assignment.refresh_from_db()
    return assignment


@pytest.fixture
def work(world, accepts_video, make_video, no_detector):
    return screen(accepts_video, world.student_a, make_video().read_bytes(), "talk.mp4")


def random_weights(seed=1):
    random = np.random.default_rng(seed)
    weights, channels = {}, 3
    for n, (kernel, out) in enumerate(((3, 8), (5, 8), (5, 16), (5, 16)), start=1):
        weights[f"conv{n}.kernel"] = random.normal(0, 0.1, (kernel, kernel, channels, out))
        weights[f"conv{n}.bias"] = random.normal(0, 0.1, out)
        weights[f"norm{n}.gamma"] = random.uniform(0.5, 1.5, out)
        weights[f"norm{n}.beta"] = random.normal(0, 0.1, out)
        weights[f"norm{n}.moving_mean"] = random.normal(0, 0.1, out)
        weights[f"norm{n}.moving_variance"] = random.uniform(0.5, 1.5, out)
        channels = out
    weights["dense1.kernel"] = random.normal(0, 0.05, (1024, 16))
    weights["dense1.bias"] = random.normal(0, 0.1, 16)
    weights["dense2.kernel"] = random.normal(0, 0.1, (16, 1))
    weights["dense2.bias"] = random.normal(0, 0.1, 1)
    return {name: value.astype("f4") for name, value in weights.items()}


@pytest.fixture
def pretend(monkeypatch):
    """Pretend that faces were found, and that the model gives them these scores."""

    def set_up(scores, faces=(FACE,), active=True):
        real = video.run_isolated

        def with_faces(*args, **kwargs):
            found = real(*args, **kwargs)
            found["faces_searched"] = True
            for frame in found["frames"]:
                frame["faces"] = [dict(face) for face in faces]
            return found

        monkeypatch.setattr(video, "run_isolated", with_faces)
        remaining = iter(scores)
        monkeypatch.setattr(mesonet, "score", lambda face, weights: next(remaining))
        if active:
            artifact = json.dumps({"threshold": 0.5, "weights": mesonet.pack(random_weights())})
            monkeypatch.setattr(video_scoring, "fetch", lambda *args: b"")
            monkeypatch.setattr(mesonet, "read_h5", lambda path: random_weights())
            monkeypatch.setattr(video_scoring, "detector_file", lambda: "synthetic")
            call_command("video_scoring", "on")
            assert ModelVersion.objects.get(active=True).artifact == artifact

    return set_up


# Reading frames


@pytest.mark.parametrize(
    ("name", "codec"), [("a.mp4", "mp4v"), ("a.mov", "mp4v"), ("a.webm", "VP80")]
)
def test_one_frame_per_second(make_video, tmp_path, name, codec):
    found = frames.extract(make_video(4, name, codec), tmp_path, "", 120, 300)
    assert [round(f["seconds"]) for f in found["frames"]] == [0, 1, 2, 3]
    assert found["seconds"] == pytest.approx(4, abs=0.3) and not found["faces_searched"]
    assert cv2.imread(str(tmp_path / "1.jpg")).shape == (240, 320, 3)


def test_long_videos_are_sampled_evenly_up_to_the_limit(make_video, tmp_path):
    found = frames.extract(make_video(30, fps=5), tmp_path, "", 10, 300)
    times = [f["seconds"] for f in found["frames"]]
    assert len(times) == 10 and times[-1] >= 26
    assert max(np.diff(times)) - min(np.diff(times)) < 0.5


def test_wrong_stated_length_still_respects_the_limit(make_video, monkeypatch):
    real = cv2.VideoCapture

    class Lying:
        def __init__(self, *args):
            self.video = real(*args)

        def get(self, key):
            return 0 if key == cv2.CAP_PROP_FRAME_COUNT else self.video.get(key)

        def __getattr__(self, name):
            return getattr(self.video, name)

    monkeypatch.setattr(cv2, "VideoCapture", Lying)
    kept, _ = frames.sample(make_video(30, fps=5), 10, 300)
    times = [seconds for seconds, _ in kept]
    assert 5 <= len(times) <= 10 and times[-1] >= 22
    with pytest.raises(frames.VideoError, match="longer than the limit"):
        frames.sample(make_video(30, fps=5), 10, 10)


def test_large_frames_are_reduced(make_video, tmp_path):
    found = frames.extract(make_video(1, size=(1920, 1080)), tmp_path, "", 120, 300)
    assert (found["frames"][0]["width"], found["frames"][0]["height"]) == (960, 540)


def test_face_positions_are_shares_of_the_image():
    class Detector:
        def setInputSize(self, size):
            assert size == (640, 320)

        def detect(self, image):
            small = [0, 0, 32, 32, *[16] * 10, 0.9]
            edge = [480, 160, 320, 320, *[320, 160] * 5, 0.99]
            return 1, np.array([small, edge], "f4")

    [first, second] = frames.find_faces(Detector(), np.zeros((640, 1280, 3), "u1"))
    assert first["box"] == [0.75, 0.5, 0.25, 0.5]  # Largest first, and cut off at the edge.
    assert first["points"] == [0.5, 0.5] * 5 and second["box"] == [0, 0, 0.05, 0.1]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"\x00\x00\x00\x18ftypisom" + b"broken" * 50, "could not be read"),
        (b"\x00\x00\x00\x18ftyp\n#EXTM3U\n#EXTINF:1,\nC:/Windows/win.ini\n", "could not be read"),
    ],
)
def test_unreadable_videos_fail_with_a_message(client, world, accepts_video, data, message):
    work = screen(accepts_video, world.student_a, data, "a.mp4")
    assert work.status == "failed" and work.job.attempts == 1 and message in work.job.error
    client.force_login(world.student_a)
    assert message in text_of(client.get(f"/submissions/{work.pk}/"))
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(work)))
    assert "The video could not be screened" in page
    assert decide(client, work).status_code == 302 and work.reviews.exists()


def test_too_long_and_too_slow(world, accepts_video, make_video, settings, no_detector):
    settings.MAX_VIDEO_SECONDS = 1
    work = screen(accepts_video, world.student_a, make_video(4).read_bytes(), "a.mp4")
    assert "longer than the limit" in work.job.error
    settings.VIDEO_TIMEOUT_SECONDS = 0.05
    work = screen(accepts_video, world.student_a, make_video(3).read_bytes(), "a.mp4")
    assert "to read" in work.job.error and not default_storage.exists("frames")


# Manual review


def test_manual_review_end_to_end(client, world, work):
    assert work.status == "complete"
    result = work.video_result
    assert (result.mode, result.frames_sampled, result.frames.count()) == ("manual", 3, 3)
    assert result.frames_with_faces is None and result.model_version is None
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(work)))
    assert "Automatic video screening is not enabled." in page
    assert "Faces were not searched for" in page and "3 frames taken from 3 seconds" in page
    assert "Risk score" not in page and "flagged" not in page and "score 0" not in page
    assert "no accuracy to report" in page and "0:02" in page
    decide(client, work)
    assert work.reviews.exists()
    client.force_login(world.student_a)
    assert client.get(url(work)).status_code == 200


def test_frames_follow_the_report_permissions(client, world, work):
    address = f"/submissions/{work.pk}/frames/1/"
    assert client.get(address).status_code == 302
    client.force_login(world.student_a)
    assert client.get(address).status_code == 403  # No decision yet.
    for who in ("student_b", "lecturer_b", "admin"):
        client.force_login(getattr(world, who))
        assert client.get(address).status_code == 404
    client.force_login(world.lecturer_a)
    response = client.get(address)
    assert response["Content-Type"] == "image/jpeg" and "no-store" in response["Cache-Control"]
    data = np.frombuffer(b"".join(response.streaming_content), "u1")
    assert cv2.imdecode(data, cv2.IMREAD_COLOR).shape == (240, 320, 3)
    assert client.get(f"/submissions/{work.pk}/frames/99/").status_code == 404
    open_and_decide(client, world.lecturer_a, work)
    client.force_login(world.student_a)
    assert client.get(address).status_code == 200
    client.force_login(world.student_b)
    assert client.get(address).status_code == 404


def test_no_faces_and_many_frames(
    client, world, accepts_video, make_video, no_detector, settings, pretend
):
    pretend([], faces=(), active=False)
    work = screen(accepts_video, world.student_a, make_video(20, fps=5).read_bytes(), "a.mp4")
    client.force_login(world.lecturer_a)
    page = client.get(url(work)).content.decode()
    assert "No faces were found." in page and "Show all 20 frames" in page
    assert page.count("<img") == 12 + 20


def test_faces_are_outlined_without_a_score(
    client, world, accepts_video, make_video, no_detector, pretend
):
    pretend([], active=False)
    work = screen(accepts_video, world.student_a, make_video().read_bytes(), "a.mp4")
    assert work.video_result.frames_with_faces == 3
    client.force_login(world.lecturer_a)
    page = client.get(url(work)).content.decode()
    assert '<rect x="80" y="60" width="160" height="120"/>' in page
    assert "Automatic video screening is not enabled." in page


def test_screening_again_replaces_the_frames(world, work, make_video):
    before = default_storage.listdir("frames")[1]
    save = video.screen(work)
    with pytest.raises(ZeroDivisionError), transaction.atomic():
        save()
        raise ZeroDivisionError
    assert set(before) <= set(default_storage.listdir("frames")[1])
    assert VideoFrame.objects.count() == 3


# Scoring by a model


def test_scoring_reports_counts_and_limits(
    client, world, accepts_video, make_video, no_detector, pretend
):
    pretend([0.2, 0.9, 0.5])
    work = screen(accepts_video, world.student_a, make_video().read_bytes(), "a.mp4")
    result = work.video_result
    assert (result.mode, result.frames_scored, result.frames_flagged) == ("model", 3, 2)
    client.force_login(world.lecturer_a)
    page = text_of(client.get(url(work)))
    assert "2 of 3 scored frames were flagged (67%)" in page and "meso4-df-2018" in page
    assert "This is not the probability that the video was manipulated." in page
    assert "score 0.90 (flagged)" in page and "Not yet evaluated." in page
    assert "not enabled" not in page and "fake" not in page.lower()


def test_small_faces_are_not_scored(client, world, accepts_video, make_video, no_detector, pretend):
    pretend([], faces=({**FACE, "box": [0.4, 0.4, 0.1, 0.1]},))
    work = screen(accepts_video, world.student_a, make_video().read_bytes(), "a.mp4")
    assert (work.video_result.frames_scored, work.video_result.frames_flagged) == (0, 0)
    client.force_login(world.lecturer_a)
    assert "no face was large enough" in text_of(client.get(url(work)))


def test_scoring_is_off_unless_switched_on(
    world, accepts_video, make_video, no_detector, pretend, capsys
):
    with pytest.raises(CommandError, match="download_face_detector"):
        call_command("video_scoring", "on")
    call_command("video_scoring", "status")
    assert "off" in capsys.readouterr().out
    pretend([0.9] * 3)
    assert "close to guessing" in " ".join(capsys.readouterr().out.split())
    call_command("video_scoring", "off")
    work = screen(accepts_video, world.student_a, make_video().read_bytes(), "a.mp4")
    assert work.video_result.mode == "manual"


def test_changed_model_is_refused(world, accepts_video, make_video, no_detector, pretend, caplog):
    pretend([0.9] * 3)
    ModelVersion.objects.update(artifact="{}")
    work = screen(accepts_video, world.student_a, make_video().read_bytes(), "a.mp4")
    assert work.video_result.mode == "manual" and "No video scores" in caplog.text


def test_database_refuses_counts_without_a_model(work):
    with pytest.raises(IntegrityError):
        VideoResult.objects.update(frames_flagged=1)


def test_unexpected_downloads_are_refused(tmp_path):
    file = tmp_path / "a.bin"
    file.write_bytes(b"synthetic")
    with pytest.raises(downloads.DownloadError, match="not the expected one"):
        downloads.fetch(file.as_uri(), "0" * 64)
    with pytest.raises(downloads.DownloadError, match="Try again"):
        downloads.fetch((tmp_path / "none").as_uri(), "0" * 64)


def test_network_matches_a_plain_calculation():
    """Compare with a second, slower implementation written from the published layers."""
    weights = random_weights()
    face = np.random.default_rng(2).random((256, 256, 3), "f4")
    x = face.astype("f8")
    for n, size in enumerate((2, 2, 2, 4), start=1):
        kernel = weights[f"conv{n}.kernel"]
        x = np.stack(
            [
                sum(correlate2d(x[..., i], kernel[..., i, o], "same") for i in range(x.shape[2]))
                + weights[f"conv{n}.bias"][o]
                for o in range(kernel.shape[3])
            ],
            axis=-1,
        ).clip(0)
        x = (x - weights[f"norm{n}.moving_mean"]) / (
            weights[f"norm{n}.moving_variance"] + 1e-3
        ) ** 0.5
        x = x * weights[f"norm{n}.gamma"] + weights[f"norm{n}.beta"]
        rows = [
            [x[r : r + size, c : c + size].max(axis=(0, 1)) for c in range(0, x.shape[1], size)]
            for r in range(0, x.shape[0], size)
        ]
        x = np.array(rows)
    x = x.reshape(-1) @ weights["dense1.kernel"] + weights["dense1.bias"]
    x = np.where(x > 0, x, 0.1 * x) @ weights["dense2.kernel"] + weights["dense2.bias"]
    assert mesonet.score(face, weights) == pytest.approx(1 - 1 / (1 + np.exp(-x[0])), abs=1e-4)


def test_weights_survive_storage():
    weights = random_weights()
    restored = mesonet.unpack(json.loads(json.dumps(mesonet.pack(weights))))
    assert all(np.array_equal(restored[name], value) for name, value in weights.items())


def test_tilted_faces_are_turned_upright():
    def marked(angle):
        """Two dark eyes and a mouth, turned around the nose."""
        turn = np.radians(angle)
        turn = np.array([[np.cos(turn), -np.sin(turn)], [np.sin(turn), np.cos(turn)]])
        places = np.array([[-30, -30], [30, -30], [0, 0], [-20, 35], [20, 35]]) @ turn.T + 200
        image = np.full((400, 400, 3), 255, "u1")
        for x, y in places:
            cv2.circle(image, (round(x), round(y)), 8, (0, 0, 0), -1)
        return mesonet.align(image, (places / 400).ravel())

    straight = marked(0)
    assert straight.shape == (256, 256, 3) and straight[128, 128].max() < 0.1
    for angle in (25, -40):
        assert np.abs(marked(angle) - straight).mean() < 0.02


def test_other_work_is_not_released_while_a_video_is_read(world, assignment, settings):
    from django.utils import timezone

    from screening import queue
    from screening.models import ScreeningJob

    send(assignment, world.student_a, b"%PDF-1.7 synthetic", "a.pdf")
    queue.claim(["text"])
    ScreeningJob.objects.update(started_at=timezone.now() - timedelta(seconds=500))
    queue.recover_abandoned()
    assert ScreeningJob.objects.get().status == "processing"
    assert run_one() is None and Submission.objects.count() == 1
