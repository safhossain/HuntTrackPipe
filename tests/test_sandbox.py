"""The sandbox's fake providers must keep satisfying the real clients."""
from __future__ import annotations

import pytest

from backend.llm.client import LLMError, claude_credit_low, openai_credit_low, selected_client
from backend.pipeline import extract
from backend.qa.answer import answer_questions
from backend.sessions.models import Limit, Question
from scripts.dev import fake_providers
from scripts.dev.sandbox import posting, prepare_dir

from .conftest import POSTING


@pytest.fixture
def fake(env, monkeypatch):
    server = fake_providers.start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    for name, value in fake_providers.provider_env(url).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    env.jev.base_url = url
    yield env
    server.shutdown()


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
def test_real_clients_extract_and_answer(fake, session, provider):
    fake.llm.extract_provider = provider
    ex = extract(posting("Backend Developer", "Northwind", "NW-1"), fake)
    assert ex.values["Requisition_ID"] == "NW-1"
    assert ex.values["Organization"] == "Northwind"
    assert ex.values["Work_Mode"] == "Hybrid"
    assert ex.values["Role_Category"] == "Backend"

    session.qa.questions = [Question(text="Why us?", limit=Limit(unit="words", value=5))]
    run = answer_questions(session, fake, selected_client(fake))
    assert len(run.answered) == 1 and len(run.answered[0].answer.split()) <= 5


@pytest.mark.parametrize("extra, role", [
    ("This is a general application to our talent pool.", "Talent Pool"),
    ("You will work as a forward-deployed engineer with clients.", "Solutions / Customer Engineering"),
    ("You will build apps on ServiceNow.", "Enterprise Platforms / Low-code"),
])
def test_fake_classifies_new_role_categories(fake, extra, role):
    ex = extract(posting("Developer", "Northwind", "NW-2", extra), fake)
    assert ex.values["Role_Category"] == role


@pytest.mark.parametrize("url, expected", [
    ("https://omers.wd3.myworkdayjobs.com/en-US/Careers/job/JR-8654", "Workday"),
    ("https://jobs.ashbyhq.com/acme/12345", "AshbyHQ"),
    ("https://job-boards.greenhouse.io/acme/jobs/12345", "Greenhouse"),
    ("https://apply.workable.com/acme/j/ABC123/", "Workable"),
    ("https://acme.bamboohr.com/careers/42", "BambooHR"),
    ("https://jobs.lever.co/acme/abc-123", "Lever"),
    ("https://careers.acme.com/jobs/123", None),
    (None, None),
])
def test_fake_classifies_applied_through_from_url(fake, url, expected):
    ex = extract(posting("Backend Developer", "Northwind", "NW-3"), fake, posting_url=url)
    assert ex.derived.direct_values.get("Applied_Through") == expected
    assert "Applied_Through" not in ex.values  # stays a manual column
    if url:
        assert "applied_through" in ex.jev.answers
    else:
        assert "applied_through" not in ex.jev.answers


@pytest.mark.parametrize("provider, credit_low", [("anthropic", claude_credit_low), ("openai", openai_credit_low)])
def test_markers_force_failures(fake, provider, credit_low):
    fake.llm.extract_provider = provider
    with pytest.raises(LLMError):
        extract(POSTING + "[[fail:llm]]", fake)
    assert not credit_low(fake)
    with pytest.raises(LLMError):
        extract(POSTING + "[[credit]]", fake)
    assert credit_low(fake)


def test_prepare_dir_only_deletes_its_own_folder(tmp_path):
    other = tmp_path / "data"
    other.mkdir()
    (other / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        prepare_dir(other, keep=False)
    assert (other / "keep.txt").exists()

    box = tmp_path / "box"
    assert prepare_dir(box, keep=False)
    (box / "htp.config.json").write_text("{}", encoding="utf-8")
    assert not prepare_dir(box, keep=True)
    assert prepare_dir(box, keep=False) and not (box / "htp.config.json").exists()
