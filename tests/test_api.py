"""API smoke tests with FastAPI's TestClient and fake provider responses."""
import json
import subprocess
import sys
from datetime import date, datetime
from hashlib import sha256
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import config as config_mod
from backend.api.routers import extract as extract_router
from backend.api.routers import qa as qa_router
from backend.api.routers import sessions as sessions_router
from backend.duplicates import posting_hash
from backend.excel.tracker import Tracker
from backend.files.manager import FileManager
from backend.llm.client import LLMResult
from backend.main import app
from backend.pipeline import Extraction
from backend.sessions import store as session_store
from backend.sessions.models import JevDerived, JevRecord, LLMRecord, Question
from backend.sessions.store import SessionStore

from .conftest import POSTING, sample_extraction
from .test_files import pdf_bytes, png_bytes


@pytest.fixture
def client(env):
    with TestClient(app) as c:
        yield c


def fake_extract(values_override: dict | None = None):
    def _extract(text, cfg, *, use_jev=True, use_llm=True, **_kwargs):
        ex = sample_extraction(**(values_override or {}))
        if use_jev:
            ex.jev = JevRecord(model="jev-test", answers={}, derived=ex.derived)
        if use_llm:
            ex.llm = LLMRecord(model="claude-test", output={"organization": ex.values["Organization"]})
        return ex

    return _extract


def _payload(client, text=POSTING, **manual) -> dict:
    ex = client.post("/api/extract", json={"posting_text": text}).json()
    return {"posting_text": text, "posting_url": "https://jobs.example/1", "extraction": ex, "manual": manual}


def test_pay_line_ends_are_saved_per_application(client, session):
    url = f"/api/sessions/{session.folder}"
    assert client.get(url).json()["session"]["pay_line"] == {"min": None, "max": None}
    r = client.put(f"{url}/pay-line", json={"min": 50000, "max": 400000})
    assert r.status_code == 200, r.text
    assert client.get(url).json()["session"]["pay_line"] == {"min": 50000, "max": 400000}
    # The start cannot be negative or pass the end; a refused change keeps the saved ends.
    assert client.put(f"{url}/pay-line", json={"min": -1, "max": None}).status_code == 422
    assert client.put(f"{url}/pay-line", json={"min": 400000, "max": 300000}).status_code == 422
    assert client.get(url).json()["session"]["pay_line"] == {"min": 50000, "max": 400000}
    # null goes back to automatic.
    assert client.put(f"{url}/pay-line", json={"min": None, "max": None}).json() == {"min": None, "max": None}


def test_delete_application_removes_folder_and_excel_row(client, env, session):
    from openpyxl import load_workbook

    tracker = Tracker(env.tracker_abs)
    tracker.write_row("another-folder", {"Organization": "Keep me"})
    directory = env.applications_abs / session.folder
    (directory / "attachment.txt").write_text("delete with application")
    url = f"/api/sessions/{session.folder}"
    assert client.delete(url).json() == {"warning": None}
    assert not directory.exists()
    assert client.get(url).status_code == 404
    assert tracker.find_row(session.folder) is None
    assert tracker.find_row("another-folder") == 2
    wb = load_workbook(env.tracker_abs)
    ws = wb.active
    assert ws.tables["Applications"].ref.endswith("2")
    assert next(c for c in ws[2] if c.value == "another-folder").hyperlink.target == "another-folder/"
    wb.close()
    assert client.delete(url).status_code == 404


def test_clear_and_rename_requires_exact_confirmation(client, env, session):
    tracker = Tracker(env.tracker_abs)
    source = session.folder
    suffix = source.removeprefix("R-12345_")
    attachment = "example.txt"
    (env.applications_abs / source / attachment).write_text("keep")
    index = tracker.find_row(source)
    for value, prefix in [("   ", "null"), ("REF_A", "REF_A"), ("REF_B", "REF_B")]:
        target = f"{prefix}_{suffix}"
        request = {"values": {"Requisition_ID": value, "Recruiter_Name": "  "},
                   "force_columns": ["Requisition_ID", "Recruiter_Name"]}
        url = f"/api/sessions/{source}/row"
        before = tracker.read_row(source)
        preview = client.put(url, json=request)
        assert preview.status_code == 409 and preview.json()["detail"]["rename_to"] == target
        assert client.put(url, json={**request, "confirmed_folder": "wrong"}).status_code == 409
        assert tracker.read_row(source) == before
        response = client.put(url, json={**request, "confirmed_folder": target})
        assert response.status_code == 200 and response.json()["folder"] == target
        assert tracker.find_row(target) == index and tracker.find_row(source) is None
        assert not (env.applications_abs / source).exists()
        assert (env.applications_abs / target / attachment).read_text() == "keep"
        detail = client.get(f"/api/sessions/{target}").json()
        assert detail["session"]["session_id"] == session.session_id
        for values in (detail["row"], detail["session"]["review"]["values"]):
            assert values["Requisition_ID"] == (value.strip() or None)
            assert values["Recruiter_Name"] is None
            assert values["Organization"] == before["Organization"]
        wb, ws, table = tracker._open()
        assert ws.cell(index, tracker._headers(ws, table)["Folder"]).hyperlink.target == target + "/"
        wb.close()
        source = target


def test_queued_rename_collision_and_save_failure(client, env, session, monkeypatch):
    tracker = Tracker(env.tracker_abs)
    folder = session.folder
    target = folder.replace("R-12345_", "NEW_", 1)
    source = env.applications_abs / folder
    destination = env.applications_abs / target
    url = f"/api/sessions/{folder}/row"
    tracker.owner_file.touch()
    assert client.put(url, json={"values": {"Requisition_ID": "NEW"}, "force_columns": ["Requisition_ID"]}).status_code == 423
    tracker.owner_file.unlink()
    pending = (source / "session.json").read_bytes()
    assert client.post(url + "/retry").json()["detail"]["rename_to"] == target
    destination.mkdir()
    assert client.post(url + "/retry", params={"confirmed_folder": target}).status_code == 409
    destination.rmdir()
    def fail_save(self, wb):
        raise PermissionError("file open")
    with monkeypatch.context() as patch:
        patch.setattr(Tracker, "_save", fail_save)
        assert client.post(url + "/retry", params={"confirmed_folder": target}).status_code == 409
    assert (source / "session.json").read_bytes() == pending
    assert not destination.exists()
    assert tracker.read_row(folder)["Requisition_ID"] == "R-12345"
    assert client.post(url + "/retry", params={"confirmed_folder": target}).json()["folder"] == target


def test_organization_and_title_changes_rename_the_folder(client, env, session):
    tracker = Tracker(env.tracker_abs)
    source = session.folder
    (env.applications_abs / source / "example.txt").write_text("keep")
    steps = [
        ({"Organization": "Globex Inc"}, "R-12345_Globex-Inc_Senior-Backend-Engineer_2026-10-11"),
        ({"Position_Title": "Staff Engineer"}, "R-12345_Globex-Inc_Staff-Engineer_2026-10-11"),
        ({"Requisition_ID": "R-9", "Organization": "Initech"}, "R-9_Initech_Staff-Engineer_2026-10-11"),
    ]
    for values, target in steps:
        url = f"/api/sessions/{source}/row"
        request = {"values": values, "force_columns": list(values)}
        preview = client.put(url, json=request)
        assert preview.status_code == 409 and preview.json()["detail"]["rename_to"] == target
        response = client.put(url, json={**request, "confirmed_folder": target})
        assert response.status_code == 200 and response.json()["folder"] == target
        assert not (env.applications_abs / source).exists()
        assert (env.applications_abs / target / "example.txt").read_text() == "keep"
        assert tracker.find_row(target) == 2
        detail = client.get(f"/api/sessions/{target}").json()
        assert detail["session"]["folder"] == target
        for col, value in values.items():
            assert detail["row"][col] == value and detail["session"]["review"]["values"][col] == value
        source = target

    # Same value again, or only other columns: saved without a rename.
    url = f"/api/sessions/{source}/row"
    same = {"values": {"Organization": "Initech", "Position_Level": "Staff"}, "force_columns": ["Organization", "Position_Level"]}
    response = client.put(url, json=same)
    assert response.status_code == 200 and response.json()["folder"] == source


