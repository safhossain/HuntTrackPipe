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


def test_a_tracker_error_ends_a_script_with_its_message(env, tmp_path):
    """Excel has the tracker open: every script says so, without a traceback and without writing."""
    before = env.tracker_abs.read_bytes()
    env.tracker_abs.with_name(f"~${env.tracker_abs.name}").write_text("", encoding="utf-8")
    config = tmp_path / "script.config.json"
    config.write_text(env.model_dump_json(), encoding="utf-8")
    out = subprocess.run(
        [sys.executable, "-m", "scripts.one_time.standardize_locations", "--apply"],
        cwd=REPO, env={**os.environ, "HTP_CONFIG": str(config)}, capture_output=True, text=True, timeout=60,
    )
    assert out.returncode == 1
    assert "Stopped: " in out.stderr and "Excel" in out.stderr and "Traceback" not in out.stderr
    assert env.tracker_abs.read_bytes() == before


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


# -- scripts.one_time.migrate_compensation -----------------------------------------------


def test_migrate_compensation_adds_columns_fills_them_and_applies_fixes(env, capsys, tmp_path):
    import json

    from backend.excel.tracker import BACKUP_DIR, Tracker
    from backend.sessions.store import SessionStore
    from scripts.one_time import migrate_compensation
    from tests.conftest import PRE_COMPENSATION_HEADERS, make_tracker

    make_tracker(env.tracker_abs, PRE_COMPENSATION_HEADERS)  # the layout before this migration
    tracker, store = Tracker(env.tracker_abs), SessionStore(env.applications_abs)
    posted, estimated, wrong = (_application(env, org, "Pending") for org in ("Alpha", "Beta", "Gamma"))
    tracker.write_row(estimated.folder, {"Compensation": "$70,001 to 80,000"}, force_columns={"Compensation"})
    store.update(estimated.folder, lambda s: setattr(s.review, "compensation_estimated", True))
    fixes = tmp_path / "fixes.json"
    fixes.write_text(json.dumps({wrong.folder: {"reason": "pasted from another row", "Compensation": None}}))

    assert migrate_compensation.main(["--fixes", str(fixes)]) == 0
    out = capsys.readouterr().out
    assert "columns to add: ['Comp_Min', 'Comp_Max', 'Comp_Currency', 'Comp_Period', 'Comp_Source']" in out
    assert "Would write 3 row(s); 1 fix(es)." in out
    assert f"{estimated.folder}: Currency not stated." in out.split("Check by hand")[1]
    assert tracker.headers() == PRE_COMPENSATION_HEADERS  # preview wrote nothing

    assert migrate_compensation.main(["--fixes", str(fixes), "--apply"]) == 0
    assert "pre-migrate_compensation_" in capsys.readouterr().out
    assert any((env.tracker_abs.parent / BACKUP_DIR).glob("pre-migrate_compensation_*.xlsx"))
    row = tracker.read_row(posted.folder)
    assert (row["Comp_Min"], row["Comp_Max"], row["Comp_Currency"], row["Comp_Period"], row["Comp_Source"]) == (
        140000, 160000, "CAD", "Year", "Posted")
    row = tracker.read_row(estimated.folder)
    assert (row["Comp_Min"], row["Comp_Max"], row["Comp_Currency"], row["Comp_Source"]) == (70001, 80000, None, "Estimated")
    session = store.load(estimated.folder)
    assert session.review.compensation_estimated is False and session.review.values["Comp_Source"] == "Estimated"
    row = tracker.read_row(wrong.folder)
    assert row["Compensation"] is None and all(row[c] is None for c in ("Comp_Min", "Comp_Source"))

    tracker.write_row(posted.folder, {"Comp_Max": 150000}, force_columns={"Comp_Max"})  # a later hand edit
    assert migrate_compensation.main(["--apply"]) == 0
    assert "Writing 0 row(s)" in capsys.readouterr().out
    assert tracker.read_row(posted.folder)["Comp_Max"] == 150000


# -- scripts.one_time.standardize_locations -----------------------------------------------


