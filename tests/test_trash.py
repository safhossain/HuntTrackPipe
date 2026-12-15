"""User-facing deletes go to the Recycle Bin (``backend.files.trash``).

The shell call itself is faked: a test run must not fill the real Recycle Bin."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.files import trash
from backend.files.manager import FileManager
from backend.main import app


@pytest.fixture
def recycled(monkeypatch) -> list:
    """Turn the Recycle Bin on (conftest turns it off) and record what reaches it."""
    calls: list = []

    def fake_recycle(path):
        calls.append(path)
        trash._remove(path)  # what the shell does, minus the Recycle Bin

    monkeypatch.delenv("HTP_NO_RECYCLE", raising=False)
    monkeypatch.setattr(trash.sys, "platform", "win32")
    monkeypatch.setattr(trash, "_recycle", fake_recycle)
    return calls


def test_deleting_an_input_recycles_only_that_file(env, session, recycled):
    fm = FileManager(env)
    fm.add_input_bytes(session, "resume.txt", b"resume")
    fm.add_input_bytes(session, "letter.txt", b"letter")
    folder = fm.folder(session)
    fm.remove_input(session, 0)
    assert recycled == [(folder / "0_resume.txt").resolve()]
    assert (folder / "0_letter.txt").exists()  # the survivor was renumbered, not recycled


def test_deleting_a_final_recycles_it(env, session, recycled):
    fm = FileManager(env)
    fm.add_input_bytes(session, "resume.txt", b"resume")
    final = fm.make_final(session, 0, "R-12345")
    fm.delete_output(session, final.file)
    assert recycled == [(fm.folder(session) / final.file).resolve()]


def test_deleting_an_application_recycles_the_folder_under_its_own_name(env, session, recycled):
    folder = env.applications_abs / session.folder
    with TestClient(app) as client:
        assert client.delete(f"/api/sessions/{session.folder}").json() == {"warning": None}
    assert recycled == [folder.resolve()]  # not the hidden .htp-delete-* staging name
    assert not folder.exists()


def test_recycle_failure_is_an_error_not_a_silent_keep(tmp_path, monkeypatch):
    monkeypatch.delenv("HTP_NO_RECYCLE", raising=False)
    monkeypatch.setattr(trash.sys, "platform", "win32")
    monkeypatch.setattr(trash, "_recycle", lambda path: None)  # shell reported success, file still there
    f = tmp_path / "kept.txt"
    f.write_text("x")
    with pytest.raises(trash.RecycleError):
        trash.discard(f)


def test_no_recycle_env_deletes_permanently(tmp_path, monkeypatch):
    monkeypatch.setattr(trash, "_recycle", lambda path: pytest.fail("must not use the Recycle Bin"))
    f = tmp_path / "gone.txt"
    f.write_text("x")
    trash.discard(f)
    trash.discard(f)  # already gone: no error
    assert not f.exists()