def test_reveal_shows_a_file_in_its_folder(client, env, session, monkeypatch):
    from backend.files import manager as file_manager
    shown = []
    monkeypatch.setattr(file_manager, "reveal_in_file_manager", shown.append)
    folder = env.applications_abs / session.folder
    (folder / "notes.txt").write_text("x")
    url = f"/api/sessions/{session.folder}/files/reveal"
    assert client.post(f"{url}/notes.txt").status_code == 200
    assert shown == [folder / "notes.txt"]
    assert client.post(f"{url}/missing.txt").status_code == 404
    assert client.post(f"{url}/..%5Csession.json").status_code == 400
    assert len(shown) == 1


def test_reveal_selects_the_file_in_explorer(tmp_path, monkeypatch):
    from backend.files import manager as file_manager
    calls = []
    monkeypatch.delenv("HTP_NO_REVEAL", raising=False)
    monkeypatch.setattr(file_manager.sys, "platform", "win32")
    monkeypatch.setattr(file_manager.subprocess, "Popen", calls.append)
    path = tmp_path / "My Files" / "a, b.pdf"
    file_manager.reveal_in_file_manager(path)
    assert calls == [f'explorer /select,"{path.resolve()}"']
    monkeypatch.setenv("HTP_NO_REVEAL", "1")
    file_manager.reveal_in_file_manager(path)
    assert len(calls) == 1


def test_delete_application_rollback_and_lock(client, env, session, monkeypatch):
    tracker = Tracker(env.tracker_abs)
    url = f"/api/sessions/{session.folder}"
    tracker.owner_file.touch()
    assert client.delete(url).status_code == 423
    tracker.owner_file.unlink()

    def fail_save(self, wb):
        raise PermissionError("save failed")

    monkeypatch.setattr(Tracker, "_save", fail_save)
    assert client.delete(url).status_code == 409
    assert client.get(url).json()["row"]["Folder"] == session.folder
    assert not list(env.applications_abs.glob(".htp-delete-*"))


def test_delete_managed_session_without_row_and_refuse_unmanaged(client, env, session):
    tracker = Tracker(env.tracker_abs)
    tracker.delete_row(session.folder)
    assert tracker.read_all() == []
    assert client.delete(f"/api/sessions/{session.folder}").status_code == 200
    unmanaged = env.applications_abs / "unmanaged"
    unmanaged.mkdir()
    assert client.delete("/api/sessions/unmanaged").status_code == 404
    assert unmanaged.is_dir()


def _credit_after_restart(provider):
    code = (
        "from backend.config import settings\n"
        f"from backend.llm.client import {provider}_credit_low\n"
        f"print({provider}_credit_low(settings()))"
    )
    return subprocess.check_output(
        [sys.executable, "-c", code],
        cwd=config_mod.REPO_ROOT,
        text=True,
        timeout=10,
    ).strip()


def _openai_rate_limit(code):
    from openai import RateLimitError

    response = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.com/v1/responses"))
    return RateLimitError(code, response=response, body={"code": code, "type": "insufficient_quota"})


def test_health_meta_settings(client):
    assert client.get("/api/health").json()["ok"] is True
    meta = client.get("/api/meta").json()
    assert meta["extracted_columns"][0] == "Requisition_ID" and "upload_modes" in meta
    assert set(meta["editable_option_columns"]) == {"Application_Status", "Outcome", "Applied_Through", "Found_From"}
    assert "LinkedIn" in meta["options"]["Applied_Through"]
    s = client.get("/api/settings").json()
    assert s["config"]["candidate_name"] == "Test Candidate" and s["tracker_exists"] is True
    assert set(s["keys"]) == {"TYPESAFE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"}
    assert s["config"]["llm"]["extract_provider"] == "anthropic"
    assert s["config"]["openai"]["qa_model"] == "gpt-6-luna"
    assert s["paths"]["config_path"].endswith("htp.config.json")


def test_extract_rejects_empty(client):
    assert client.post("/api/extract", json={"posting_text": "  "}).status_code == 400


def test_claude_credit_status_survives_restart_and_recovery(client, env, session, monkeypatch):
    import anthropic

    key_name = "ANTHROPIC_API_KEY"
    key = "test-claude-key-with-low-credit"
    low_credit_message = "Your credit balance is too low to access the Anthropic API."
    monkeypatch.setenv(key_name, key)
    fingerprint = sha256(key.encode("utf-8")).hexdigest()
    marker = env.applications_abs / ".htp_state" / f"claude-low-credit-{fingerprint}"
    calls = []
    failure = None

    def provider_error(status, message):
        response = httpx.Response(status, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        return anthropic.APIStatusError(message, response=response, body={"error": {"message": message}})

    def create(**kwargs):
        calls.append(kwargs["model"])
        if failure is not None:
            raise failure
        ids = kwargs["output_config"]["format"]["schema"]["properties"]["answers"]["items"]["properties"]["id"]["enum"]
        text = json.dumps({"answers": [{"id": qid, "answer": "I built a job tracker."} for qid in ids]})
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])

    monkeypatch.setattr(anthropic, "Anthropic", lambda **_: SimpleNamespace(messages=SimpleNamespace(create=create)))

    def credit_low():
        return client.get("/api/tracker/status").json()["claude_credit_low"]

    def extract():
        return client.post("/api/extract", json={"posting_text": POSTING, "use_jev": False})

    assert credit_low() is False and calls == []
    for status, message in [(400, "Invalid structured output schema."), (429, low_credit_message)]:
        failure = provider_error(status, message)
        assert extract().status_code == 502
        assert credit_low() is False

    failure = provider_error(400, low_credit_message)
    response = extract()
    assert response.status_code == 502 and low_credit_message in response.json()["detail"]
    assert credit_low() is True
    assert client.get("/api/settings").json()["tracker_status"]["claude_credit_low"] is True
    assert marker.read_bytes() == b""
    assert _credit_after_restart("claude") == "True"
    assert len(calls) == 6  # each failure gets the existing retry; status reads make no calls

    failure = provider_error(429, "Rate limit reached.")
    assert extract().status_code == 502 and credit_low() is True
    with monkeypatch.context() as patch:
        patch.setenv(key_name, "test-other-claude-key")
        assert credit_low() is False
        patch.delenv(key_name)
        assert credit_low() is False
    assert credit_low() is True

    failure = None
    qa_url = f"/api/sessions/{session.folder}/qa"
    assert client.post(f"{qa_url}/questions", json={"questions": [{"text": "What did you build?"}]}).status_code == 200
    assert client.post(f"{qa_url}/answer", json={}).status_code == 200
    assert credit_low() is False
    assert not marker.exists()
    assert _credit_after_restart("claude") == "False"


