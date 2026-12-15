"""Repo helper scripts: ``scripts/py.mjs`` (``npm run py``) and the maintenance scripts."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_py_mjs_runs_a_script_outside_the_repo(tmp_path):
    script = tmp_path / "outside.py"
    script.write_text("import backend, sys\nprint('imported', backend.__name__)\n", encoding="utf-8")
    env = {**os.environ, "HTP_PYTHON": sys.executable}
    env.pop("PYTHONPATH", None)
    out = subprocess.run(
        ["node", str(REPO / "scripts" / "py.mjs"), str(script)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60,
    )
    assert out.returncode == 0, out.stderr
    assert "imported backend" in out.stdout


# -- scripts.maint.purge_inputs ------------------------------------------------------


def _application(env, org: str, outcome: str):
    from datetime import date

    from backend.pipeline import create_application
    from tests.conftest import POSTING, sample_extraction

    s, _ = create_application(
        env, posting_text=POSTING.replace("Acme Corp", org), posting_url=None,
        extraction=sample_extraction(Organization=org, Requisition_ID=f"R-{org}"),
        manual={"Outcome": outcome}, date_created=date(2026, 10, 11), allow_duplicate=True,
    )
    return s


def test_purge_inputs_previews_then_deletes_only_the_matching_outcome(env, capsys):
    from backend.files.manager import FileManager
    from backend.sessions.store import SessionStore
    from scripts.maint import purge_inputs

    fm, store = FileManager(env), SessionStore(env.applications_abs)
    ghosted, pending = _application(env, "Ghosty", "Ghosted"), _application(env, "Waiting", "Pending")
    for s in (ghosted, pending):
        fm.add_input_bytes(s, "resume.txt", b"resume")
        fm.add_input_bytes(s, "letter.txt", b"letter")
        fm.make_final(s, 0, "X")
        store.update(s.folder, lambda d, f=s.files: setattr(d, "files", f))
    g_dir = fm.folder(ghosted)
    (g_dir / "dropped-in-explorer.pdf").write_bytes(b"not listed by the app")
    final = ghosted.files.finals[0].file

    assert purge_inputs.main(["--outcome", "Ghosted"]) == 0
    assert "Would delete 2 input file(s) across 1 application(s)" in capsys.readouterr().out
    assert len(store.load(ghosted.folder).files.inputs) == 2  # preview changed nothing

    assert purge_inputs.main(["--outcome", "Ghosted", "--apply"]) == 0
    assert "Deleting 2 input file(s) across 1 application(s)" in capsys.readouterr().out
    after = store.load(ghosted.folder)
    assert after.files.inputs == [] and [f.file for f in after.files.finals] == [final]
    assert sorted(p.name for p in g_dir.iterdir() if p.is_file()) == sorted(
        ["session.json", "posting.txt", final, "dropped-in-explorer.pdf"])
    assert len(store.load(pending.folder).files.inputs) == 2  # other outcomes untouched

    assert purge_inputs.main(["--outcome", "Ghosted"]) == 0
    assert "Would delete 0 input file(s) across 0 application(s)" in capsys.readouterr().out
