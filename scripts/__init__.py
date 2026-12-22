"""Scripts package. One-time migrations live under ``scripts.one_time``.

A script that hits a tracker problem (Excel has it open, a column is missing) ends with
that message instead of a traceback, whether or not it handles the error itself.
"""
import sys

_default_hook = sys.excepthook


def _excepthook(kind, exc, tb):
    from backend.excel.tracker import TrackerError

    if issubclass(kind, TrackerError):
        print(f"Stopped: {exc}", file=sys.stderr)
    else:
        _default_hook(kind, exc, tb)


sys.excepthook = _excepthook