def test_openai_extraction_and_credit_status(client, session, monkeypatch):
    import anthropic
    import openai

    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    openai_calls, claude_calls = [], []
    failure = None

    def openai_create(**kwargs):
        openai_calls.append(kwargs)
        if failure is not None:
            raise failure
        fields = kwargs["text"]["format"]["schema"]["required"]
        output = {**dict.fromkeys(fields), "organization": "OpenAI extracted", "subrole_categories": ["FastAPI"]}
        usage = SimpleNamespace(input_tokens=120, output_tokens=28)
        return SimpleNamespace(model="gpt-6-luna-snapshot", status="completed", output_text=json.dumps(output), usage=usage)

    def claude_create(**kwargs):
        claude_calls.append(kwargs["model"])
        pytest.fail("OpenAI was selected for extraction")

    monkeypatch.setattr(openai, "OpenAI", lambda **_: SimpleNamespace(responses=SimpleNamespace(create=openai_create)))
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_: SimpleNamespace(messages=SimpleNamespace(create=claude_create)))

    def extract():
        return client.post("/api/extract", json={"posting_text": POSTING, "use_jev": False})

    settings = client.put("/api/settings", json={"config": {"llm": {"extract_provider": "openai"}}})
    assert settings.status_code == 200, settings.text
    assert settings.json()["keys"]["OPENAI_API_KEY"] is True
    assert settings.json()["tracker_status"]["openai_credit_low"] is False

    response = extract()
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["values"]["Organization"] == "OpenAI extracted"
    assert result["values"]["Subrole_Categories"] == "Python"  # FastAPI folds into Python
    assert result["llm"]["model"] == "gpt-6-luna-snapshot"
    assert result["llm"]["usage"] == {"input_tokens": 120, "output_tokens": 28}
    request, = openai_calls
    assert request["model"] == "gpt-6-luna" and request["reasoning"] == {"effort": "none"}
    assert request["max_output_tokens"] == 2048 and request["store"] is False
    assert request["text"]["format"] == {
        "type": "json_schema", "name": "structured_output", "schema": result["llm"]["schema"], "strict": True,
    }
    assert POSTING.strip() in request["input"] and claude_calls == []

    failure = _openai_rate_limit("insufficient_quota")
    assert extract().status_code == 502
    assert client.get("/api/tracker/status").json()["openai_credit_low"] is False

    failure = _openai_rate_limit("credit_balance_exhausted")
    assert extract().status_code == 502
    status = client.get("/api/tracker/status").json()
    assert status["openai_credit_low"] is True and status["claude_credit_low"] is False
    assert len(openai_calls) == 4  # ordinary failure retries; credit depletion does not
    assert _credit_after_restart("openai") == "True"

    failure = None
    reextract = client.post(f"/api/sessions/{session.folder}/reextract", json={"use_jev": False})
    assert reextract.status_code == 200, reextract.text
    assert reextract.json()["extraction"]["values"]["Organization"] == "OpenAI extracted"
    assert client.get("/api/tracker/status").json()["openai_credit_low"] is False
    assert _credit_after_restart("openai") == "False"


def test_openai_qa_batches_checks_limits_and_regenerates(client, session, monkeypatch):
    import anthropic
    import openai

    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-qa-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_: pytest.fail("OpenAI was selected for Q&A"))
    calls = []
    failure = _openai_rate_limit("credit_balance_exhausted")

    def create(**kwargs):
        if failure is not None:
            raise failure
        output_format = kwargs["text"]["format"]
        ids = output_format["schema"]["properties"]["answers"]["items"]["properties"]["id"]["enum"]
        calls.append((kwargs, ids))
        if len(ids) == 2:
            answers = ["I built the tracker.", "Immediately."]
        elif "revision feedback" in kwargs["input"]:
            answers = ["I tested it."]
        else:
            answers = ["I built it."]
        output = {"answers": [{"id": qid, "answer": answer} for qid, answer in zip(ids, answers)]}
        usage = SimpleNamespace(input_tokens=30, output_tokens=10)
        return SimpleNamespace(model=kwargs["model"], status="completed", output_text=json.dumps(output), usage=usage)

    monkeypatch.setattr(openai, "OpenAI", lambda **_: SimpleNamespace(responses=SimpleNamespace(create=create)))
    response = client.put("/api/settings", json={"config": {
        "llm": {"extract_provider": "openai"}, "openai": {"qa_model": "test-qa-model", "max_tokens": 512},
    }})
    assert response.status_code == 200, response.text

    qa_url = f"/api/sessions/{session.folder}/qa"
    response = client.post(f"{qa_url}/questions", json={"questions": [
        {"text": "What did you build?", "limit": {"unit": "words", "value": 3}}, {"text": "When can you start?"},
    ]})
    ids = [q["id"] for q in response.json()["qa"]["questions"]]
    failed = client.post(f"{qa_url}/answer", json={})
    assert failed.status_code == 502 and failed.json()["detail"].startswith("OpenAI call failed")
    assert client.get("/api/tracker/status").json()["openai_credit_low"] is True

    failure = None
    answered = client.post(f"{qa_url}/answer", json={})
    assert answered.status_code == 200, answered.text
    qa = answered.json()["qa"]
    assert [q["answer"] for q in qa["questions"]] == ["I built it.", "Immediately."]
    assert all(q["model"] == "test-qa-model" and q["status"] == "answered" for q in qa["questions"])
    assert qa["usage"] == {"input_tokens": 60, "output_tokens": 20}
    assert [target_ids for _, target_ids in calls] == [ids, ids[:1]]
    assert [request["max_output_tokens"] for request, _ in calls] == [1824, 1424]
    assert calls[0][0]["text"]["format"]["strict"] is True
    assert "rewrite so it is at most 3 words" in calls[1][0]["input"]
    assert client.get("/api/tracker/status").json()["openai_credit_low"] is False

    revised = client.post(f"{qa_url}/regenerate/{ids[0]}", json={"feedback": "Mention testing."})
    assert revised.status_code == 200, revised.text
    qa = revised.json()["qa"]
    assert [q["answer"] for q in qa["questions"]] == ["I tested it.", "Immediately."]
    assert qa["usage"] == {"input_tokens": 90, "output_tokens": 30}
    assert calls[2][1] == ids[:1] and "revision feedback from the candidate: Mention testing." in calls[2][0]["input"]


def test_create_duplicate_and_reextract_flow(client, env, monkeypatch):
    monkeypatch.setattr(extract_router, "extract", fake_extract())
    monkeypatch.setattr(sessions_router, "extract", fake_extract({"Compensation": "CAD 150,000 / year", "Position_Level": "Staff"}))

    ex = client.post("/api/extract", json={"posting_text": POSTING}).json()
    assert ex["values"]["Organization"] == "Acme Corp" and ex["duplicates"] == []

    r = client.post("/api/sessions", json=_payload(client, Applied_Date="2026-10-11", Applied_Through="LinkedIn"))
    assert r.status_code == 200, r.text
    body = r.json()
    folder = body["session"]["folder"]
    assert body["report"]["row"] == 2 and body["report"]["created"]
    assert body["session"]["posting"]["hash"]

    # Second extract of the same text now reports the duplicate; create refuses it.
    ex2 = client.post("/api/extract", json={"posting_text": POSTING}).json()
    assert [d["folder"] for d in ex2["duplicates"]] == [folder]
    r = client.post("/api/sessions", json=_payload(client))
    assert r.status_code == 409 and r.json()["type"] == "DuplicateError"
    assert r.json()["duplicates"][0]["folder"] == folder
    r = client.post("/api/sessions", json={**_payload(client), "allow_duplicate": True})
    assert r.status_code == 200 and r.json()["session"]["folder"] == folder + "_2"

    # Explicit duplicate endpoint: new req id + today's date in the folder name.
    r = client.post(
        f"/api/sessions/{folder}/duplicate",
        json={"values": {"Requisition_ID": "JR-99999", "Applied_Date": "2026-11-02", "Application_Status": "Not Applied", "Outcome": "Pending"}},
    )
    assert r.status_code == 200, r.text
    dup_folder = r.json()["session"]["folder"]
    assert dup_folder.startswith("JR-99999_Acme-Corp_") and dup_folder != folder
    assert r.json()["session"]["posting"]["hash"] == body["session"]["posting"]["hash"]
    assert r.json()["session"]["files"]["inputs"] == []
    assert r.json()["report"]["created"] is True

    lst = client.get("/api/sessions").json()
    folders = [s["folder"] for s in lst["sessions"]]
    assert folder in folders and folder + "_2" in folders and dup_folder in folders
    assert next(s["row"]["Applied_Date"] for s in lst["sessions"] if s["folder"] == folder) == "2026-10-11"

    detail = client.get(f"/api/sessions/{folder}").json()
    assert detail["row"]["Organization"] == "Acme Corp" and detail["row_error"] is None
    # Structured pay columns: typed numbers are stored as numbers; Comp_Source is an ordinary column.
    pay = {"Comp_Min": "140k", "Comp_Max": "160,000", "Comp_Currency": "CAD", "Comp_Period": "Year", "Comp_Source": "Estimated"}
    r = client.put(f"/api/sessions/{folder}/row", json={"values": pay})
    assert r.status_code == 200, r.text
    row = r.json()["row"]
    assert (row["Comp_Min"], row["Comp_Max"], row["Comp_Currency"], row["Comp_Source"]) == (140000, 160000, "CAD", "Estimated")
    assert client.get(f"/api/sessions/{folder}").json()["session"]["review"]["values"]["Comp_Min"] == 140000
    bad = client.put(f"/api/sessions/{folder}/row", json={"values": {"Comp_Max": "about 90k"}, "force_columns": ["Comp_Max"]})
    assert bad.status_code == 400 and "Not a number" in bad.json()["detail"]
    nr = client.put(f"/api/sessions/{folder}/notes", json={"notes": "follow up Tuesday"})
    assert nr.status_code == 200 and nr.json()["notes"] == "follow up Tuesday"
    assert client.get(f"/api/sessions/{folder}").json()["session"]["notes"] == "follow up Tuesday"
    assert client.get("/api/sessions/nope").status_code == 404

    # Re-extract: diff against the Excel row; nothing written yet.
    r = client.post(f"/api/sessions/{folder}/reextract", json={"use_jev": True, "use_llm": True})
    assert r.status_code == 200, r.text
    diff = {d["column"]: d for d in r.json()["diff"]}
    assert diff["Compensation"]["changed"] and diff["Compensation"]["proposed"] == "CAD 150,000 / year"
    assert diff["Position_Level"]["changed"] and diff["Organization"]["changed"] is False
    assert diff["Deadline"]["current"] == "2026-12-01" and not diff["Deadline"]["changed"]
    assert client.get(f"/api/sessions/{folder}").json()["row"]["Compensation"] == "CAD 140,000-160,000 / year"
    assert client.get(f"/api/sessions/{folder}").json()["session"]["llm"]["model"] == "claude-test"

    # Apply one column via force_columns.
    r = client.put(f"/api/sessions/{folder}/row", json={"values": {"Compensation": "CAD 150,000 / year"}, "force_columns": ["Compensation"]})
    assert r.status_code == 200 and r.json()["report"]["written"] == {"Compensation": "CAD 150,000 / year"}
    assert r.json()["row"]["Compensation"] == "CAD 150,000 / year"
    # Without force, a differing non-empty cell is skipped, not overwritten.
    r = client.put(f"/api/sessions/{folder}/row", json={"values": {"Compensation": "other"}})
    assert r.json()["report"]["skipped"] == {"Compensation": ["CAD 150,000 / year", "other"]}


