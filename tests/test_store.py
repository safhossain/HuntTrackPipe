"""SessionStore locking: session.json writes are serialized across processes."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from backend.sessions import store as store_mod
from backend.sessions.store import SessionStore

REPO = Path(__file__).resolve().parent.parent

HOLD_LOCK = """
import sys
from pathlib import Path
from backend.sessions.store import write_lock
with write_lock(Path(sys.argv[1])):
    print("locked", flush=True)
    sys.stdin.read()  # hold until the parent closes stdin
"""


def _hold_lock_in_child(root: Path) -> subprocess.Popen:
    child = subprocess.Popen(
        [sys.executable, "-c", HOLD_LOCK, str(root)], cwd=REPO,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    assert child.stdout.readline().strip() == "locked"
    return child


def test_update_waits_for_a_lock_held_by_another_process(env, session):
    store = SessionStore(env.applications_abs)
    child = _hold_lock_in_child(env.applications_abs)
    done = threading.Event()

    def edit():
        store.update(session.folder, lambda s: setattr(s, "notes", "written after the other process"))
        done.set()

    worker = threading.Thread(target=edit)
    try:
        worker.start()
        time.sleep(0.5)
        assert not done.is_set(), "update ran while another process held the lock"
    finally:
        child.stdin.close()
        child.wait(timeout=10)
    worker.join(timeout=10)
    assert done.is_set()
    assert store.load(session.folder).notes == "written after the other process"


def test_lock_times_out_with_a_clear_error(env, session, monkeypatch):
    store = SessionStore(env.applications_abs)
    monkeypatch.setattr(store_mod, "LOCK_TIMEOUT_S", 0.2)
    child = _hold_lock_in_child(env.applications_abs)
    try:
        with pytest.raises(store_mod.SessionLockTimeout):
            store.update(session.folder, lambda s: None)
    finally:
        child.stdin.close()
        child.wait(timeout=10)
