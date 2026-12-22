"""scripts.maint.bulk_edit: what it lets through, what it stops, and that the real data is safe either way."""
from __future__ import annotations

import json
import os
import re
import zipfile
from pathlib import Path

import pytest
from openpyxl import load_workbook
from openpyxl.styles import Font

from backend.excel.tracker import BACKUP_DIR
from scripts.maint import bulk_edit, check_excel

FILL = """
import sys
from backend.config import settings
from backend.excel.tracker import Tracker
from backend.sessions.store import SessionStore

cfg = settings()
store, tracker = SessionStore(cfg.applications_abs), Tracker(cfg.tracker_abs, cfg.backups_keep)
for s in store.list_sessions():
    values = {VALUES}
    if "--apply" in sys.argv:
        tracker.write_row(s.folder, values, force_columns=set(values),
                          session_update=lambda r, f=s.folder: store.update_with_workbook(f, f, r.written))
"""


@pytest.fixture(autouse=True)
def no_outside_help(monkeypatch):
    monkeypatch.setattr(bulk_edit, "check_excel", lambda path: [])
    monkeypatch.setattr(bulk_edit, "app_running", lambda: False)


@pytest.fixture
def script(tmp_path):
    def write(body: str) -> str:
        path = tmp_path / "fill_dates.py"
        path.write_text(body, encoding="utf-8")
        return str(path)
    return write


def fill(values: str) -> str:
    return FILL.replace("{VALUES}", values)


def cell(cfg, column: str):
    ws = load_workbook(cfg.tracker_abs).active
    return next(ws.cell(2, c.column).value for c in ws[1] if c.value == column)


