"""The sentence-embedding model. It runs on this computer; no text is sent anywhere."""

import hashlib
import importlib.util
import os
from functools import cache
from pathlib import Path

from django.conf import settings

# Fixed to one published revision, so everyone gets the same numbers.
REPOSITORY = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
WEIGHTS = "model.safetensors"
WEIGHTS_SHA256 = "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db"
NAME = f"{REPOSITORY}@{REVISION[:12]}"


class SentenceEmbedder:
    name = NAME

    def __init__(self):
        os.environ["HF_HUB_OFFLINE"] = "1"  # Never contact the model's website from here.
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(
            settings.EMBEDDING_MODEL_DIR, device="cpu", local_files_only=True
        )

    def count_tokens(self, text):
        return len(self.model.tokenizer.tokenize(text))

    def embed(self, passages):
        return self.model.encode(
            passages, batch_size=32, normalize_embeddings=True, show_progress_bar=False
        ).astype("<f4")


def weights_are_intact(folder):
    try:
        with open(Path(folder) / WEIGHTS, "rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest() == WEIGHTS_SHA256
    except OSError:
        return False


def available():
    """False when the optional packages or the model files are missing."""
    installed = importlib.util.find_spec("sentence_transformers") is not None
    return installed and (Path(settings.EMBEDDING_MODEL_DIR) / WEIGHTS).is_file()


@cache
def get_embedder():
    """Load the model once per worker."""
    if not weights_are_intact(settings.EMBEDDING_MODEL_DIR):
        raise ValueError("The embedding model's files are damaged. Download them again.")
    return SentenceEmbedder()
