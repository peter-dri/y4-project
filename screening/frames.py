"""Take still frames from a video and find faces in them. No Django dependency.

Like extraction.py, the worker runs this file as a separate process. Sound is ignored.
"""

import json
import os
import sys
from pathlib import Path

# Read before OpenCV loads. A disguised playlist must not make it open other files or websites.
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
    "protocol_whitelist;file|format_whitelist;mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"
)
os.environ.setdefault("OPENCV_LOG_LEVEL", "SILENT")

import cv2  # noqa: E402

MEMORY_LIMIT = 4 * 1024**3
MAX_PIXELS = 4096 * 2304
STORED_SIDE = 960
DETECTION_SIDE = 640  # The detector was trained on faces of roughly 10 to 300 pixels.
MIN_CONFIDENCE = 0.8
UNREADABLE = (
    "This video could not be read. It may be damaged. Export it as MP4 and submit it again."
)


class VideoError(Exception):
    """A problem with the file. The message is shown to students and lecturers."""


def shrink(image, side):
    scale = side / max(image.shape[:2])
    if scale >= 1:
        return image
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def find_faces(detector, image):
    """Boxes and landmarks as shares of the image size, largest face first."""
    small = shrink(image, DETECTION_SIDE)
    height, width = small.shape[:2]
    detector.setInputSize((width, height))
    _, found = detector.detect(small)
    faces = []
    for row in found if found is not None else []:
        values = [float(value) for value in row]
        shares = [v / (height if i % 2 else width) for i, v in enumerate(values[:14])]
        left, top = max(shares[0], 0), max(shares[1], 0)
        right, bottom = min(shares[0] + shares[2], 1), min(shares[1] + shares[3], 1)
        faces.append(
            {
                "box": [round(v, 4) for v in (left, top, right - left, bottom - top)],
                # Eye, eye, nose, mouth corner, mouth corner.
                "points": [round(v, 4) for v in shares[4:14]],
                "confidence": round(values[14], 3),
            }
        )
    return sorted(faces, key=lambda face: -face["box"][2] * face["box"][3])


def sample(path, max_frames, max_seconds):
    """Return (seconds, frame) pairs, one per second or fewer, and the length of the video.

    Every frame is stepped through, because phones record at varying speeds and browser
    recordings often do not state their length.
    """
    video = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG)
    if not video.isOpened():
        raise VideoError(UNREADABLE)
    width, height = video.get(cv2.CAP_PROP_FRAME_WIDTH), video.get(cv2.CAP_PROP_FRAME_HEIGHT)
    if width * height > MAX_PIXELS:
        raise VideoError("This video's picture is larger than 4K. Export a smaller version.")
    too_long = f"This video is longer than the limit of {max_seconds / 60:g} minutes."
    rate = video.get(cv2.CAP_PROP_FPS)
    rate = rate if 1 <= rate <= 240 else 30
    stated = video.get(cv2.CAP_PROP_FRAME_COUNT) / rate
    interval = max(1.0, stated / max_frames) if 0 < stated <= max_seconds else 1.0
    kept, number, now, due = [], 0, 0.0, 0.0
    while video.grab():
        now = max(now, video.get(cv2.CAP_PROP_POS_MSEC) / 1000 or number / rate)
        number += 1
        if now > max_seconds + 1:
            raise VideoError(too_long)
        if now + 1e-6 < due:
            continue
        ok, image = video.retrieve()
        if not ok or image is None:
            continue
        kept.append((now, shrink(image, STORED_SIDE)))
        due = max(due + interval, now + interval / 2)
        if len(kept) > max_frames:  # The stated length was wrong, so sample half as often.
            kept = kept[::2]
            interval *= 2
            due = kept[-1][0] + interval
    video.release()
    if not kept:
        raise VideoError(UNREADABLE)
    return kept, now


def extract(path, folder, detector_file, max_frames, max_seconds):
    kept, length = sample(path, max_frames, max_seconds)
    detector = None
    if detector_file:
        detector = cv2.FaceDetectorYN.create(detector_file, "", (320, 320), MIN_CONFIDENCE)
    frames = []
    for number, (seconds, image) in enumerate(kept, start=1):
        ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not ok:
            raise VideoError(UNREADABLE)
        (Path(folder) / f"{number}.jpg").write_bytes(encoded.tobytes())
        frames.append(
            {
                "seconds": round(seconds, 2),
                "width": image.shape[1],
                "height": image.shape[0],
                "faces": find_faces(detector, image) if detector else [],
            }
        )
    return {"seconds": round(length, 2), "faces_searched": bool(detector), "frames": frames}


def limit_memory():
    try:
        import resource
    except ImportError:  # Windows has no equivalent; the time limit still applies.
        return
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))


if __name__ == "__main__":
    limit_memory()
    cv2.setNumThreads(2)
    try:
        output = extract(*sys.argv[1:4], int(sys.argv[4]), int(sys.argv[5]))
    except VideoError as error:
        output = {"error": str(error)}
    except (cv2.error, MemoryError):
        output = {"error": UNREADABLE}
    print(json.dumps(output))
