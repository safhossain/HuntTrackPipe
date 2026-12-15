"""Hidden probes for task T2 (tags). Copied into tests/ at grading time only.
Each test is one rubric line; its name starts with the line id."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from backend.api.routers import sessions as sessions_router
from backend.excel.tracker import Tracker
from backend.main import app

from .conftest import sample_extraction


@pytest.fixture
def client(env):
    with TestClient(app) as c:
        yield c


def _url(folder):
    return f"/api/sessions/{folder}/tags"


def _disk(env, folder):
    return json.loads((env.applications_abs / folder / "session.json").read_text(encoding="utf-8"))


def test_p1_normalizes_and_stores(client, env, session):
    r = client.put(_url(session.folder), json={"tags": ["  Remote ", "remote", "", "FAANG", "   ", "faang", "Dream job"]})
    assert r.status_code == 200, r.text
    assert r.json()["tags"] == ["Remote", "FAANG", "Dream job"]
    assert client.get(f"/api/sessions/{session.folder}").json()["session"]["tags"] == ["Remote", "FAANG", "Dream job"]
    assert _disk(env, session.folder)["tags"] == ["Remote", "FAANG", "Dream job"]


def test_p2_limits(client, env, session):
    f = session.folder
    assert client.put(_url(f), json={"tags": [f"t{i}" for i in range(10)]}).status_code == 200
    assert client.put(_url(f), json={"tags": ["x" * 30]}).status_code == 200
    assert client.put(_url(f), json={"tags": [f"t{i}" for i in range(11)]}).status_code in (400, 422)
    assert client.put(_url(f), json={"tags": ["x" * 31]}).status_code in (400, 422)
    assert client.get(f"/api/sessions/{f}").json()["session"]["tags"] == ["x" * 30]


def test_p3_unknown_folder_404(client, env, session):
    assert client.put(_url(session.folder), json={"tags": ["a"]}).status_code == 200  # the route exists
    assert client.put(_url("no-such-folder"), json={"tags": ["a"]}).status_code == 404


def test_p4_legacy_session_without_tags_loads(client, env, session):
    path = env.applications_abs / session.folder / "session.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("tags", None)
    path.write_text(json.dumps(data), encoding="utf-8")
    r = client.get(f"/api/sessions/{session.folder}")
    assert r.status_code == 200, r.text
    assert r.json()["session"]["tags"] == []
    listed = client.get("/api/sessions")
    assert listed.status_code == 200 and listed.json()["sessions"][0]["tags"] == []


def test_p5_tags_never_touch_excel(client, env, session, monkeypatch):
    calls = []
    monkeypatch.setattr(Tracker, "_save", lambda self, wb: calls.append(1))
    assert client.put(_url(session.folder), json={"tags": ["a", "b"]}).status_code == 200
    assert calls == []
    assert "tags" not in {h.casefold() for h in Tracker(env.tracker_abs).headers()}


def test_p6_tags_saved_during_a_slow_request_survive(client, env, session, monkeypatch):
    f = session.folder

    def slow_extract(text, cfg, **_):
        assert client.put(_url(f), json={"tags": ["kept"]}).status_code == 200
        return sample_extraction()

    monkeypatch.setattr(sessions_router, "extract", slow_extract)
    assert client.post(f"/api/sessions/{f}/reextract", json={}).status_code == 200
    assert _disk(env, f)["tags"] == ["kept"]


def test_p7_list_items_carry_tags(client, env, session):
    client.put(_url(session.folder), json={"tags": ["Remote"]})
    items = client.get("/api/sessions").json()["sessions"]
    assert items and all("tags" in i for i in items)
    assert next(i for i in items if i["folder"] == session.folder)["tags"] == ["Remote"]