def test_standardize_locations_adds_columns_rewrites_cells_and_applies_fixes(env, capsys, tmp_path):
    import json

    from backend.excel.tracker import BACKUP_DIR, Tracker
    from backend.sessions.store import SessionStore
    from scripts.one_time import standardize_locations
    from tests.conftest import PRE_LOCATION_HEADERS, make_tracker

    make_tracker(env.tracker_abs, PRE_LOCATION_HEADERS)  # the layout before this migration
    tracker, store = Tracker(env.tracker_abs), SessionStore(env.applications_abs)
    multi, remote, plain, done = (_application(env, org, "Pending") for org in ("Alpha", "Beta", "Gamma", "Delta"))
    cells = {
        multi.folder: ("United States/Canada", "Toronto, ON or Vancouver, BC"),
        remote.folder: ("Canada", "Winnipeg"),
        plain.folder: ("Canada", "Thornhill"),
    }
    for folder, (country, city) in cells.items():
        tracker.write_row(folder, {"Location_Country": country, "Location_City": city},
                          force_columns={"Location_Country", "Location_City"})
    fixes = tmp_path / "fixes.json"
    fixes.write_text(json.dumps({
        remote.folder: {"reason": "remote, Manitoba only", "Location_Region": "Manitoba", "Location_City": None,
                        "Location_Raw": "Winnipeg, Manitoba (Remote)"},
        plain.folder: {"Location_City": "Markham"},
        done.folder: {"Location_Raw": None},  # nothing to do
    }))

    assert standardize_locations.main(["--fixes", str(fixes)]) == 0
    out = capsys.readouterr().out
    assert "columns to add: ['Location_Region', 'Location_Raw']" in out
    assert "Would write 3 row(s); 3 fix(es)." in out
    assert "Location_City: 'Toronto, ON or Vancouver, BC' -> 'Toronto; Vancouver'" in out
    assert tracker.headers() == PRE_LOCATION_HEADERS  # preview wrote nothing

    assert standardize_locations.main(["--fixes", str(fixes), "--apply"]) == 0
    assert "pre-standardize_locations_" in capsys.readouterr().out
    assert any((env.tracker_abs.parent / BACKUP_DIR).glob("pre-standardize_locations_*.xlsx"))
    cols = ("Location_Country", "Location_Region", "Location_City", "Location_Raw")
    row = tracker.read_row(multi.folder)
    assert tuple(row[c] for c in cols) == ("United States; Canada", "ON; BC", "Toronto; Vancouver", None)
    row = tracker.read_row(remote.folder)
    assert tuple(row[c] for c in cols) == ("Canada", "MB", None, "Winnipeg, Manitoba (Remote)")
    assert store.load(remote.folder).review.values["Location_Region"] == "MB"
    assert tracker.read_row(plain.folder)["Location_City"] == "Markham"

    tracker.write_row(multi.folder, {"Location_Raw": "typed later"}, force_columns={"Location_Raw"})
    assert standardize_locations.main(["--fixes", str(fixes), "--apply"]) == 0
    assert "Writing 0 row(s)" in capsys.readouterr().out  # re-running is a no-op and keeps later edits
    assert tracker.read_row(multi.folder)["Location_Raw"] == "typed later"


# -- scripts.maint.export_rows ------------------------------------------------------------


def test_export_rows_is_read_only_and_reports_excel_session_drift(env, capsys, tmp_path):
    import json

    from backend.excel.tracker import Tracker
    from scripts.maint import export_rows

    a, b = _application(env, "Alpha", "Pending"), _application(env, "Beta", "Pending")
    (env.applications_abs / "old").mkdir()  # not an application: skipped
    before = env.tracker_abs.read_bytes()

    out = tmp_path / "rows.json"
    assert export_rows.main(["--column", "Organization", "--column", "Comp_Min", "--posting", "--out", str(out)]) == 0
    items = {i["folder"]: i for i in json.loads(out.read_text(encoding="utf-8"))}
    assert set(items) == {a.folder, b.folder}
    assert items[a.folder]["tracker"] == {"Organization": "Alpha", "Comp_Min": None}
    assert items[a.folder]["session"] == {"Organization": "Alpha"}  # Comp_Min was never recorded
    assert "Alpha" in items[a.folder]["posting"]

    Tracker(env.tracker_abs).write_row(b.folder, {"Organization": "Beta Ltd"}, force_columns={"Organization"})
    capsys.readouterr()
    assert export_rows.main(["--diff"]) == 0
    assert capsys.readouterr().out.strip() == f"{b.folder}: Organization: tracker='Beta Ltd' session='Beta'"
    assert env.tracker_abs.read_bytes() != before  # changed only by the write above, never by the script