def test_locked_tracker_sets_pending_write_and_retry(client, env, monkeypatch):
    monkeypatch.setattr(extract_router, "extract", fake_extract())
    folder = client.post("/api/sessions", json=_payload(client)).json()["session"]["folder"]
    owner = env.tracker_abs.with_name(f"~${env.tracker_abs.name}")
    owner.write_text("")
    r = client.put(f"/api/sessions/{folder}/row", json={"values": {"Recruiter_Name": "Someone"}, "force_columns": ["Recruiter_Name"]})
    assert r.status_code == 423
    pend = client.get(f"/api/sessions/{folder}").json()["session"]["review"]["pending_write"]
    assert pend == {"values": {"Recruiter_Name": "Someone"}, "force_columns": ["Recruiter_Name"]}
    assert client.get("/api/sessions").json()["sessions"][0]["pending_write"] is True
    assert client.post(f"/api/sessions/{folder}/row/retry").status_code == 423
    owner.unlink()
    r = client.post(f"/api/sessions/{folder}/row/retry")
    assert r.status_code == 200 and r.json()["row"]["Recruiter_Name"] == "Someone"
    assert client.get(f"/api/sessions/{folder}").json()["session"]["review"]["pending_write"] is None
    assert client.post(f"/api/sessions/{folder}/row/retry").status_code == 400


def test_edit_posting_preserves_raw_text_and_reextracts_from_it(client, env, monkeypatch):
    monkeypatch.setattr(extract_router, "extract", fake_extract())
    extract_calls = []

    def record_extract(text, cfg, **kwargs):
        extract_calls.append(text)
        return fake_extract()(text, cfg, **kwargs)

    monkeypatch.setattr(sessions_router, "extract", record_extract)
    folder = client.post("/api/sessions", json=_payload(client)).json()["session"]["folder"]
    base = f"/api/sessions/{folder}"
    original = client.get(base).json()
    store = session_store.SessionStore(env.applications_abs)
    stale = store.load(folder)
    posting_file = env.applications_abs / folder / session_store.POSTING_FILE
    new_text = "  Updated posting — junior engineer\n\n  Keep this indentation.\n  "

    response = client.put(f"{base}/posting", json={"text": new_text})
    assert response.status_code == 200, response.text
    posting = {**original["session"]["posting"], "text": new_text, "hash": posting_hash(new_text)}
    assert response.json() == posting
    expected = {**original, "session": {**original["session"], "posting": posting}}
    assert client.get(base).json() == expected
    assert posting_file.read_bytes() == new_text.encode("utf-8")
    assert extract_calls == []

    assert client.put(f"{base}/posting", json={"text": " \n\t "}).status_code == 400
    assert client.get(base).json() == expected
    assert posting_file.read_bytes() == new_text.encode("utf-8")

    outside = session_store.SessionStore(env.applications_abs.parent)
    outside.create(stale.model_copy(update={"folder": "outside"}))
    assert client.put("/api/sessions/..%5Coutside/posting", json={"text": new_text}).status_code == 404
    assert outside.load("outside").posting.text == original["session"]["posting"]["text"]

    stale.notes = "Saved after the posting edit."
    store.save(stale)
    assert client.get(base).json()["session"]["posting"] == posting
    assert client.get(base).json()["session"]["notes"] == stale.notes
    assert client.post(f"{base}/reextract", json={}).status_code == 200
    assert extract_calls == [new_text]


def test_edit_posting_restores_file_if_session_save_fails(client, env, monkeypatch):
    monkeypatch.setattr(extract_router, "extract", fake_extract())
    folder = client.post("/api/sessions", json=_payload(client)).json()["session"]["folder"]
    base = f"/api/sessions/{folder}"
    original = client.get(base).json()
    posting_file = env.applications_abs / folder / session_store.POSTING_FILE
    original_bytes = posting_file.read_bytes()
    replace = session_store.os.replace

    def fail_session_replace(src, dst):
        if dst.name == session_store.SESSION_FILE:
            raise PermissionError("Session file is locked.")
        return replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(session_store.os, "replace", fail_session_replace)
        with pytest.raises(PermissionError, match="Session file is locked"):
            client.put(f"{base}/posting", json={"text": "Updated posting"})

    assert posting_file.read_bytes() == original_bytes
    assert client.get(base).json() == original


