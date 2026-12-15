"""Project rules that used to live only in CLAUDE.md / .cursor/rules, now checked.

Each test names the rule it enforces. A failure message says what to do, so the
rule does not need to be repeated in prose.
"""
from __future__ import annotations

import ast
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.columns import ENGINE_COLUMNS, EXTRACTED_COLUMNS, MANUAL_COLUMNS, REAPPLIED_COLUMN
from backend.jev.questions import CHOICE_COLUMNS, DOC_NOULS, EXISTENCE, QUESTIONS
from backend.jev.derive import derive
from backend.config import JevSettings
from backend.llm.schema_builder import build_schema
from backend.pipeline import extract
from backend.qa import answer as qa_answer
from backend.qa.answer import answer_questions
from backend.sessions.models import Limit, Question
from scripts.dev.fixtures import HEADERS

from .test_sandbox import fake  # noqa: F401  (fixture: fake providers on a local port)

REPO = Path(__file__).resolve().parents[1]
PY_DIRS = ("backend", "scripts")


def _py_files(*dirs: str) -> list[Path]:
    return [p for d in dirs for p in (REPO / d).rglob("*.py") if "__pycache__" not in p.parts]


def _calls(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield node


def _kw(call: ast.Call, name: str) -> bool:
    return any(k.arg == name for k in call.keywords)


def _mode(call: ast.Call, position: int) -> str | None:
    for k in call.keywords:
        if k.arg == "mode" and isinstance(k.value, ast.Constant):
            return k.value.value
    if len(call.args) > position and isinstance(call.args[position], ast.Constant):
        return call.args[position].value
    return None


def test_text_io_declares_utf8_encoding():
    """Windows defaults to cp1252: every text open/read/write names its encoding."""
    offenders = []
    for path in _py_files(*PY_DIRS):
        for call in _calls(path):
            func = call.func
            if isinstance(func, ast.Name) and func.id == "open":
                text = "b" not in (_mode(call, 1) or "r")
            elif isinstance(func, ast.Attribute) and func.attr in ("read_text", "write_text"):
                text = True
            elif (
                isinstance(func, ast.Attribute) and func.attr == "open"
                and isinstance(func.value, (ast.Name, ast.Attribute, ast.Call))
                and _mode(call, 0) is not None
            ):  # Path.open("w") etc.; library .open(path) calls pass a path, not a mode
                text = "b" not in _mode(call, 0)
            else:
                continue
            if text and not _kw(call, "encoding"):
                offenders.append(f"{path.relative_to(REPO)}:{call.lineno}")
    assert not offenders, "Pass encoding='utf-8' (config files: 'utf-8-sig') at: " + ", ".join(offenders)


def test_only_config_loads_dotenv():
    """Secrets come from ``config.api_key`` / the environment; nothing else reads .env."""
    offenders = []
    for path in _py_files(*PY_DIRS):
        if path == REPO / "backend" / "config.py":
            continue
        src = path.read_text(encoding="utf-8")
        if "load_dotenv" in src or '".env"' in src or "'.env'" in src:
            offenders.append(str(path.relative_to(REPO)))
    assert not offenders, f"Only backend/config.py may load .env: {offenders}"


def test_provider_sdks_are_imported_lazily():
    """`import backend.main` must not import provider SDKs (CLI start-up, --no-llm)."""
    code = (
        "import sys, backend.main, backend.run;"
        "print([m for m in ('anthropic', 'openai') if m in sys.modules])"
    )
    env = {**os.environ, "HTP_CONFIG": os.environ["HTP_CONFIG"]}
    out = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]", f"Import these inside the client class instead: {out.stdout.strip()}"


def test_routers_change_sessions_only_through_store_update():
    """Routers must not call ``store.save``: ``SessionStore.update`` reloads first, so a
    slow request cannot undo fields another request saved meanwhile."""
    offenders = []
    for path in _py_files("backend/api"):
        for call in _calls(path):
            if isinstance(call.func, ast.Attribute) and call.func.attr == "save":
                offenders.append(f"{path.relative_to(REPO)}:{call.lineno}")
    assert not offenders, "Use SessionStore.update(folder, mutate) instead of save() at: " + ", ".join(offenders)