def test_rehearsal_reports_the_change_and_leaves_the_real_data_alone(env, session, script, capsys):
    before = bulk_edit.snapshot(env)
    body = fill('{"Requisition_ID": "R-9"}')
    assert bulk_edit.main(["--allow", "Requisition_ID", "--", script(body), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "expected    column Requisition_ID: 1" in out and "Rehearsal passed" in out
    assert "UNEXPECTED" not in out and "second time" not in out
    assert bulk_edit.snapshot(env) == before


def test_a_change_nobody_allowed_stops_the_real_run(env, session, script, capsys):
    before = bulk_edit.snapshot(env)
    body = fill('{"Requisition_ID": "R-9", "Outcome": "Rejected"}')
    assert bulk_edit.main(["--allow", "Requisition_ID", "--real", "--", script(body), "--apply"]) == 1
    out = capsys.readouterr().out
    assert "UNEXPECTED  column Outcome: 1" in out and f"{session.folder}: Pending -> Rejected" in out
    assert bulk_edit.snapshot(env) == before
    assert not list((env.applications_abs / BACKUP_DIR).glob("pre-*"))


def test_real_run_backs_up_once_and_matches_the_rehearsal(env, session, script, capsys):
    before = bulk_edit.snapshot(env)
    rolling = bulk_edit.rolling_backups(env)
    body = fill('{"Requisition_ID": "R-9"}')
    assert bulk_edit.main(["--allow", "Requisition_ID", "--real", "--", script(body), "--apply"]) == 0
    assert "the same 2 change(s) as in the rehearsal" in capsys.readouterr().out  # the cell and its session.json copy
    assert cell(env, "Requisition_ID") == "R-9"
    backup, = (env.applications_abs / BACKUP_DIR).glob("pre-fill_dates_*")
    assert (backup / env.tracker_abs.name).read_bytes() == before.tracker
    assert (backup / "sessions" / session.folder / "session.json").read_bytes() == before.sessions[session.folder]
    assert bulk_edit.rolling_backups(env) == rolling


def test_real_run_that_differs_from_the_rehearsal_fails_and_keeps_every_backup(env, session, script, tmp_path, capsys):
    rolling = bulk_edit.rolling_backups(env)
    count = tmp_path / "runs"
    body = f"from pathlib import Path\nruns = Path(r'{count}')\nruns.open('a').write('x')\n" + fill(
        '{"Requisition_ID": "R-9"} if len(runs.read_text()) < 3 else {"Requisition_ID": "R-9", "Organization": "Oops"}')
    assert bulk_edit.main(["--allow", "Requisition_ID", "--real", "--", script(body), "--apply"]) == 1
    out = capsys.readouterr().out
    assert "FAILED on the real data" in out and "UNEXPECTED  column Organization: 1" in out and "pre-fill_dates_" in out
    assert len(bulk_edit.rolling_backups(env)) == len(rolling) + 1


@pytest.mark.parametrize("body, message", [
    ("raise SystemExit('no such column')", "The script failed on the copy"),
    ("from pathlib import Path\nPath(r'{TRACKER}').touch(); Path(r'{SESSION}').write_text('{}')", "STOP: the real data changed"),
])
def test_scripts_that_fail_or_miss_the_copy(env, session, script, capsys, body, message):
    real = env.applications_abs / session.folder / "session.json"
    body = body.replace("{TRACKER}", str(env.tracker_abs)).replace("{SESSION}", str(real))
    assert bulk_edit.main(["--real", "--", script(body)]) == 1
    assert message in capsys.readouterr().out


def test_real_needs_the_app_closed(env, session, script, monkeypatch, capsys):
    monkeypatch.setattr(bulk_edit, "app_running", lambda: True)
    assert bulk_edit.main(["--real", "--", script("raise SystemExit(9)")]) == 1
    assert "The app is running" in capsys.readouterr().out


def tracker_changes(cfg, edit) -> set[tuple[str, str]]:
    before = cfg.tracker_abs.read_bytes()
    wb = load_workbook(cfg.tracker_abs)
    edit(wb.active)
    path = cfg.tracker_abs.with_name("edited.xlsx")
    wb.save(path)
    return {(c.kind, c.what) for c in bulk_edit.compare_trackers(before, path.read_bytes())}


def test_tracker_comparison_sees_more_than_values(env, session):
    assert tracker_changes(env, lambda ws: None) == set()  # saving again is not a change
    assert tracker_changes(env, lambda ws: setattr(ws["B2"], "font", Font(bold=True))) == {("column", "Organization")}
    assert tracker_changes(env, lambda ws: setattr(ws["B2"], "hyperlink", "https://x.example")) >= {("column", "Organization")}
    assert tracker_changes(env, lambda ws: setattr(ws, "freeze_panes", "A2")) == {("workbook", "frozen panes")}
    dropdowns = tracker_changes(env, lambda ws: ws.data_validations.dataValidation.clear())
    assert ("column", "Outcome") in dropdowns and all(kind == "column" for kind, _ in dropdowns)
    renamed = tracker_changes(env, lambda ws: setattr(ws["B1"], "value", "Org"))
    assert {("column", "Organization"), ("column", "Org"), ("workbook", "table column list")} <= renamed


def test_session_comparison_ignores_defaults_a_save_writes_out(env, session):
    raw = (env.applications_abs / session.folder / "session.json").read_bytes()
    old = json.loads(raw)
    del old["pay_bands"], old["pay_line"]
    old["review"]["written_at"] = "2020-01-01T00:00:00Z"
    older = json.dumps(old).encode()
    assert list(bulk_edit.compare_sessions({"a": older}, {"a": raw})) == []
    old["notes"] = "changed"
    change, = bulk_edit.compare_sessions({"a": raw}, {"a": json.dumps(old).encode()})
    assert (change.what, change.after) == ("notes", "changed")


@pytest.mark.skipif(not os.environ.get("HTP_TEST_EXCEL"), reason="starts Excel; set HTP_TEST_EXCEL=1")
def test_excel_check_tells_a_good_tracker_from_a_damaged_one(env, session):
    assert check_excel.check(env.tracker_abs) == []
    broken = env.tracker_abs.with_name("broken.xlsx")
    with zipfile.ZipFile(env.tracker_abs) as src, zipfile.ZipFile(broken, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name.startswith("xl/tables/"):  # one column fewer than the header row: openpyxl does not mind
                data = re.sub(rb'<tableColumn [^>]*name="Posted_Date"[^>]*/>', b"", data)
            dst.writestr(name, data)
    load_workbook(broken)
    problem, = check_excel.check(broken)
    assert "does not open" in problem
