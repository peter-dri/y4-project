"""Fetch one published file and refuse it unless it is exactly the expected one."""

import hashlib
import urllib.request


class DownloadError(Exception):
    pass


def fetch(url, sha256, limit=5 * 1024 * 1024):
    for attempts_left in (2, 1, 0):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read(limit + 1)
            break
        except OSError as error:
            if not attempts_left:
                name = type(error).__name__
                raise DownloadError(f"The download failed ({name}). Try again.") from None
    if hashlib.sha256(data).hexdigest() != sha256:
        raise DownloadError("The downloaded file is not the expected one, so it was not used.")
    return data