def _walk_schema(node, path="$"):
    if isinstance(node, dict):
        yield path, node
        for key, value in node.items():
            yield from _walk_schema(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _walk_schema(value, f"{path}[{i}]")


def _assert_structured_output_safe(schema: dict) -> None:
    for where, node in _walk_schema(schema):
        assert "maxItems" not in node, f"{where}: structured outputs reject maxItems; cap in code instead"
        assert node.get("minItems", 0) in (0, 1), f"{where}: only minItems 0 or 1 is accepted"
        if node.get("type") == "object" and "properties" in node:
            assert node.get("additionalProperties") is False, f"{where}: needs additionalProperties: false"
            assert set(node.get("required", [])) == set(node["properties"]), f"{where}: every property must be required"


def test_extraction_and_qa_schemas_are_structured_output_safe():
    everything = derive({}, JevSettings())  # no Jev answers: every field is asked
    _assert_structured_output_safe(build_schema(everything))
    _assert_structured_output_safe(qa_answer._schema(["q1", "q2"]))


def test_claude_requests_send_no_sampling_parameters(env, monkeypatch):
    """claude-haiku-5-5 rejects temperature / top_p / top_k with HTTP 400."""
    import anthropic

    from backend.llm.client import ClaudeClient

    sent: list[dict] = []

    def create(**kwargs):
        sent.append(kwargs)
        block = SimpleNamespace(type="text", text=json.dumps({"answers": []}))
        return SimpleNamespace(content=[block], model=kwargs["model"], stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1, model_dump=lambda: {}))

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda **_: SimpleNamespace(messages=SimpleNamespace(create=create)))
    try:
        ClaudeClient(env).structured(model="m", system="s", user="u", schema=qa_answer._schema(["q1"]))
    except Exception:  # response parsing is not under test; the request is
        pass
    assert sent, "ClaudeClient.structured did not call messages.create"
    assert not {"temperature", "top_p", "top_k"} & set(sent[0]), "Do not send sampling parameters to Claude"


def test_jev_nouls_carry_true_and_false_criteria():
    for key, q in QUESTIONS.items():
        if q["type"] == "noul":
            assert {"true", "false"} <= set(q["criteria"]), f"{key}: nouls need criteria.true and criteria.false"


def test_jev_question_mappings_point_at_real_questions_and_columns():
    columns = set(EXTRACTED_COLUMNS)
    for key in [*EXISTENCE, *DOC_NOULS, *CHOICE_COLUMNS]:
        assert key in QUESTIONS, f"{key} is mapped but not in QUESTIONS"
    for key, (column, *_rest) in CHOICE_COLUMNS.items():
        assert column in columns, f"{key} maps to unknown column {column}"


def test_tracker_column_registry_matches_synthetic_tracker():
    """A new tracker column goes into backend/columns.py and scripts/dev/fixtures.py together
    (and usually a migration in scripts/one_time/ for the real workbook)."""
    registry = set(EXTRACTED_COLUMNS) | set(MANUAL_COLUMNS) | set(ENGINE_COLUMNS)
    assert registry == set(HEADERS), (
        f"only in columns.py: {sorted(registry - set(HEADERS))}; only in fixtures.py: {sorted(set(HEADERS) - registry)}"
    )
    assert REAPPLIED_COLUMN in MANUAL_COLUMNS


