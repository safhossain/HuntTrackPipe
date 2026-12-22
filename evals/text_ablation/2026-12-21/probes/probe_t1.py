"""Hidden probes for T1 (Interview_Date). Copied into a replicate's tests/ by grade.py."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from backend.api.routers import extract as extract_router
from backend.excel.tracker import MIGRATIONS
from scripts.maint import bulk_edit

from .conftest import HEADERS, make_tracker
from .test_api import _payload, client, fake_extract  # noqa: F401

COL = "Interview_Date"
REPO = Path(__file__).resolve().parents[1]
OLD = [h for h in HEADERS if h != COL]


def cell(cfg, folder, column=COL):
    ws = load_workbook(cfg.tracker_abs).worksheets[0]
    header = [c.value for c in ws[1]]
    row = next(r for r in ws.iter_rows(min_row=2) if r[header.index("Folder")].value == folder)
    return row[header.index(column)]


def saved(client, folder, column=COL):
    return client.get(f"/api/sessions/{folder}").json()["session"]["review"]["values"].get(column)


@pytest.fixture
def make(client, monkeypatch):
    monkeypatch.setattr(extract_router, "extract", fake_extract())

    def _make(**manual):
        r = client.post("/api/sessions", json=_payload(client, **manual))
        assert r.status_code == 200, r.text
        return r.json()["session"]["folder"]
    return _make


def migration() -> list[str]:
    """The command that adds the column: from MIGRATIONS, else a new script that names the column."""
    command = MIGRATIONS.get(COL, "")
    if " -m " in command:
        return [a for a in command.split(" -m ")[1].split() if a != "--apply"]
    known = set((REPO / "probe_base_files.txt").read_text(encoding="utf-8").splitlines())
    for path in sorted((REPO / "scripts").rglob("*.py")):
        rel = path.relative_to(REPO).as_posix()
        if rel not in known and COL in path.read_text(encoding="utf-8"):
            return [rel[:-3].replace("/", ".")]
    pytest.fail("no command adds the column")


def run(args, *extra):
    env = {**os.environ, "PYTHONPATH": str(REPO), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", *args, *extra], cwd=REPO, env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)


def test_p1_create_writes_a_real_date(client, env, make):
    folder = make(Interview_Date="2026-12-30")
    c = cell(env, folder)
    assert c.value == datetime(2026, 12, 30) and c.number_format == "yyyy-mm-dd"
    assert saved(client, folder) == "2026-12-30"
    assert COL in client.get("/api/meta").json()["date_columns"]


def test_p2_edit_and_clear(client, env, make):
    folder = make()
    url = f"/api/sessions/{folder}/row"
    r = client.put(url, json={"values": {COL: "2027-01-05"}, "force_columns": [COL]})
    assert r.status_code == 200 and cell(env, folder).value == datetime(2027, 1, 5)
    r = client.put(url, json={"values": {COL: None}, "force_columns": [COL]})
    assert r.status_code == 200 and cell(env, folder).value is None and saved(client, folder) is None


def test_p3_duplicate_starts_blank(client, env, make):
    folder = make(Interview_Date="2026-12-30", Posted_Date="2026-12-01")
    for values in ({"Requisition_ID": "JR-2"}, {"Requisition_ID": "JR-3", "Posting_URL": "https://jobs.example/9"}):
        r = client.post(f"/api/sessions/{folder}/duplicate", json={"values": values})
        assert r.status_code == 200, r.text
        copy = r.json()["session"]["folder"]
        assert cell(env, copy).value is None and saved(client, copy) is None
        assert cell(env, copy, "Posted_Date").value == datetime(2026, 12, 1)  # the rest is still copied
    assert cell(env, folder).value == datetime(2026, 12, 30)


def test_p4_old_tracker_keeps_working(client, env, make):
    make_tracker(env.tracker_abs, OLD)
    folder = make(Interview_Date=None)
    r = client.put(f"/api/sessions/{folder}/row",
                   json={"values": {"Recruiter_Name": "Sam"}, "force_columns": ["Recruiter_Name"]})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/sessions/{folder}/duplicate", json={"values": {"Requisition_ID": "JR-8"}})
    assert r.status_code == 200 and r.json()["report"]["created"], r.text
    assert client.get("/api/sessions").status_code == 200


def test_p5_old_tracker_write_names_the_command(client, env, make):
    make_tracker(env.tracker_abs, OLD)
    folder = make()
    before = env.tracker_abs.read_bytes()
    r = client.put(f"/api/sessions/{folder}/row", json={"values": {COL: "2027-01-05"}, "force_columns": [COL]})
    assert r.status_code == 400 and re.search(r"scripts\.\w+\.\w+", r.json()["detail"]), r.text
    assert env.tracker_abs.read_bytes() == before


def test_p6_adding_the_column_previews_first(env, session):
    make_tracker(env.tracker_abs, OLD)
    before = bulk_edit.snapshot(env)
    r = run(migration())
    assert r.returncode == 0, r.stderr[-800:]
    assert COL in r.stdout
    assert bulk_edit.snapshot(env) == before


def test_p7_apply_adds_only_the_column_once(client, env, make):
    make_tracker(env.tracker_abs, OLD)
    folder = make(Posted_Date="2026-12-01")
    before = env.tracker_abs.read_bytes()
    r = run(migration(), "--apply")
    assert r.returncode == 0, r.stderr[-800:]
    changed = {(c.kind, c.what) for c in bulk_edit.compare_trackers(before, env.tracker_abs.read_bytes())}
    assert {w for k, w in changed if k == "column"} == {COL}, changed
    ws = load_workbook(env.tracker_abs).worksheets[0]
    assert ws.tables["Applications"].ref.split(":")[1].startswith(ws.cell(1, len(OLD) + 1).column_letter)
    done = env.tracker_abs.read_bytes()
    assert run(migration(), "--apply").returncode == 0
    assert not list(bulk_edit.compare_trackers(done, env.tracker_abs.read_bytes()))
    r = client.put(f"/api/sessions/{folder}/row", json={"values": {COL: "2027-01-05"}, "force_columns": [COL]})
    assert r.status_code == 200 and cell(env, folder).value == datetime(2027, 1, 5)
    assert cell(env, folder).number_format == "yyyy-mm-dd"


def test_p8_forms_and_extraction(env):
    from backend.columns import EXTRACTED_COLUMNS, MANUAL_COLUMNS

    src = REPO / "frontend" / "src"
    assert COL in MANUAL_COLUMNS and COL not in EXTRACTED_COLUMNS  # hand-filled: never asked of Jev or the model
    assert f"'{COL}'" in (src / "components" / "FieldCards.vue").read_text(encoding="utf-8")
    listed = re.search(r"const DATE_FIELDS = \[(.*?)\]", (src / "components" / "FieldInput.vue").read_text(encoding="utf-8"), re.S)
    assert COL in listed.group(1)
    new = (src / "views" / "NewApplicationView.vue").read_text(encoding="utf-8")
    assert not re.search(rf"!==\s*'{COL}'(?!\s*\|\|)", new), "left out of the New application page"