def test_files_endpoints(client, env, monkeypatch):
    monkeypatch.setattr(extract_router, "extract", fake_extract())
    folder = client.post("/api/sessions", json=_payload(client)).json()["session"]["folder"]
    base = f"/api/sessions/{folder}/files"
    r = client.post(base, files=[("files", ("Resume.pdf", pdf_bytes(2, "r"), "application/pdf")),
                                 ("files", ("cover letter.pdf", pdf_bytes(1, "c"), "application/pdf"))])
    assert r.status_code == 200, r.text
    view = r.json()
    assert [i["file"] for i in view["files"]["inputs"]] == ["0_Resume.pdf", "1_cover-letter.pdf"]
    assert view["x"] == "R-12345" and view["required_docs"] == ["CoverLetter"] and view["upload_mode"] == "separate_uploads"

    assert client.put(f"{base}/order", json={"order": [1, 0]}).json()["files"]["inputs"][0]["file"] == "0_cover-letter.pdf"
    r = client.post(f"{base}/final", json={"indices": [0, 1]})
    assert sorted(f["file"] for f in r.json()["files"]["finals"]) == ["Test-Candidate_CoverLetter_R-12345.pdf", "Test-Candidate_Resume_R-12345.pdf"]
    r = client.post(f"{base}/combine", json={"indices": None})
    assert r.json()["files"]["combined"]["pages"] == 3
    assert client.get(f"{base}/thumb/0_cover-letter.pdf?width=100").headers["content-type"] == "image/png"
    assert client.get(f"{base}/download/Test-Candidate_R-12345.pdf").status_code == 200
    assert client.get(f"{base}/download/..%5Csession.json").status_code in (400, 404)
    assert client.put(f"{base}/upload-mode", json={"upload_mode": "single_combined_file"}).json()["upload_mode_source"] == "user"
    assert client.delete(f"{base}/1").json()["files"]["inputs"].__len__() == 1
    # convert-all-pdf: only PDFs left -> 400; with a PNG it appends a new PDF
    assert client.post(f"{base}/convert-all-pdf").status_code == 400
    assert client.post(base, files=[("files", ("shot.png", png_bytes(), "image/png"))]).status_code == 200
    r = client.post(f"{base}/convert-all-pdf")
    assert r.status_code == 200, r.text
    names = [i["file"] for i in r.json()["files"]["inputs"]]
    assert any(n.endswith(".pdf") and "shot" in n.lower() for n in names)
    assert client.get("/api/files/tools").status_code == 200
    # standalone multi → PDF
    r = client.post(
        "/api/files/convert-all-pdf",
        files=[
            ("files", ("a.png", png_bytes(), "image/png")),
            ("files", ("b.pdf", pdf_bytes(1, "b"), "application/pdf")),
        ],
    )
    assert r.status_code == 200 and "zip" in (r.headers.get("content-type") or "")


def test_qa_endpoints(client, env, monkeypatch):
    monkeypatch.setattr(extract_router, "extract", fake_extract())
    folder = client.post("/api/sessions", json=_payload(client)).json()["session"]["folder"]
    base = f"/api/sessions/{folder}/qa"

    class FakeClaude:
        def __init__(self, cfg):
            pass

        def structured(self, *, model, system, user, schema, max_tokens=None):
            ids = schema["properties"]["answers"]["items"]["properties"]["id"]["enum"]
            return LLMResult(model=model, output={"answers": [{"id": i, "answer": "I am a good fit."} for i in ids]}, usage={"input_tokens": 1, "output_tokens": 1})

    monkeypatch.setattr(qa_router, "selected_client", FakeClaude)

    view = client.get(base).json()
    assert view["candidate_context_exists"] and view["organization"] == "Acme Corp" and view["qa"]["questions"] == []
    r = client.post(f"{base}/questions", json={"questions": [{"text": "Why us?", "limit": {"unit": "words", "value": 50}}, {"text": "Why you?"}]})
    ids = [q["id"] for q in r.json()["qa"]["questions"]]
    assert len(ids) == 2
    r = client.post(f"{base}/answer", json={"ids": None})
    assert r.status_code == 200, r.text
    assert all(q["status"] == "answered" and q["answer"] == "I am a good fit." for q in r.json()["qa"]["questions"])
    assert r.json()["answers_md"] == "answers.md"
    r = client.put(f"{base}/questions/{ids[0]}", json={"answer": "Typed by hand."})
    assert r.json()["qa"]["questions"][0]["model"] == "manual"
    r = client.put(f"{base}/questions/order", json={"order": [ids[1], ids[0]]})
    assert [q["id"] for q in r.json()["qa"]["questions"]] == [ids[1], ids[0]]
    assert client.delete(f"{base}/questions/{ids[1]}").json()["qa"]["questions"].__len__() == 1

    env.candidate_context_abs.unlink()
    assert client.post(f"{base}/answer", json={"ids": None}).status_code == 412


def test_settings_update_and_logs(client, env):
    r = client.put("/api/settings", json={"config": {"candidate_name": "New Name", "jev": {"noul_include_threshold": 0.5}}})
    assert r.status_code == 200, r.text
    assert r.json()["config"]["candidate_name"] == "New Name"
    assert r.json()["config"]["jev"]["noul_include_threshold"] == 0.5
    assert r.json()["config"]["jev"]["model"] == "jev-1.13.0"  # untouched keys survive the merge
    on_disk = json.loads(config_mod.CONFIG_PATH.read_text(encoding="utf-8"))
    assert on_disk["candidate_name"] == "New Name" and "\\" not in on_disk["applications_dir"]
    assert config_mod.settings().candidate_name == "New Name"  # cache cleared

    r = client.put("/api/settings", json={"config": {"backups_keep": "lots"}})
    assert r.status_code == 400 and "backups_keep" in r.json()["detail"]

    logs = client.get("/api/logs?lines=50").json()
    assert logs["path"].endswith("htp.log")
    assert any("settings updated" in ln for ln in logs["lines"])


def test_add_option_persists_and_syncs_excel(client, env):
    from backend.excel.tracker import Tracker

    r = client.post("/api/meta/options/Applied_Through", json={"value": "Lever"})
    assert r.status_code == 200, r.text
    body = r.json()
    expected = ["AshbyHQ", "Email", "Greenhouse", "Indeed", "Lever", "LinkedIn", "Org-Portal", "UltiPro", "Workday", "Other"]
    assert body["value"] == "Lever" and body["excel_synced"] is True
    assert body["options"]["Applied_Through"] == expected
    # First add seeds every editable list into config.
    on_disk = json.loads(config_mod.CONFIG_PATH.read_text(encoding="utf-8"))
    assert on_disk["options"]["Applied_Through"][-1] == "Lever"
    assert {"Application_Status", "Outcome", "Found_From"} <= on_disk["options"].keys()
    assert client.get("/api/meta").json()["options"]["Applied_Through"] == expected
    assert Tracker(env.tracker_abs).read_list_options(["Applied_Through"])["Applied_Through"] == expected

    assert client.post("/api/meta/options/Applied_Through", json={"value": "Lever"}).status_code == 409
    assert client.post("/api/meta/options/Work_Mode", json={"value": "Maybe"}).status_code == 400
    assert client.post("/api/meta/options/Applied_Through", json={"value": "A,B"}).status_code == 400


def test_add_outcome_option_persists_and_syncs_excel(client, env):
    from backend.excel.tracker import Tracker

    r = client.post("/api/meta/options/Outcome", json={"value": "On hold"})
    assert r.status_code == 200, r.text
    assert r.json()["excel_synced"] is True
    outcomes = r.json()["options"]["Outcome"]
    assert "On hold" in outcomes and "Ghosted" in outcomes and "Pending" in outcomes
    assert json.loads(config_mod.CONFIG_PATH.read_text(encoding="utf-8"))["options"]["Outcome"][-1] == "On hold"
    assert Tracker(env.tracker_abs).read_list_options(["Outcome"])["Outcome"] == outcomes
    assert client.post("/api/meta/options/Outcome", json={"value": "Pending"}).status_code == 409
    status = client.get("/api/tracker/status?force=true").json()["dropdown_sync"]
    assert any(c["column"] == "Outcome" and not c["changed"] for c in status["columns"])


def test_add_option_defers_excel_when_locked(client, env):
    owner = env.tracker_abs.with_name(f"~${env.tracker_abs.name}")
    owner.write_text("")
    try:
        r = client.post("/api/meta/options/Found_From", json={"value": "Campus Fair"})
        assert r.status_code == 200, r.text
        assert r.json()["excel_synced"] is False and r.json()["excel_error"]
        assert "Campus Fair" in r.json()["options"]["Found_From"]
        assert "Campus Fair" in json.loads(config_mod.CONFIG_PATH.read_text(encoding="utf-8"))["options"]["Found_From"]
    finally:
        owner.unlink(missing_ok=True)


