"""Waiting for a file that someone else still has open.

Windows refuses to delete or replace an open file, and to open one that is just
being replaced; macOS and Linux allow all of it. The other side is a thread of our
own that reads, a virus scanner or the search index, and it is done within moments.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable

#: Far longer than reading a file takes, short enough for a waiting request.
BUSY_TIMEOUT_SECONDS = 2.0
_PAUSE_SECONDS = 0.01


def retry_while_busy[T](action: Callable[[], T]) -> T:
    """Repeat ``action`` until the file is free; raise its error when time is up."""

    deadline = time.monotonic() + BUSY_TIMEOUT_SECONDS
    while True:
        try:
            return action()
        except PermissionError:
            # Elsewhere the error means missing rights, and waiting does not grant them.
            if os.name != "nt" or time.monotonic() >= deadline:
                raise
        time.sleep(_PAUSE_SECONDS)


__all__ = ["BUSY_TIMEOUT_SECONDS", "retry_while_busy"]
