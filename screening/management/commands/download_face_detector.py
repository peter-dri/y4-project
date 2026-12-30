from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from screening.downloads import DownloadError, fetch

# YuNet, published by OpenCV under the MIT licence.
URL = (
    "https://huggingface.co/opencv/face_detection_yunet/resolve/"
    "3cc26e7f1014a5ee5d74a42acee58bafc9d0a310/face_detection_yunet_2023mar.onnx"
)
SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"


class Command(BaseCommand):
    help = "Download the model that finds faces in video frames (under 1 MB). Run it once."

    def handle(self, **options):
        try:
            data = fetch(URL, SHA256)
        except DownloadError as error:
            raise CommandError(str(error)) from None
        path = Path(settings.FACE_DETECTOR_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.stdout.write(f"The face detector is ready in {path}. New videos will use it.")