def test_tracker_status_lock_and_dropdown_sync(client, env):
    from backend.columns import editable_list_options
    from backend.excel.tracker import Tracker

    # Seed Excel DVs to match HTP defaults so unlocked status is in_sync.
    tracker = Tracker(env.tracker_abs, backups_keep=2)
    options = editable_list_options(env)
    tracker.sync_list_validations(options)
    r = client.get("/api/tracker/status?force=true")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["locked"] is False
    assert body["dropdown_sync"]["status"] == "in_sync"
    assert body["suggest_sync"] is False

    # Drift: reorder Excel's existing options.
    tracker.sync_list_validations({"Applied_Through": options["Applied_Through"][::-1]})
    r = client.get("/api/tracker/status?force=true")
    assert r.json()["dropdown_sync"]["status"] == "mismatched"
    assert r.json()["suggest_sync"] is True
    assert any(c["column"] == "Applied_Through" and c["changed"] for c in r.json()["dropdown_sync"]["columns"])

    # Lock via ~$ owner file (probe path; watcher may also see it).
    owner = env.tracker_abs.with_name(f"~${env.tracker_abs.name}")
    owner.write_text("")
    try:
        r = client.get("/api/tracker/status")
        assert r.json()["locked"] is True
        assert r.json()["dropdown_sync"]["status"] == "locked"
        assert r.json()["suggest_sync"] is False
        assert client.post("/api/meta/options/sync").status_code == 423
    finally:
        owner.unlink(missing_ok=True)

    r = client.post("/api/meta/options/sync")
    assert r.status_code == 200, r.text
    assert r.json()["locked"] is False
    assert r.json()["dropdown_sync"]["status"] == "in_sync"
    assert r.json()["suggest_sync"] is False
    assert tracker.read_list_options(["Applied_Through"])["Applied_Through"] == options["Applied_Through"]


def test_questions_index_lists_every_session_newest_first(client, env, session):
    from backend.pipeline import create_application

    other, _ = create_application(
        env, posting_text="Data Analyst at Globex", posting_url=None,
        extraction=sample_extraction(Requisition_ID="G-1", Organization="Globex", Position_Title="Data Analyst"),
    )
    store = session_store.SessionStore(env.applications_abs)
    other.created_at = "2099-01-01T00:00:00+00:00"
    store.save(other)
    assert client.get("/api/questions").json() == {"items": [], "tracker_error": None}

    client.post(f"/api/sessions/{session.folder}/qa/questions",
                json={"questions": [{"text": "Why Acme?"}, {"text": "Biggest project?", "limit": {"unit": "words", "value": 50}}]})
    client.post(f"/api/sessions/{other.folder}/qa/questions", json={"questions": [{"text": "Why Globex?"}]})
    qid = client.get(f"/api/sessions/{other.folder}/qa").json()["qa"]["questions"][0]["id"]
    client.put(f"/api/sessions/{other.folder}/qa/questions/{qid}", json={"answer": "Data."})

    body = client.get("/api/questions").json()
    assert body["tracker_error"] is None
    assert [(i["folder"], i["question"]["text"]) for i in body["items"]] == [
        (other.folder, "Why Globex?"), (session.folder, "Why Acme?"), (session.folder, "Biggest project?"),
    ]
    first = body["items"][0]
    assert first["organization"] == "Globex" and first["title"] == "Data Analyst"
    assert first["question"]["status"] == "answered" and first["question"]["answer"] == "Data."
    assert body["items"][2]["question"]["limit"] == {"unit": "words", "value": 50}
    assert body["items"][1]["question"]["status"] == "pending"

    # Excel unreadable: fall back to the engine's last written values.
    env.tracker_abs.unlink()
    body = client.get("/api/questions").json()
    assert body["tracker_error"] and body["items"][1]["organization"] == "Acme Corp"


def _set_row(env, folder: str, **values):
    Tracker(env.tracker_abs).write_row(folder, values, force_columns=set(values))


def test_reapply_records_dates_status_and_history(client, env, session):
    from datetime import timedelta

    folder = session.folder
    applied = date.today() - timedelta(days=30)
    url = f"/api/sessions/{folder}/reapply"
    assert "Set Applied_Date" in client.post(url, json={}).json()["detail"]

    _set_row(env, folder, Applied_Date=applied, Application_Status="Applied", Outcome="Rejected")
    r = client.post(url, json={"date": (applied - timedelta(days=1)).isoformat()})
    assert r.status_code == 400 and "before Applied_Date" in r.json()["detail"]

    r = client.post(url, json={})
    assert r.status_code == 200, r.text
    row = r.json()["row"]
    assert row["Applied_Date"] == applied.isoformat()
    assert row["Reapplied_Date"] == date.today().isoformat()
    assert row["Application_Status"] == "Applied" and row["Outcome"] == "Pending"

    saved = client.get(f"/api/sessions/{folder}").json()["session"]
    assert saved["reapply"]["date"] == date.today().isoformat()
    assert saved["reapply"]["previous_status"] == "Applied"
    assert saved["reapply"]["previous_outcome"] == "Rejected"
    assert saved["review"]["values"]["Reapplied_Date"] == date.today().isoformat()

    r = client.post(url, json={})
    assert r.status_code == 409 and "Already re-applied" in r.json()["detail"]

    listed = next(s for s in client.get("/api/sessions").json()["sessions"] if s["folder"] == folder)
    assert listed["row"]["Reapplied_Date"] == date.today().isoformat()

    dup = client.post(f"/api/sessions/{folder}/duplicate", json={"values": {"Requisition_ID": "R-2"}}).json()["session"]
    assert Tracker(env.tracker_abs).read_row(dup["folder"])["Reapplied_Date"] is None
    assert dup["reapply"] is None


def test_reapply_old_date_is_ghosted_immediately(client, env, session):
    from datetime import timedelta

    applied = date.today() - timedelta(days=60)
    _set_row(env, session.folder, Applied_Date=applied, Application_Status="Applied", Outcome="Ghosted")
    r = client.post(f"/api/sessions/{session.folder}/reapply", json={"date": (applied + timedelta(days=10)).isoformat()})
    assert r.status_code == 200 and r.json()["row"]["Outcome"] == "Ghosted"


def test_posted_date_is_saved_cleared_and_kept_by_duplicate(client, env, monkeypatch):
    from openpyxl import load_workbook

    def cell(folder):
        ws = load_workbook(env.tracker_abs)["Sheet1"]
        header = [c.value for c in ws[1]]
        row = next(r for r in ws.iter_rows(min_row=2) if r[header.index("Folder")].value == folder)
        return row[header.index("Posted_Date")]

    def saved(folder):
        return client.get(f"/api/sessions/{folder}").json()["session"]["review"]["values"].get("Posted_Date")

    monkeypatch.setattr(extract_router, "extract", fake_extract())
    assert "Posted_Date" in client.get("/api/meta").json()["date_columns"]
    created = client.post("/api/sessions", json=_payload(client, Posted_Date="2026-10-05"))
    assert created.status_code == 200, created.text
    folder = created.json()["session"]["folder"]
    assert cell(folder).value == datetime(2026, 10, 5) and cell(folder).number_format == "yyyy-mm-dd"
    assert saved(folder) == "2026-10-05"

    url = f"/api/sessions/{folder}/row"
    edited = client.put(url, json={"values": {"Posted_Date": "2026-10-07"}, "force_columns": ["Posted_Date"]})
    assert edited.status_code == 200, edited.text
    assert edited.json()["row"]["Posted_Date"] == saved(folder) == "2026-10-07"
    assert cell(folder).value == datetime(2026, 10, 7)

    copy = client.post(f"/api/sessions/{folder}/duplicate", json={"values": {"Requisition_ID": "JR-2"}})
    assert copy.status_code == 200, copy.text
    copy_folder = copy.json()["session"]["folder"]
    assert cell(copy_folder).value == datetime(2026, 10, 7) and saved(copy_folder) == "2026-10-07"

    cleared = client.put(url, json={"values": {"Posted_Date": None}, "force_columns": ["Posted_Date"]})
    assert cleared.status_code == 200 and cleared.json()["row"]["Posted_Date"] is None
    assert cell(folder).value is None and saved(folder) is None
    assert saved(copy_folder) == "2026-10-07"


