"""Hidden probes for task T1 (bulk status). Copied into tests/ at grading time only.
Each test is one rubric line; its name starts with the line id."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.excel.tracker import Tracker
from backend.main import app
from backend.pipeline import create_application

from .conftest import POSTING, sample_extraction

URL = "/api/sessions/bulk-status"


@pytest.fixture
def client(env):
    with TestClient(app) as c:
        yield c


def _make(env, req: str, *, status="Not Applied", outcome="Pending", applied=None) -> str:
    manual = {"Application_Status": status, "Outcome": outcome}
    if applied is not None:
        manual["Applied_Date"] = applied
    s, _ = create_application(
        env, posting_text=f"{POSTING}\n{req}", posting_url=None,
        extraction=sample_extraction(Requisition_ID=req), manual=manual,
        date_created=date(2026, 10, 11), allow_duplicate=True,
    )
    return s.folder


def _status(env, folder):
    return (Tracker(env.tracker_abs).read_row(folder) or {}).get("Application_Status")


def test_p1_happy_path_overwrites_and_reports(client, env):
    a, b = _make(env, "R-1", status="Applied"), _make(env, "R-2")
    r = client.post(URL, json={"folders": [a, b], "status": "Recruiter-Screening"})
    assert r.status_code == 200, r.text
    assert set(r.json()["updated"]) == {a, b}
    assert _status(env, a) == _status(env, b) == "Recruiter-Screening"


def test_p2_single_workbook_save(client, env, monkeypatch):
    a, b, c = _make(env, "R-1"), _make(env, "R-2"), _make(env, "R-3")
    calls = []
    original = Tracker._save

    def counting(self, wb):
        calls.append(1)
        return original(self, wb)

    monkeypatch.setattr(Tracker, "_save", counting)
    r = client.post(URL, json={"folders": [a, b, c], "status": "Applied"})
    assert r.status_code == 200, r.text
    assert len(calls) == 1, f"{len(calls)} saves"


def test_p3_unknown_folder_404_changes_nothing(client, env):
    a, b = _make(env, "R-1"), _make(env, "R-2")
    assert client.post(URL, json={"folders": [b], "status": "Applied"}).status_code == 200  # the route exists
    r = client.post(URL, json={"folders": [a, "no-such-folder"], "status": "Applied"})
    assert r.status_code == 404, r.text
    assert _status(env, a) == "Not Applied"


def test_p4_status_validation(client, env):
    a = _make(env, "R-1")
    assert client.post(URL, json={"folders": [a], "status": "Bogus"}).status_code == 400
    assert _status(env, a) == "Not Applied"
    assert client.post(URL, json={"folders": [], "status": "Applied"}).status_code in (400, 422)
    added = client.post("/api/meta/options/Application_Status", json={"value": "Onsite Visit"})
    assert added.status_code == 200, added.text
    r = client.post(URL, json={"folders": [a], "status": "Onsite Visit"})
    assert r.status_code == 200, r.text
    assert _status(env, a) == "Onsite Visit"


def test_p5_locked_423_changes_nothing(client, env):
    a = _make(env, "R-1")
    owner = env.tracker_abs.with_name(f"~${env.tracker_abs.name}")
    owner.write_text("", encoding="utf-8")
    try:
        r = client.post(URL, json={"folders": [a], "status": "Applied"})
        assert r.status_code == 423, r.text
    finally:
        owner.unlink()
    assert _status(env, a) == "Not Applied"


def test_p6_ghosted_rule_applies(client, env):
    a = _make(env, "R-1", applied=date.today() - timedelta(days=30))
    r = client.post(URL, json={"folders": [a], "status": "Applied"})
    assert r.status_code == 200, r.text
    row = Tracker(env.tracker_abs).read_row(a)
    assert row["Application_Status"] == "Applied" and row["Outcome"] == "Ghosted"


def test_p7_session_review_records_the_write(client, env):
    a = _make(env, "R-1")
    assert client.post(URL, json={"folders": [a], "status": "Final Round"}).status_code == 200
    saved = json.loads((env.applications_abs / a / "session.json").read_text(encoding="utf-8"))
    assert saved["review"]["values"].get("Application_Status") == "Final Round"
