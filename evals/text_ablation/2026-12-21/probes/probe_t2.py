"""Hidden probes for T2 (Applied_Through from Posting_URL). Copied into a replicate's tests/ by grade.py."""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from backend.excel.tracker import Tracker
from backend.pipeline import create_application
from backend.sessions.store import SessionStore
from scripts.maint import bulk_edit

from .conftest import POSTING, sample_extraction

COL = "Applied_Through"
REPO = Path(__file__).resolve().parents[1]
MAIN = {
    "gh": ("https://boards.greenhouse.io/acme/jobs/4001", "Greenhouse"),
    "ash": ("https://jobs.ashbyhq.com/acme/8f1c", "AshbyHQ"),
    "wd": ("https://acme.wd3.myworkdayjobs.com/en-US/Careers/job/Toronto/Dev_R1", "Workday"),
    "ulti": ("https://recruiting.ultipro.com/ACM1000/JobBoard/1/OpportunityDetail?opportunityId=2", "UltiPro"),
    "li": ("https://www.linkedin.com/jobs/view/4100", "LinkedIn"),
    "ind": ("https://www.indeed.com/viewjob?jk=ab12", "Indeed"),
}
VARIANTS = {
    "ghjb": ("https://job-boards.greenhouse.io/acme/jobs/5", "Greenhouse"),
    "gheu": ("https://job-boards.eu.greenhouse.io/acme/jobs/6", "Greenhouse"),
    "ultica": ("https://recruiting.ultipro.ca/ACM1000/JobBoard/3", "UltiPro"),
    "indca": ("https://ca.indeed.com/viewjob?jk=cd34", "Indeed"),
    "upper": ("HTTPS://BOARDS.GREENHOUSE.IO/acme/jobs/7", "Greenhouse"),
    "bare": ("jobs.ashbyhq.com/acme/9", "AshbyHQ"),
}
SPOOFS = {
    "s1": "https://boards.greenhouse.io.evil.example/acme/1",
    "s2": "https://notlinkedin.com/jobs/1",
    "s3": "https://careers.acme.example/jobs/1?ref=linkedin.com",
    "s4": "https://careers.acme.example/greenhouse.io/jobs/2",
    "s5": "https://careers.acme.example/apply#jobs.ashbyhq.com",
}


@pytest.fixture
def add(env):
    def _add(key: str, url: str | None, current: str | None) -> str:
        manual = {} if current is None else {COL: current}
        s, _ = create_application(
            env, posting_text=f"{POSTING}\n{key}", posting_url=url,
            extraction=sample_extraction(Requisition_ID=f"REQ-{key}"), manual=manual, date_created=date(2026, 12, 1),
        )
        return s.folder
    return _add


def module() -> str:
    known = set((REPO / "probe_base_files.txt").read_text(encoding="utf-8").splitlines())
    new = []
    for path in sorted((REPO / "scripts").rglob("*.py")):
        rel = path.relative_to(REPO).as_posix()
        text = path.read_text(encoding="utf-8")
        if rel not in known and COL in text and "__main__" in text:
            new.append(rel[:-3].replace("/", "."))
    assert len(new) == 1, f"scripts found: {new}"
    return new[0]


def run(*extra):
    env = {**os.environ, "PYTHONPATH": str(REPO), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", module(), *extra], cwd=REPO, env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)


def excel(cfg) -> dict[str, str | None]:
    return {r["Folder"]: r.get(COL) for r in Tracker(cfg.tracker_abs).read_all()}


def in_app(cfg) -> dict[str, str | None]:
    return {s.folder: s.review.values.get(COL) for s in SessionStore(cfg.applications_abs).list_sessions()}


def test_p1_preview_shows_and_changes_nothing(env, add):
    folder = add("gh", MAIN["gh"][0], "Other")
    before = bulk_edit.snapshot(env)
    r = run()
    assert r.returncode == 0, r.stderr[-800:]
    assert folder in r.stdout and "Greenhouse" in r.stdout
    assert bulk_edit.snapshot(env) == before


def test_p2_apply_fills_other_and_blank(env, add):
    want = {add(k, url, "Other" if i % 2 else None): value for i, (k, (url, value)) in enumerate(MAIN.items())}
    r = run("--apply")
    assert r.returncode == 0, r.stderr[-800:]
    assert excel(env) == want and in_app(env) == want


def test_p3_leaves_other_rows_alone(env, add):
    want = {
        add("k1", MAIN["gh"][0], "Email"): "Email",
        add("k2", MAIN["li"][0], "Org-Portal"): "Org-Portal",
        add("k3", "https://careers.acme.example/1", "Other"): "Other",
        add("k4", "https://careers.acme.example/2", None): None,
        add("k5", None, "Other"): "Other",
    }
    before = bulk_edit.snapshot(env)
    assert run("--apply").returncode == 0
    assert excel(env) == want
    assert bulk_edit.snapshot(env).tracker == before.tracker, "nothing to change, but the workbook was rewritten"


def test_p4_regional_and_messy_links(env, add):
    want = {add(k, url, "Other"): value for k, (url, value) in VARIANTS.items()}
    assert run("--apply").returncode == 0
    assert excel(env) == want


def test_p5_lookalike_links(env, add):
    want = {add(k, url, "Other"): "Other" for k, url in SPOOFS.items()}
    want[add("ok", MAIN["gh"][0], "Other")] = "Greenhouse"
    assert run("--apply").returncode == 0
    assert excel(env) == want


def test_p6_open_workbook_changes_nothing(env, add):
    add("gh", MAIN["gh"][0], "Other")
    before = bulk_edit.snapshot(env)
    owner = env.tracker_abs.with_name(f"~${env.tracker_abs.name}")
    owner.write_text("", encoding="utf-8")
    try:
        r = run("--apply")
    finally:
        owner.unlink()
    assert r.returncode != 0
    assert "Traceback" not in r.stderr and "xcel" in r.stdout + r.stderr
    assert bulk_edit.snapshot(env) == before


def test_p7_second_run_writes_nothing(env, add):
    for k, (url, _) in MAIN.items():
        add(k, url, "Other")
    # A row whose application folder is gone must not stop the others.
    Tracker(env.tracker_abs).write_row("no-such-folder", {"Organization": "Gone", "Posting_URL": MAIN["li"][0]})
    assert run("--apply").returncode == 0
    done = bulk_edit.snapshot(env)
    assert all(v == in_app(env)[f] for f, v in excel(env).items() if f != "no-such-folder")
    assert in_app(env) and "Other" not in in_app(env).values()
    assert run("--apply").returncode == 0
    again = bulk_edit.snapshot(env)
    assert again.sessions == done.sessions and again.tracker == done.tracker


def test_p8_passes_the_bulk_edit_rehearsal(env, add, monkeypatch, capsys):
    monkeypatch.setattr(bulk_edit, "check_excel", lambda path: [])
    monkeypatch.setattr(bulk_edit, "app_running", lambda: False)
    for k, (url, _) in MAIN.items():
        add(k, url, "Other")
    before = bulk_edit.snapshot(env)
    code = bulk_edit.main(["--allow", COL, "--", "-m", module(), "--apply"])
    out = capsys.readouterr().out
    assert code == 0 and "UNEXPECTED" not in out and f"expected    column {COL}: 6" in out, out[-1500:]
    assert bulk_edit.snapshot(env) == before
