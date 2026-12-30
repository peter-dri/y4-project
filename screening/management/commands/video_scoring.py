import hashlib
import json
import tempfile
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from screening import mesonet
from screening.downloads import DownloadError, fetch
from screening.models import ModelVersion
from screening.video import detector_file

VERSION = "meso4-df-2018"
URL = "https://cdn.jsdelivr.net/gh/DariusAf/MesoNet@master/weights/Meso4_DF.h5"
SHA256 = "036ed30d04ffd9c7506f825b97c86aa64915f5818931da96817b169aad790af5"
THRESHOLD = 0.5
WARNING = (
    "Video scoring is ON for new videos. This 2018 model has not been evaluated here, and "
    "published tests on newer manipulated videos put it close to guessing. Read "
    "docs/video-model.md before anyone relies on it."
)


def add_model():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "weights.h5"
        path.write_bytes(fetch(URL, SHA256))
        weights = mesonet.read_h5(path)
    artifact = json.dumps({"threshold": THRESHOLD, "weights": mesonet.pack(weights)})
    return ModelVersion.objects.create(
        type=ModelVersion.Type.VIDEO,
        version=VERSION,
        trained_at=timezone.now().replace(year=2018, month=9, day=1),
        configuration={
            "source": URL,
            "source_sha256": SHA256,
            "licence": "Apache-2.0",
            "authors": "Afchar, Nozick, Yamagishi and Echizen (2018)",
            "note": "Published weights, not trained by this project. Trained date is approximate.",
        },
        artifact=artifact,
        artifact_sha256=hashlib.sha256(artifact.encode()).hexdigest(),
    )


class Command(BaseCommand):
    help = "Switch automatic scoring of new videos on or off. It is off unless switched on."

    def add_arguments(self, parser):
        parser.add_argument("state", choices=["on", "off", "status"])

    def handle(self, *, state, **options):
        videos = ModelVersion.objects.filter(type=ModelVersion.Type.VIDEO)
        if state == "status":
            active = videos.filter(active=True).first()
            self.stdout.write(f"Video scoring is {f'on ({active})' if active else 'off'}.")
            return
        if state == "off":
            videos.update(active=False)
            self.stdout.write("Video scoring is off. Lecturers inspect the frames themselves.")
            return
        if not detector_file():
            raise CommandError("Run download_face_detector first. Scoring needs it.")
        try:
            model = videos.filter(version=VERSION).first() or add_model()
        except DownloadError as error:
            raise CommandError(str(error)) from None
        with transaction.atomic():
            videos.exclude(pk=model.pk).update(active=False)
            videos.filter(pk=model.pk).update(active=True)
        self.stdout.write(WARNING)
