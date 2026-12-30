"""Screen one written submission: extract the text, then calculate its features."""

import json
import os
import subprocess
import sys

from django.conf import settings

from . import features
from .activation import score_fields
from .extraction import ExtractionError
from .models import TextResult

SAFE_ENVIRONMENT = ("SYSTEMROOT", "PATH", "TEMP", "TMP", "LANG")
MIN_ENGLISH_SHARE = 0.2
MIN_WORDS_TO_JUDGE_LANGUAGE = 30


def extract_in_subprocess(path, prose_only=True):
    mode = "prose" if prose_only else "all"
    try:
        done = subprocess.run(
            [sys.executable, "-m", "screening.extraction", path, mode],
            cwd=settings.BASE_DIR,
            env={name: os.environ[name] for name in SAFE_ENVIRONMENT if name in os.environ},
            capture_output=True,
            timeout=settings.SCREENING_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        raise ExtractionError("This document took too long to read.") from None
    if done.returncode:
        # Leave out the process output, which could contain student text.
        raise RuntimeError(f"Text extraction stopped with code {done.returncode}")
    output = json.loads(done.stdout)
    if "error" in output:
        raise ExtractionError(output["error"])
    return output


def analyse(text):
    """Everything calculated from the text. Also used when training, so both always agree."""
    analysis = features.Analysis(text)
    words, warnings = len(analysis.words), []
    if not words:
        warnings.append(TextResult.Warning.NO_TEXT)
    elif words < settings.MIN_WORDS_TO_SCORE:
        warnings.append(TextResult.Warning.TOO_SHORT)
    if words >= MIN_WORDS_TO_JUDGE_LANGUAGE and analysis.english_share < MIN_ENGLISH_SHARE:
        warnings.append(TextResult.Warning.NOT_ENGLISH)
    return {
        "word_count": words,
        "sentence_count": len(analysis.sentences),
        "features": features.extract_features(analysis) if words else {},
        "features_version": features.VERSION,
        "warnings": [str(warning) for warning in warnings],
    }


def screen(submission):
    """Do the slow work now and return a function that saves the result."""
    extracted = extract_in_subprocess(submission.file.path)
    values = {
        "extracted_text": extracted["text"],
        "excluded": extracted["excluded"],
        **analyse(extracted["text"]),
    }

    def save():
        scorable = TextResult(**values).can_be_scored
        TextResult.objects.update_or_create(
            submission=submission,
            defaults={
                **values,
                "comparison_waiting": True,
                **score_fields(values["features"], scorable),
            },
        )

    return save
