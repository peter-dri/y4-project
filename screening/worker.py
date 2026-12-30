import logging

from submissions.models import Submission

from . import queue, text
from .extraction import ExtractionError

logger = logging.getLogger(__name__)

# Video joins this list in milestone 8. Until then its jobs simply wait.
SCREENERS = {Submission.Kind.TEXT: text.screen}


def run_one():
    """Screen the next waiting submission. Returns its job, or None if nothing is waiting."""
    job = queue.claim(list(SCREENERS))
    if job is None:
        return None
    try:
        queue.complete(job, SCREENERS[job.submission.kind](job.submission))
    except ExtractionError as error:
        queue.fail(job, str(error))
    except Exception as error:
        # Name the error only: its message could contain student text.
        logger.error("Submission %s: %s", job.submission_id, type(error).__name__)
        queue.retry_or_give_up(job)
    job.refresh_from_db()
    return job
