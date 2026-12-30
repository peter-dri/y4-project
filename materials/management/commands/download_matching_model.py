from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from materials import embedding

# Only what is needed to run it. The weights format cannot contain code.
FILES = [
    embedding.WEIGHTS,
    *("config.json", "config_sentence_transformers.json", "modules.json", "1_Pooling/config.json"),
    *("sentence_bert_config.json", "special_tokens_map.json", "tokenizer.json"),
    *("tokenizer_config.json", "vocab.txt"),
]


class Command(BaseCommand):
    help = "Download the model for course-material comparison (about 90 MB). Run it once."

    def handle(self, **options):
        try:
            from huggingface_hub import snapshot_download
        except ImportError:
            raise CommandError(
                "Install the packages first: pip install -r requirements/matching.txt"
            ) from None
        folder = Path(settings.EMBEDDING_MODEL_DIR)
        try:
            snapshot_download(
                embedding.REPOSITORY,
                revision=embedding.REVISION,
                local_dir=folder,
                allow_patterns=FILES,
            )
        except Exception as error:
            raise CommandError(
                f"The download did not finish ({type(error).__name__}). Run this again to resume."
            ) from None
        if not embedding.weights_are_intact(folder):
            raise CommandError(f"The files in {folder} are not the expected ones. Delete them.")
        self.stdout.write(f"The model is ready in {folder}. Restart the worker to use it.")
