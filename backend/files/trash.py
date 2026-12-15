"""Deleting the user's files: to the Recycle Bin, so a delete can be undone.

Used by the user-facing deletes (an input, a final/combined file, a whole
application). Caches, temp files and regenerated outputs are still unlinked.

``HTP_NO_RECYCLE`` (set by the tests and the sandbox) deletes permanently, so
throwaway data never fills the real Recycle Bin. Off Windows there is no Recycle
Bin API without an extra dependency: files are deleted permanently and logged.
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path

log = logging.getLogger("htp.files")


class RecycleError(OSError):
    pass


def discard(path: Path) -> None:
    """Move ``path`` (a file or a folder) to the Recycle Bin. Missing paths are ignored."""
    if not path.exists():
        return
    if os.environ.get("HTP_NO_RECYCLE") or sys.platform != "win32":
        if sys.platform != "win32" and not os.environ.get("HTP_NO_RECYCLE"):
            log.warning("no Recycle Bin on %s: deleting %s permanently", sys.platform, path)
        _remove(path)
        return
    _recycle(path.resolve())
    if path.exists():
        raise RecycleError(f"Could not move {path} to the Recycle Bin.")


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _recycle(path: Path) -> None:
    """SHFileOperationW with FOF_ALLOWUNDO: the shell's own "Delete" (to the Recycle Bin)."""
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    FO_DELETE = 0x0003
    FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 0x0004, 0x0010, 0x0040, 0x0400
    op = SHFILEOPSTRUCTW(
        wFunc=FO_DELETE,
        pFrom=str(path) + "\0",  # the API wants a double-NUL-terminated list; ctypes adds the second
        fFlags=FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI,
    )
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.fAnyOperationsAborted:
        raise RecycleError(f"Could not move {path} to the Recycle Bin (shell error {code:#x}).")
    log.info("recycled %s", path)