def test_blank_posted_date_works_on_a_tracker_without_the_column(client, env, monkeypatch):
    from .conftest import PRE_POSTED_DATE_HEADERS, make_tracker

    make_tracker(env.tracker_abs, PRE_POSTED_DATE_HEADERS)
    monkeypatch.setattr(extract_router, "extract", fake_extract())
    created = client.post("/api/sessions", json=_payload(client, Posted_Date=""))
    assert created.status_code == 200, created.text
    folder = created.json()["session"]["folder"]
    copy = client.post(f"/api/sessions/{folder}/duplicate",
                       json={"values": {"Requisition_ID": "JR-2", "Posted_Date": None}})
    assert copy.status_code == 200 and copy.json()["report"]["created"]


def test_reapply_needs_migrated_tracker_and_unlocked_workbook(client, env, session):
    from .conftest import LEGACY_HEADERS, make_tracker

    folder = session.folder
    owner = env.tracker_abs.with_name(f"~${env.tracker_abs.name}")
    owner.write_text("")
    try:
        assert client.post(f"/api/sessions/{folder}/reapply", json={}).status_code == 423
    finally:
        owner.unlink()

    make_tracker(env.tracker_abs, LEGACY_HEADERS)
    r = client.post(f"/api/sessions/{folder}/reapply", json={})
    assert r.status_code == 400 and "migrate_reapplied_date" in r.json()["detail"]
    assert client.get(f"/api/sessions/{folder}").json()["session"]["reapply"] is None


def test_slow_requests_keep_what_was_saved_meanwhile(client, env, session, monkeypatch):
    """Model calls and conversions take seconds; they must not undo other saves."""
    folder, store = session.folder, SessionStore(env.applications_abs)
    base = f"/api/sessions/{folder}"
    r = client.post(f"{base}/qa/questions", json={"questions": [{"text": "A?"}, {"text": "B?"}, {"text": "C?"}]})
    a, b, c = [q["id"] for q in r.json()["qa"]["questions"]]

    def save_notes(text):
        store.update(folder, lambda s: setattr(s, "notes", text))

    class FakeClaude:
        def __init__(self, cfg):
            pass

        def structured(self, *, model, system, user, schema, max_tokens=None):
            def meanwhile(s):
                s.notes = "typed during the answer"
                by_id = {q.id: q for q in s.qa.questions}
                by_id[b].answer, by_id[b].status = "My own answer.", "answered"
                s.qa.questions = [by_id[a], by_id[b], Question(text="D?")]  # C deleted, D added

            store.update(folder, meanwhile)
            ids = schema["properties"]["answers"]["items"]["properties"]["id"]["enum"]
            return LLMResult(model=model, output={"answers": [{"id": i, "answer": "Model."} for i in ids]},
                             usage={"input_tokens": 1, "output_tokens": 1})

    monkeypatch.setattr(qa_router, "selected_client", FakeClaude)
    r = client.post(f"{base}/qa/answer", json={})
    assert r.status_code == 200, r.text
    saved = store.load(folder)
    assert saved.notes == "typed during the answer"
    assert [(q.text, q.answer) for q in saved.qa.questions] == [("A?", "Model."), ("B?", "My own answer."), ("D?", None)]
    assert saved.qa.usage["input_tokens"] == 1

    def slow_extract(text, cfg, **_):
        save_notes("typed during re-extract")
        return fake_extract()(text, cfg)

    monkeypatch.setattr(sessions_router, "extract", slow_extract)
    assert client.post(f"{base}/reextract", json={}).status_code == 200
    assert store.load(folder).notes == "typed during re-extract"

    client.post(f"{base}/files", files=[("files", ("resume.pdf", pdf_bytes(1, "resume"), "application/pdf"))])
    combine = FileManager.combine

    def slow_combine(self, *args):
        save_notes("typed during combine")
        return combine(self, *args)

    monkeypatch.setattr(FileManager, "combine", slow_combine)
    assert client.post(f"{base}/files/combine", json={}).status_code == 200
    saved = store.load(folder)
    assert saved.notes == "typed during combine" and saved.files.combined is not None


def test_compensation_parse_endpoint_reads_the_band_and_writes_nothing(client, env):
    r = client.post("/api/extract/compensation", json={"text": "$59,500 - $84,000", "country": "Canada"})
    assert r.status_code == 200, r.text
    assert r.json()["values"] == {"Comp_Min": 59500, "Comp_Max": 84000, "Comp_Currency": "CAD", "Comp_Period": "Year"}
    assert r.json()["notes"] == ["Currency taken from Location_Country (Canada)."]
    r = client.post("/api/extract/compensation", json={"text": "Competitive salary"})
    assert r.json()["values"] == dict.fromkeys(["Comp_Min", "Comp_Max", "Comp_Currency", "Comp_Period"])
    assert r.json()["notes"] == ["No number found in Compensation."]


def test_hand_edited_location_cells_are_normalized_and_listed_with_metros(client, session):
    url = f"/api/sessions/{session.folder}/row"
    values = {"Location_Country": "USA / Canada", "Location_Region": "ontario", "Location_City": "Woodbridge, Toronto",
              "Location_Raw": "Woodbridge, ON / remote"}
    r = client.put(url, json={"values": values, "force_columns": list(values)})
    assert r.status_code == 200, r.text
    row = r.json()["row"]
    assert (row["Location_Country"], row["Location_Region"], row["Location_City"]) == (
        "United States; Canada", "ON", "Vaughan; Toronto")
    assert row["Location_Raw"] == "Woodbridge, ON / remote"  # raw text is kept as typed
    listed = next(s for s in client.get("/api/sessions").json()["sessions"] if s["folder"] == session.folder)
    assert listed["metros"] == ["Greater Toronto Area"]


def test_pay_bands_are_created_saved_with_the_row_and_copied_by_duplicate(client, env, monkeypatch):
    toronto = {"label": "Toronto", "min": 125320, "max": 142783, "currency": "CAD", "period": "Year"}
    us = {"label": "US", "min": 97600, "max": 139000, "currency": "USD", "period": "Year"}
    monkeypatch.setattr(extract_router, "extract", fake_extract())
    payload = _payload(client)
    payload["extraction"]["pay_bands"] = [us, toronto]
    folder = client.post("/api/sessions", json=payload).json()["session"]["folder"]
    base = f"/api/sessions/{folder}"
    assert client.get(base).json()["session"]["pay_bands"] == [us, toronto]

    # Bands only: session.json changes, Excel is not needed (works while the workbook is open).
    owner = env.tracker_abs.with_name(f"~${env.tracker_abs.name}")
    owner.write_text("")
    edited = {**toronto, "min": "125k"}
    r = client.put(f"{base}/row", json={"values": {}, "pay_bands": [edited]})
    assert r.status_code == 200, r.text
    assert client.get(base).json()["session"]["pay_bands"] == [{**toronto, "min": 125000}]

    # Cells while Excel is open: the cells wait for Retry, the bands are saved now.
    r = client.put(f"{base}/row", json={"values": {"Comp_Min": 97600}, "force_columns": ["Comp_Min"], "pay_bands": [us]})
    assert r.status_code == 423
    detail = client.get(base).json()["session"]
    assert detail["pay_bands"] == [us] and detail["review"]["pending_write"]["values"] == {"Comp_Min": 97600}
    owner.unlink()

    # Cells and bands land in the same save; leaving pay_bands out keeps them.
    r = client.put(f"{base}/row", json={"values": {"Comp_Max": 139000}, "force_columns": ["Comp_Max"], "pay_bands": [us, toronto]})
    assert r.status_code == 200 and r.json()["row"]["Comp_Max"] == 139000
    client.put(f"{base}/row", json={"values": {"Comp_Min": 97600}, "force_columns": ["Comp_Min"]})
    assert client.get(base).json()["session"]["pay_bands"] == [us, toronto]

    bad = client.put(f"{base}/row", json={"values": {}, "pay_bands": [{**us, "currency": "Dollars"}]})
    assert bad.status_code == 422

    dup = client.post(f"{base}/duplicate", json={"values": {"Requisition_ID": "JR-2"}})
    assert dup.status_code == 200 and dup.json()["session"]["pay_bands"] == [us, toronto]