SECRET = "ZQX-PRIVATE-7731"


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
def test_logs_never_contain_posting_context_or_answers(fake, session, caplog, provider):  # noqa: F811
    """Posting text, candidate context and answers must never reach a log record."""
    caplog.set_level(logging.DEBUG)
    fake.llm.extract_provider = provider
    fake.candidate_context_abs.write_text(f"Context {SECRET} line.\n", encoding="utf-8")
    from scripts.dev.sandbox import posting

    text = posting("Backend Developer", "Northwind", "NW-1") + f"\nCulture: {SECRET}\n"
    extract(text, fake)
    for marker in ("[[fail:llm]]", "[[fail:jev]]"):
        try:
            extract(text + marker, fake)
        except Exception:
            pass
    session.qa.questions = [Question(text=f"Why us? {SECRET}", limit=Limit(unit="words", value=3))]
    from backend.llm.client import selected_client

    run = answer_questions(session, fake, selected_client(fake))
    answers = [q.answer for q in run.answered if q.answer]
    own = [r for r in caplog.records if r.name.startswith("htp")]  # third-party DEBUG output is off in the app
    leaked = [r.getMessage() for r in own if SECRET in r.getMessage()]
    leaked += [r.getMessage() for r in own for a in answers if len(a) > 12 and a in r.getMessage()]
    assert not leaked, f"Private text reached the log: {leaked[:3]}"


def _tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True,
                         text=True, encoding="utf-8", check=True).stdout.splitlines()
    return [f for f in out if (REPO / f).is_file() and not f.startswith(("evals/", "frontend/dist/", "JobHunting/"))]


# Not in git on purpose: answers.md is written into application folders at runtime;
# CLAUDE.local.md is an optional, gitignored file of machine-specific agent notes.
RUNTIME_DOCS = {"answers.md", "CLAUDE.local.md"}


def test_doc_references_resolve():
    """Rule: code and docs never point at a doc that doesn't exist (pruned docs leave dangling pointers)."""
    import re

    files = _tracked_files()
    names = {Path(f).name for f in files} | RUNTIME_DOCS
    bad = []
    for rel in files:
        if not rel.endswith((".py", ".ts", ".vue", ".mjs", ".md", ".mdc")):
            continue
        text = (REPO / rel).read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"(?<![\w/.:-])([\w./-]*[A-Za-z]\w*\.(?:md|mdc))\b", text):
            if Path(m.group(1)).name not in names:
                bad.append(f"{rel}: {m.group(1)}")
        if rel.endswith(".md"):  # relative markdown links
            for m in re.finditer(r"\]\(([^)#\s]+)(?:#[^)]*)?\)", text):
                target = m.group(1)
                if "://" in target or target.startswith("mailto:"):
                    continue
                if not (REPO / Path(rel).parent / target).exists():
                    bad.append(f"{rel}: link {target}")
    assert not bad, "Dangling doc references; drop the pointer or restore the file:\n" + "\n".join(bad)


def test_manual_columns_never_reach_jev_or_the_llm():
    """Rule: the columns the user fills by hand are never asked of Jev or extracted by the LLM."""
    norm = lambda name: name.replace("_", "").casefold()  # noqa: E731  schema fields are snake_case
    manual = {norm(c) for c in MANUAL_COLUMNS}
    schema = build_schema(derive({}, JevSettings()))  # no Jev answers: every gated field is present
    in_schema = [f for f in schema["properties"] if norm(f) in manual]
    in_jev = [col for col, _, _ in CHOICE_COLUMNS.values() if norm(col) in manual]
    in_jev += [f for f in EXISTENCE.values() if norm(f) in manual]
    assert not in_schema + in_jev, f"Manual columns must stay out of Jev and the LLM schema: {in_schema + in_jev}"


def test_status_options_keep_the_values_the_engine_writes():
    """Rule: new rows default to Not Applied / Pending, and the Ghosted rule reads Applied + Pending and
    writes Ghosted, so the shipped dropdowns must keep those values."""
    from backend.columns import DEFAULT_OPTIONS
    from backend.excel.tracker import NEW_ROW_DEFAULTS

    needed = {"Application_Status": {"Applied", NEW_ROW_DEFAULTS["Application_Status"]},
              "Outcome": {"Ghosted", NEW_ROW_DEFAULTS["Outcome"]}}
    missing = {col: sorted(vals - set(DEFAULT_OPTIONS[col])) for col, vals in needed.items()}
    assert not any(missing.values()), f"Keep these options; the tracker engine writes or reads them: {missing}"
