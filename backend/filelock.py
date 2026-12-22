"""A lock between processes: the app, a maintenance script, a test run, another checkout.

The OS holds it on an open file and releases it if the process dies, so a stale
lock file never blocks anyone. Threads of one process need their own lock around it.
"""
from __future__ import annotations

import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class FileLockTimeout(TimeoutError):
    pass


if sys.platform == "win32":
    import msvcrt

    def _try_lock(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fh) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fh) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextmanager
def process_lock(path: Path, timeout: float) -> Iterator[None]:
    """Hold the lock file at ``path``; raises ``FileLockTimeout`` after ``timeout`` seconds."""
    with open(path, "a+b") as fh:
        deadline = time.monotonic() + timeout
        while True:
            try:
                _try_lock(fh)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise FileLockTimeout(f"Another HTP process held {path.name} for {timeout:.0f}s.") from exc
                time.sleep(0.05)
        try:
            yield
        finally:
            _unlock(fh)
