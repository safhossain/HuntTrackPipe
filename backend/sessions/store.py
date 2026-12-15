"""Create / load / save ``session.json`` inside each application folder."""
from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from .models import Posting, Session, utc_now

SESSION_FILE = "session.json"
POSTING_FILE = "posting.txt"
LOCK_FILE = ".htp_sessions.lock"
LOCK_TIMEOUT_S = 30.0
_WRITE_LOCK = Lock()


class SessionLockTimeout(TimeoutError):
    pass


@contextmanager
def write_lock(root: Path, timeout: float | None = None) -> Iterator[None]:
    """Serialize session.json writes across threads *and* processes (the API,
    a maintenance script, a second server). The OS lock sits on
    ``<applications_dir>/.htp_sessions.lock`` and is released if a process dies."""
    with _WRITE_LOCK:
        root.mkdir(parents=True, exist_ok=True)
        with open(root / LOCK_FILE, "a+b") as fh:
            _lock(fh, LOCK_TIMEOUT_S if timeout is None else timeout)
            try:
                yield
            finally:
                _unlock(fh)


if sys.platform == "win32":
    import msvcrt

    def _lock(fh, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while True:
            fh.seek(0)
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if time.monotonic() >= deadline:
                    raise SessionLockTimeout(f"Another HTP process held {LOCK_FILE} for {timeout:.0f}s.")
                time.sleep(0.05)

    def _unlock(fh) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(fh, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return
            except OSError:
                if time.monotonic() >= deadline:
                    raise SessionLockTimeout(f"Another HTP process held {LOCK_FILE} for {timeout:.0f}s.")
                time.sleep(0.05)

    def _unlock(fh) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _replace_file(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class SessionStore:
    def __init__(self, applications_dir: Path):
        self.root = applications_dir

    # -- paths -------------------------------------------------------------
    def folder_path(self, folder: str) -> Path:
        return self.root / folder

    def existing_folder_names(self) -> list[str]:
        if not self.root.exists():
            return []
        return [p.name for p in self.root.iterdir() if p.is_dir() and not p.name.startswith(".")]

    # -- CRUD --------------------------------------------------------------
    def create(self, session: Session) -> Path:
        path = self.folder_path(session.folder)
        if path.exists():
            raise FileExistsError(f"Application folder already exists: {path}")
        path.mkdir(parents=True)
        (path / POSTING_FILE).write_text(session.posting.text, encoding="utf-8")
        self.save(session)
        return path

    def save(self, session: Session) -> None:
        with write_lock(self.root):
            path = self.folder_path(session.folder) / SESSION_FILE
            if path.exists():
                # A save for notes, files, or Q&A may have loaded before a posting edit.
                posting = self.load(session.folder).posting
                session.posting.text = posting.text
                session.posting.hash = posting.hash
            self._save_session(path, session)

    def update(self, folder: str, mutate: Callable[[Session], None]) -> Session:
        """Apply ``mutate`` to the session as it is on disk now and save it.

        Requests that take a while (model calls, conversions) must write through
        this, changing only their own fields, so they do not undo edits saved
        in the meantime."""
        with write_lock(self.root):
            session = self.load(folder)
            mutate(session)
            self._save_session(self.folder_path(folder) / SESSION_FILE, session)
        return session

    def update_posting(self, folder: str, text: str, text_hash: str) -> Posting:
        folder_path = self.folder_path(folder)
        if folder_path.name != folder or folder_path.resolve().parent != self.root.resolve():
            raise FileNotFoundError(f"No session for folder {folder!r}")
        with write_lock(self.root):
            session = self.load(folder)
            posting_path = folder_path / POSTING_FILE
            try:
                original = posting_path.read_bytes()
            except FileNotFoundError:
                original = None

            session.posting.text = text
            session.posting.hash = text_hash
            _replace_file(posting_path, text.encode("utf-8"))
            try:
                self._save_session(folder_path / SESSION_FILE, session)
            except Exception:
                if original is None:
                    posting_path.unlink()
                else:
                    _replace_file(posting_path, original)
                raise
            return session.posting

    @staticmethod
    def _save_session(path: Path, session: Session) -> None:
        _replace_file(path, session.model_dump_json(indent=2, by_alias=True).encode("utf-8"))

    def load(self, folder: str) -> Session:
        path = self.folder_path(folder) / SESSION_FILE
        return Session.model_validate_json(path.read_text(encoding="utf-8"))

    @contextmanager
    def update_with_workbook(
        self, folder: str, destination: str, written: dict, mutate: Callable[[Session], None] | None = None,
    ):
        """Keep the folder and review aligned with the pending atomic workbook save.
        ``mutate`` applies further session changes that must land with the same save."""
        original = self.folder_path(folder)
        target = self.folder_path(destination)
        root = self.root.resolve()
        for name, path in ((folder, original), (destination, target)):
            if name.startswith(".") or path.name != name or path.resolve() != root / name or path.is_symlink():
                raise ValueError("Expected a managed application folder directly inside the applications directory.")
        with write_lock(self.root):
            saved = (original / SESSION_FILE).read_bytes()
            session = Session.model_validate_json(saved)
            if session.folder != folder:
                raise ValueError("Session folder name does not match its directory.")
            renamed = folder != destination
            if renamed:
                if target.exists() and not original.samefile(target):
                    raise FileExistsError(f"Application folder already exists: {destination}")
                original.rename(target)
            try:
                session.folder = destination
                session.review.values.update({k: v for k, v in written.items() if k != "Folder"})
                session.review.pending_write = None
                session.review.written_at = utc_now()
                if mutate is not None:
                    mutate(session)
                self._save_session(target / SESSION_FILE, session)
                try:
                    yield
                except Exception:
                    _replace_file(target / SESSION_FILE, saved)
                    raise
            except Exception:
                if renamed:
                    target.rename(original)
                raise

    def list_sessions(self) -> list[Session]:
        out: list[Session] = []
        for name in self.existing_folder_names():
            if (self.folder_path(name) / SESSION_FILE).exists():
                try:
                    out.append(self.load(name))
                except Exception:  # corrupt file: skip, UI can show it as unmanaged
                    continue
        out.sort(key=lambda s: s.created_at, reverse=True)
        return out

    def unmanaged_folders(self) -> list[str]:
        return [n for n in self.existing_folder_names() if not (self.folder_path(n) / SESSION_FILE).exists()]
