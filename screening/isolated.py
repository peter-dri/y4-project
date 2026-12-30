"""Read an untrusted file in a separate process: limited in time, and given no secrets."""

import json
import os
import subprocess
import sys

from django.conf import settings

from .extraction import ExtractionError

SAFE_ENVIRONMENT = ("SYSTEMROOT", "PATH", "TEMP", "TMP", "LANG")


def run_isolated(module, *arguments, timeout, too_slow):
    try:
        done = subprocess.run(
            [sys.executable, "-m", module, *arguments],
            cwd=settings.BASE_DIR,
            env={name: os.environ[name] for name in SAFE_ENVIRONMENT if name in os.environ},
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise ExtractionError(too_slow) from None
    if done.returncode:
        # Leave out the process output, which could contain student text.
        raise RuntimeError(f"{module} stopped with code {done.returncode}")
    output = json.loads(done.stdout)
    if "error" in output:
        raise ExtractionError(output["error"])
    return output