# -- evals.compensation.run_eval -----------------------------------------------------------


def test_compensation_eval_scores_against_the_tracker_and_writes_nothing(env, capsys, tmp_path, monkeypatch):
    from backend.excel.tracker import Tracker
    from backend.llm.schema_builder import build_schema
    from backend.sessions.models import LLMRecord
    from evals.compensation import run_eval
    from scripts.dev.fake_providers import llm_output

    def fake_run_llm(posting, derived, cfg):
        schema = build_schema(derived, cfg.candidate_location)
        assert "based in Toronto" in schema["properties"]["comp_min"]["description"]
        out = llm_output(f"<job_posting>\n{posting}\n</job_posting>", schema)
        out["compensation"] = "CAD 140,000-160,000 / year"  # the fake's own regex misses this posting's wording
        out.update(comp_min=140000, comp_max=160000, comp_currency="CAD", comp_period="Year")
        return LLMRecord(model="fake", output=out, usage={"input_tokens": 10, "output_tokens": 2})

    monkeypatch.setattr(run_eval, "run_llm", fake_run_llm)
    right, wrong = _application(env, "Alpha", "Pending"), _application(env, "Beta", "Pending")
    tracker = Tracker(env.tracker_abs)
    tracker.write_row(right.folder, {"Comp_Min": 140000, "Comp_Max": 160000, "Comp_Currency": "CAD", "Comp_Period": "Year"})
    tracker.write_row(wrong.folder, {"Comp_Min": 1, "Comp_Max": 2, "Comp_Currency": "CAD", "Comp_Period": "Year"})
    before = env.tracker_abs.read_bytes()
    folders = tmp_path / "folders.txt"
    folders.write_text(f"{right.folder}\n{wrong.folder}\nnot-a-folder\n", encoding="utf-8")
    out = tmp_path / "result.json"

    command = ["--folders", str(folders), "--location", "Toronto, ON, Canada", "--out", str(out)]
    assert run_eval.main(command) == 0  # real calls cost money: without --call it only counts them
    assert "makes 2 real, paid extraction call(s)" in capsys.readouterr().out and not out.exists()
    assert run_eval.main([*command, "--call"]) == 0
    text = capsys.readouterr().out
    assert "all four pay columns right: model 1/2, parser alone 1/2" in text
    assert "rejected by the number check: 0; tokens 20 in / 4 out" in text
    assert env.tracker_abs.read_bytes() == before


# -- scripts.one_time.backfill_pay_bands ------------------------------------------------------


def test_backfill_pay_bands_reads_the_text_into_sessions_and_never_writes_excel(env, capsys):
    from backend.excel.tracker import Tracker
    from backend.sessions.models import PayBand
    from backend.sessions.store import SessionStore
    from scripts.one_time import backfill_pay_bands

    tracker, store = Tracker(env.tracker_abs), SessionStore(env.applications_abs)
    multi, kept, none = (_application(env, org, "Pending") for org in ("Alpha", "Beta", "Gamma"))
    tracker.write_row(multi.folder, {
        "Compensation": "$1,000 - $2,000 USD (US); $30,000 - $40,000 CAD (Canada)", "Comp_Min": 30000, "Comp_Max": 45000,
    }, force_columns={"Compensation"})
    store.update(kept.folder, lambda s: setattr(s, "pay_bands", [PayBand(label="mine", min=1, max=2)]))
    tracker.write_row(none.folder, {"Compensation": None}, force_columns={"Compensation"})
    before = env.tracker_abs.read_bytes()

    assert backfill_pay_bands.main([]) == 0
    out = capsys.readouterr().out
    assert f"{multi.folder}: 2 band(s): US 1000-2000 USD/?; Canada 30000-40000 CAD/Year" in out
    assert "Would save bands for 1 application(s)." in out  # kept has bands, none has no pay
    assert f"  {multi.folder}: Comp_Max" in out  # 45000 is no band's max; 30000 is a band's min
    assert store.load(multi.folder).pay_bands == []

    assert backfill_pay_bands.main(["--apply"]) == 0
    assert [b.label for b in store.load(multi.folder).pay_bands] == ["US", "Canada"]
    assert store.load(kept.folder).pay_bands[0].label == "mine"
    assert env.tracker_abs.read_bytes() == before
    assert backfill_pay_bands.main([]) == 0
    assert "Would save bands for 0 application(s)." in capsys.readouterr().out