def test_compensation_parse_endpoint_returns_every_band(client, env):
    r = client.post("/api/extract/compensation", json={"text": "$1,000 - $2,000 USD (US); $3,000 - $4,000 CAD (Canada)"})
    assert [(b["label"], b["min"], b["currency"]) for b in r.json()["bands"]] == [("US", 1000, "USD"), ("Canada", 3000, "CAD")]
    assert "Found 2 pay bands. Press Apply on the one that applies to you." in r.json()["notes"]
    assert not any(n.startswith("Several pay bands") for n in r.json()["notes"])


def test_delete_all_inputs_and_delete_all_files_endpoints(client, session):
    base = f"/api/sessions/{session.folder}/files"
    pdf = pdf_bytes(1, "resume")

    r = client.post(base, files=[("files", ("resume.pdf", pdf, "application/pdf")), ("files", ("cover-letter.pdf", pdf, "application/pdf"))])
    assert r.status_code == 200 and len(r.json()["files"]["inputs"]) == 2
    assert client.post(f"{base}/final", json={"indices": None}).status_code == 200
    assert client.post(f"{base}/combine", json={"indices": None}).status_code == 200

    # Remove all inputs keeps finals and combined PDF.
    r = client.delete(f"{base}/inputs")
    assert r.status_code == 200
    body = r.json()["files"]
    assert body["inputs"] == []
    assert len(body["finals"]) == 2
    assert body["combined"] is not None

    # Upload three inputs, delete a subset via POST /inputs/delete.
    r = client.post(
        base,
        files=[
            ("files", ("a.pdf", pdf, "application/pdf")),
            ("files", ("b.pdf", pdf, "application/pdf")),
            ("files", ("c.pdf", pdf, "application/pdf")),
        ],
    )
    assert r.status_code == 200 and len(r.json()["files"]["inputs"]) == 3
    assert client.post(f"{base}/inputs/delete", json={"indices": []}).status_code == 400
    r = client.post(f"{base}/inputs/delete", json={"indices": [0, 2]})
    assert r.status_code == 200
    assert [i["file"] for i in r.json()["files"]["inputs"]] == ["0_b.pdf"]

    # Remove all files clears inputs, finals, and combined.
    r = client.delete(f"{base}/all")
    assert r.status_code == 200
    body = r.json()["files"]
    assert body["inputs"] == [] and body["finals"] == [] and body["combined"] is None


def test_convert_provenance_and_cycle_prevention_api(client, session):
    base = f"/api/sessions/{session.folder}/files"
    r = client.post(
        base,
        files=[
            ("files", ("resume.png", png_bytes(), "image/png")),
            ("files", ("transcript.pdf", pdf_bytes(1, "t"), "application/pdf")),
        ],
    )
    assert r.status_code == 200
    src_id = r.json()["files"]["inputs"][0]["id"]
    assert src_id

    # Convert 0_resume.png -> pdf inserts at index 1 with source_id.
    r = client.post(f"{base}/0/convert", json={"target": "pdf"})
    assert r.status_code == 200
    inputs = r.json()["files"]["inputs"]
    assert [i["file"] for i in inputs] == ["0_resume.png", "1_resume.pdf", "2_transcript.pdf"]
    assert inputs[1]["source_id"] == src_id and inputs[1]["converted_format"] == "pdf"

    # Re-converting 0_resume.png -> pdf overwrites 1_resume.pdf in place.
    pdf_id = inputs[1]["id"]
    r = client.post(f"{base}/0/convert", json={"target": "pdf"})
    assert r.status_code == 200
    inputs = r.json()["files"]["inputs"]
    assert len(inputs) == 3 and inputs[1]["id"] == pdf_id

    # Converting the derived PDF while its source exists returns 400.
    r = client.post(f"{base}/1/convert", json={"target": "png"})
    assert r.status_code == 400 and "convert 0_resume.png instead" in r.json()["detail"]

    # Deleting the source promotes the PDF and unlocks conversion again.
    r = client.delete(f"{base}/0")
    assert r.status_code == 200
    inputs = r.json()["files"]["inputs"]
    assert [i["file"] for i in inputs] == ["0_resume.pdf", "1_transcript.pdf"]
    assert inputs[0]["source_id"] is None
    assert client.post(f"{base}/0/convert", json={"target": "png"}).status_code == 200


def test_stage_history_endpoint_and_auto_append(client, session):
    folder = session.folder
    # Advancing Application_Status to a progressed stage auto-appends to stages.
    r = client.put(
        f"/api/sessions/{folder}/row",
        json={"values": {"Application_Status": "Recruiter-Screening"}, "force_columns": ["Application_Status"]},
    )
    assert r.status_code == 200
    assert len(r.json()["stages"]) == 1
    assert r.json()["stages"][0]["stage"] == "Recruiter-Screening"

    # Explicit PUT replaces stage history and shows up in GET /api/sessions for the dashboard Sankey.
    stages = [
        {"stage": "Video Upload Request", "date": "2026-11-04"},
        {"stage": "Recruiter-Screening", "date": "2026-11-10"},
        {"stage": "Technical Interview", "date": None},
    ]
    r = client.put(f"/api/sessions/{folder}/stages", json={"stages": stages})
    assert r.status_code == 200
    assert r.json() == stages

    listed = client.get("/api/sessions").json()["sessions"]
    match = next(s for s in listed if s["folder"] == folder)
    assert match["stages"] == stages

    # Invalid date is rejected.
    bad = client.put(f"/api/sessions/{folder}/stages", json={"stages": [{"stage": "Final Round", "date": "not-a-date"}]})
    assert bad.status_code == 422

    # Re-applying archives stages into session.reapply.previous_stages and clears active stages.
    client.put(
        f"/api/sessions/{folder}/row",
        json={"values": {"Applied_Date": "2026-10-01"}, "force_columns": ["Applied_Date"]},
    )
    re = client.post(f"/api/sessions/{folder}/reapply", json={"date": "2026-12-20"})
    assert re.status_code == 200, re.text
    detail = client.get(f"/api/sessions/{folder}").json()["session"]
    assert detail["stages"] == []
    assert detail["reapply"]["previous_stages"] == stages


def test_manual_no_posting_referral_and_time_metrics_flag(client, env):
    payload = {
        "posting_text": "",
        "posting_url": None,
        "extraction": {"values": {"Organization": "Freedom Mobile", "Position_Title": "QA Engineer"}},
        "manual": {"Referred": "Yes", "Referrer_Name": "Shadman Ahmed", "Found_From": "Referral"},
        "exclude_time_metrics": True,
    }
    r = client.post("/api/sessions", json=payload)
    assert r.status_code == 200, r.text
    folder = r.json()["session"]["folder"]
    assert r.json()["session"]["exclude_time_metrics"] is True
    assert r.json()["session"]["posting"]["hash"] is None

    # A second no-posting application is not false-flagged as a duplicate.
    payload2 = {
        "posting_text": "",
        "posting_url": None,
        "extraction": {"values": {"Organization": "Faire", "Position_Title": "Data Engineer"}},
        "manual": {"Referred": "Yes", "Referrer_Name": "Uzair Khan"},
    }
    r2 = client.post("/api/sessions", json=payload2)
    assert r2.status_code == 200, r2.text

    # Toggle exclude_time_metrics via PUT /flags and check GET /sessions.
    toggled = client.put(f"/api/sessions/{folder}/flags", json={"exclude_time_metrics": False})
    assert toggled.status_code == 200 and toggled.json()["exclude_time_metrics"] is False
    listed = {s["folder"]: s for s in client.get("/api/sessions").json()["sessions"]}
    assert listed[folder]["exclude_time_metrics"] is False
    assert listed[folder]["row"]["Referred"] == "Yes"
    assert listed[folder]["row"]["Referrer_Name"] == "Shadman Ahmed"


def test_open_folder_endpoint(client, session, monkeypatch):
    monkeypatch.setenv("HTP_NO_REVEAL", "1")
    r = client.post(f"/api/sessions/{session.folder}/open-folder")
    assert r.status_code == 200
    assert r.json()["path"].endswith(session.folder)
    assert client.post("/api/sessions/does-not-exist/open-folder").status_code == 404
