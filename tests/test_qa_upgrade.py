"""Tests for Q&A Bank, Plan B similarity/PII, Plan C Ollama review, per-task routing, and salary research."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.config import TaskRoute
from backend.llm.client import LLMResult, OllamaClient, ollama_status
from backend.main import app
from backend.qa.answer import answer_questions
from backend.qa.bank import PIITermsStore, QABankStore
from backend.qa.pii import review_for_bank, scan_pii
from backend.qa.salary import answer_salary_expectation, is_salary_question
from backend.qa.similarity import find_similar, select_bank_context
from backend.sessions.models import Limit, Question

from .test_sandbox import fake  # noqa: F401


@pytest.fixture
def client(env):
    with TestClient(app) as c:
        yield c


def test_per_task_model_routing_and_ollama_client(fake):  # noqa: F811
    fake.ollama.base_url = fake.jev.base_url
    fake.routing.extraction = TaskRoute(provider="openai", model="gpt-6-luna")
    fake.routing.reextraction = TaskRoute(provider="anthropic", model="claude-haiku-5-5")
    fake.routing.qa = TaskRoute(provider="ollama", model="qwen3.5:9b")
    assert fake.resolve_task("extraction") == ("openai", "gpt-6-luna")
    assert fake.resolve_task("reextraction") == ("anthropic", "claude-haiku-5-5")
    assert fake.resolve_task("qa") == ("ollama", "qwen3.5:9b")
    assert fake.resolve_task("qa_review") == ("ollama", "qwen3.5:9b")

    st = ollama_status(fake, force=True)
    assert st["reachable"] is True and "qwen3.5:9b" in st["models"]

    res = OllamaClient(fake).structured(
        model="qwen3.5:9b",
        system="Return JSON",
        user="- id: q1\n  question: Why?\n  limit: no limit",
        schema={
            "type": "object",
            "properties": {
                "answers": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"id": {"type": "string", "enum": ["q1"]}, "answer": {"type": "string"}},
                        "required": ["id", "answer"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["answers"],
            "additionalProperties": False,
        },
    )
    assert res.output["answers"][0]["id"] == "q1"
    assert res.usage["input_tokens"] > 0


def test_pii_scanner_respects_separated_url_and_category_toggles(env):
    env.candidate_name = "Jane Sample"
    env.candidate_location = "Toronto, ON, Canada"
    PIITermsStore(env.pii_terms_abs).set_terms(["SecretProjectX"])

    text = (
        "I am Jane Sample (jane@example.com, 416-555-0199) living at 123 King Street, M5V 2T6 in Toronto. "
        "Reached 0.745 mAP@0.5 at Toronto Metropolitan University on 2026-05-04 as a Canadian citizen. "
        "Code: https://github.com/jane/app Portfolio: https://janesample.dev "
        "LinkedIn: https://linkedin.com/in/jane Drive: https://drive.google.com/file/d/abc/view "
        "Reviewed by Dr. John Doe on SecretProjectX."
    )
    res = scan_pii(text, env)
    out = res.redacted_text
    # Default ON
    assert "[NAME]" in out and "Jane Sample" not in out
    assert "[EMAIL]" in out and "jane@example.com" not in out
    assert "[PHONE]" in out and "416-555-0199" not in out
    assert "[ADDRESS]" in out and "[POSTAL_CODE]" in out
    assert "[LINKEDIN_URL]" in out and "linkedin.com" not in out
    assert "[DRIVE_URL]" in out and "drive.google.com" not in out
    assert "[PERSON_NAME]" in out and "Dr. John Doe" not in out
    assert "[REDACTED]" in out and "SecretProjectX" not in out
    # Must NOT false-positive metric mAP@0.5 as email!
    assert "mAP@0.5" in out
    # Default OFF (allowed for user): GitHub, portfolio, dates, legal/visa, school, city
    assert "https://github.com/jane/app" in out
    assert "https://janesample.dev" in out
    assert "Toronto Metropolitan University" in out
    assert "2026-05-04" in out
    assert "Canadian citizen" in out
    assert "Toronto" in out

    # Now flip separated toggles ON and confirm they redact too
    env.qa.pii.github_url = True
    env.qa.pii.portfolio_url = True
    env.qa.pii.school_names = True
    env.qa.pii.specific_dates = True
    env.qa.pii.legal_visa = True
    env.qa.pii.city_location = True
    out2 = scan_pii(text, env).redacted_text
    assert "[GITHUB_URL]" in out2 and "[PORTFOLIO_URL]" in out2
    assert "[SCHOOL]" in out2 and "[DATE]" in out2 and "[WORK_AUTH]" in out2 and "[CITY]" in out2


def test_bank_crud_similarity_and_fastembed_fallback(env, monkeypatch):
    store = QABankStore(env.qa_bank_abs)
    e1 = store.add_or_update(
        question="What AI coding tools do you use?",
        answer="Cursor and Claude Code daily with thorough review.",
        voice_sample=True,
        tags=["ai", "voice"],
        source_folder="F1",
        source_question_id="q1",
    )
    e2 = store.add_or_update(
        question="Describe a Docker or cloud project.",
        answer="Containerized four backend services with Docker and FastAPI.",
        voice_sample=False,
        tags=["docker"],
    )
    # Upsert same source updates existing rather than duplicating
    e1_upd = store.add_or_update(
        question="What AI coding tools do you use?",
        answer="Cursor, Claude Code, and Codex with intensive review.",
        voice_sample=True,
        source_folder="F1",
        source_question_id="q1",
    )
    assert e1_upd.id == e1.id and len(store.list_entries()) == 2

    # Similarity ranking (TF-IDF)
    entries = store.list_entries()
    sim = find_similar("How do you use Claude Code and Cursor?", entries, env)
    assert sim.backend_used == "tfidf" and sim.fallback_reason is None
    assert sim.matches[0].entry.id == e1.id

    # Force fastembed backend with a failing loader -> must visibly fall back to TF-IDF
    env.qa.similarity_backend = "fastembed"
    import backend.qa.similarity as sim_mod

    monkeypatch.setattr(sim_mod, "_get_fastembed_model", lambda _name: (_ for _ in ()).throw(RuntimeError("offline")))
    sim_fb = find_similar("Docker backend services", entries, env)
    assert sim_fb.backend_used == "tfidf"
    assert sim_fb.fallback_reason and "fastembed" in sim_fb.fallback_reason
    assert sim_fb.matches[0].entry.id == e2.id

    # Context selection injects both voice sample and relevant factual entry
    sel = select_bank_context(["Tell me about Docker containers"], entries, env)
    assert [e.id for e in sel.voice_entries] == [e1.id]
    assert [e.id for e in sel.factual_entries] == [e2.id]
    assert sel.fallback_reason


def test_plan_b_and_plan_c_review_with_ollama_and_fallback(fake):  # noqa: F811
    store = QABankStore(fake.qa_bank_abs)
    store.add_or_update(question="What AI tools do you use?", answer="Cursor daily.", voice_sample=True)
    entries = store.list_entries()

    # Plan B (default)
    r_b = review_for_bank(
        question="What AI tools do you use?",
        answer="Email me at user@example.com — I use Cursor.",
        entries=entries,
        cfg=fake,
        mode_override="plan_b",
    )
    assert r_b.mode_used == "plan_b"
    assert "[EMAIL]" in r_b.redacted_answer and "user@example.com" not in r_b.redacted_answer
    assert r_b.similar and r_b.review_fallback_reason is None

    # Plan C when Ollama is unreachable -> visible fallback to Plan B
    fake.ollama.base_url = "http://127.0.0.1:9"
    r_fb = review_for_bank(
        question="What AI tools do you use?",
        answer="Reach me at user@example.com.",
        entries=entries,
        cfg=fake,
        mode_override="plan_c",
    )
    assert r_fb.mode_used == "plan_b"
    assert r_fb.review_fallback_reason and "Plan B" in r_fb.review_fallback_reason

    # Plan C when Ollama is reachable -> succeeds via Ollama
    fake.ollama.base_url = fake.jev.base_url
    r_c = review_for_bank(
        question="What are your salary expectations?",
        answer="Contact me at user@example.com for $100k.",
        entries=entries,
        cfg=fake,
        mode_override="plan_c",
    )
    assert r_c.mode_used == "plan_c" and r_c.review_fallback_reason is None
    assert "[EMAIL]" in r_c.redacted_answer
    assert r_c.job_coupled is True


def test_answer_questions_injects_voice_and_bank_context(env, session):
    QABankStore(env.qa_bank_abs).add_or_update(
        question="What project are you proud of?",
        answer="Resumate is my privacy-first resume tool.",
        voice_sample=True,
    )
    QABankStore(env.qa_bank_abs).add_or_update(
        question="How many years of Python experience?",
        answer="Python: 4 years.",
        voice_sample=False,
    )
    session.qa.questions = [Question(id="q1", text="How many years of Python experience do you have?")]

    captured: list[str] = []

    class SpyClient:
        def structured(self, *, model, system, user, schema, max_tokens=None):
            captured.append(user)
            return LLMResult(model=model, output={"answers": [{"id": "q1", "answer": "4 years of Python."}]})

    run = answer_questions(session, env, SpyClient(), organization="Acme", title="Dev")  # type: ignore[arg-type]
    assert run.voice_samples_used == 1 and run.bank_entries_used == 1
    assert "VOICE SAMPLES" in captured[0] and "Resumate" in captured[0]
    assert "CURATED PAST Q/A BANK" in captured[0] and "Python: 4 years." in captured[0]


def test_salary_expectation_posted_first_then_research_and_apply_estimate(fake, session):  # noqa: F811
    assert is_salary_question("What are your annual salary expectations?")
    assert not is_salary_question("Tell us about a Python project.")

    # Default research=False uses posted pay band with 0 API calls
    posted = answer_salary_expectation(
        session,
        {"Comp_Min": 140000, "Comp_Max": 160000, "Comp_Currency": "CAD", "Comp_Period": "Year", "Comp_Source": "Posted"},
        fake,
        limit=Limit(unit="words", value=40),
        research=False,
    )
    assert posted.source == "posted" and posted.min == 140000 and posted.max == 160000
    assert "$140,000" in posted.suggested_answer and not posted.web_search_used

    # Independent research (research=True) calls remote provider with web_search
    researched = answer_salary_expectation(session, session.review.values, fake, research=True)
    assert researched.source == "researched" and researched.web_search_used is True
    assert researched.min == 95000 and researched.max == 115000 and researched.sources

    # Web-search failure falls back visibly to model knowledge
    session.posting.text += "\n[[fail:websearch]]"
    fallback = answer_salary_expectation(session, session.review.values, fake, research=True)
    assert fallback.source == "researched" and fallback.web_search_used is False
    assert fallback.fallback_reason and "Web search unavailable" in fallback.fallback_reason


def test_qa_bank_and_salary_api_endpoints(client, fake, session):  # noqa: F811
    # Upsert bank entry + list + update + delete
    r = client.post("/api/qa-bank/entries", json={
        "question": "What AI tools do you use?",
        "answer": "Cursor and Claude Code.",
        "voice_sample": True,
        "tags": ["ai"],
        "source_folder": session.folder,
        "source_question_id": "q1",
    })
    assert r.status_code == 200, r.text
    eid = r.json()["id"]

    bank = client.get("/api/qa-bank").json()
    assert len(bank["entries"]) == 1 and bank["entries"][0]["voice_sample"] is True

    # Review endpoint (Plan B)
    rev = client.post("/api/qa-bank/review", json={
        "question": "What AI tools do you use?",
        "answer": "Email me at test@example.com; I use Cursor.",
        "mode": "plan_b",
    })
    assert rev.status_code == 200 and "[EMAIL]" in rev.json()["redacted_answer"]

    # Custom PII terms
    tr = client.put("/api/qa-bank/pii-terms", json={"terms": ["MySecretHandle", "MySecretHandle"]})
    assert tr.status_code == 200 and tr.json()["pii_terms"] == ["MySecretHandle"]

    # Salary posted -> research -> apply estimate
    s_post = client.post(f"/api/sessions/{session.folder}/qa/salary", json={"research": False})
    assert s_post.status_code == 200 and s_post.json()["source"] == "none"  # no Comp_Min set yet on sample_extraction

    s_res = client.post(f"/api/sessions/{session.folder}/qa/salary", json={"research": True})
    assert s_res.status_code == 200 and s_res.json()["source"] == "researched"

    ap = client.post(f"/api/sessions/{session.folder}/qa/salary/apply-estimate", json={
        "min": 95000, "max": 115000, "currency": "CAD", "period": "Year",
    })
    assert ap.status_code == 200, ap.text
    assert ap.json()["row"]["Comp_Source"] == "Estimated" and ap.json()["row"]["Comp_Min"] == 95000

    # Delete bank entry
    dl = client.delete(f"/api/qa-bank/entries/{eid}")
    assert dl.status_code == 200 and dl.json()["entries"] == []
