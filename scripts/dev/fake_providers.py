"""Local stand-in for Jev, Claude and OpenAI.

The real clients talk to it over HTTP, so their request building and response
parsing run unchanged; only the base URL differs. Answers come from simple
pattern matching on the posting, so the same input always gives the same output.

Markers placed anywhere in a posting or question force a behaviour:
  [[fail:jev]]  Jev returns HTTP 400
  [[fail:llm]]  Claude / OpenAI return HTTP 400
  [[credit]]    Claude / OpenAI report exhausted credits
  [[slow:8]]    Claude / OpenAI wait 8 seconds before answering
  [[long]]      application answers ignore their length limit
"""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_SUBROLES = ("Python", "FastAPI", "React", "Vue", "TypeScript", "Java", "Kubernetes", "AWS", "Azure", "SQL", "Power BI")

# First match wins, so the narrower buckets come first.
_ROLE_CATEGORIES = (
    ("talent_pool", r"talent pool|candidate pool|general application"),
    ("solutions_engineering", r"solutions engineer|forward[- ]deployed"),
    ("enterprise_platforms", r"salesforce|servicenow|power platform"),
    ("fullstack", r"full[- ]?stack"),
    ("frontend", r"front[- ]?end"),
    ("backend", r"back[- ]?end"),
    ("data_engineering", r"data engineer"),
    ("data_analytics", r"data analyst|business intelligence"),
    ("applied_ai", r"\bLLM\b|applied AI"),
    ("ai_ml", r"machine learning"),
    ("devops_sre", r"devops|\bSRE\b"),
    ("cybersecurity", r"security"),
    ("qa_testing", r"\bQA\b|quality assurance"),
)


def _find(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text, re.I | re.M)
    return m.group(1).strip() if m else None


def parse_posting(text: str) -> dict[str, Any]:
    """What this fake "extracts". Keys match the LLM schema field names."""
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    title, _, org_from_title = first.partition(" - ")
    location = _find(r"^Location:\s*(.+)$", text)
    city, _, country = (location or "").partition(",")
    work_mode = next(
        (v for p, v in ((r"hybrid", "Hybrid"), (r"remote", "Remote"), (r"on[- ]?site|in[- ]office", "In-person"))
         if re.search(p, text, re.I)),
        None,
    )
    employment = next(
        (v for p, v in ((r"co-?op", "co_op"), (r"\bintern", "internship"), (r"contract", "contract"),
                        (r"part[- ]time", "part_time"), (r"full[- ]time", "full_time"))
         if re.search(p, text, re.I)),
        None,
    )
    return {
        "requisition_id": _find(r"(?:Req(?:uisition)?|Job|Reference)\s*(?:ID|#)\s*:\s*([\w-]+)", text),
        "organization": _find(r"^Company:\s*(.+)$", text) or org_from_title.strip() or None,
        "position_title": title.strip() or None,
        "location_country": country.strip() or None,
        "location_city": city.strip() or None,
        "location_region": [],
        "location_raw": location,
        "compensation": _find(r"^(?:Salary|Pay|Compensation):?\s*(.*\d.*?)\.?$", text),
        "deadline": _find(r"Apply by\s*(\d{4}-\d{2}-\d{2})", text),
        "recruiter_name": _find(r"^Contact:\s*([^,\n]+)", text),
        "recruiter_contact": _find(r"([\w.+-]+@[\w-]+\.[\w.]+)", text),
        "subrole_categories": [s for s in _SUBROLES if re.search(rf"\b{re.escape(s)}\b", text, re.I)][:3],
        "position_level": _find(r"\b(Intern|Junior|Intermediate|Senior|Staff|Lead)\b", text),
        "work_mode": work_mode,
        "employment_type": employment,  # Jev choice key
    }


# -- Jev ----------------------------------------------------------------------

_WORK_MODE_KEYS = {"In-person": "in_person", "Hybrid": "hybrid", "Remote": "remote"}

_APPLIED_THROUGH_URL_PATTERNS = (
    ("workday", r"myworkdayjobs\.com"),
    ("ashbyhq", r"ashbyhq\.com"),
    ("greenhouse", r"greenhouse\.io"),
    ("workable", r"workable\.com"),
    ("bamboohr", r"bamboohr\.com"),
    ("lever", r"lever\.co"),
)


def jev_answers(posting: str, questions: dict[str, dict], posting_url: str | None = None) -> dict[str, dict]:
    found = parse_posting(posting)
    docs = {"cover_letter": r"cover letter", "transcript": r"transcript", "portfolio": r"portfolio",
            "references": r"references"}

    def noul(yes: Any) -> dict:
        return {"type": "noul", "noul": 0.95 if yes else 0.05}

    def choice(value: str | None, fallback: str) -> dict:
        # A low confidence makes the app ask the LLM instead, as with the real service.
        return {"type": "choice", "choice": value or fallback, "confidence": 0.95 if value else 0.4}

    out: dict[str, dict] = {}
    for key in questions:
        if key == "is_job_posting":
            out[key] = noul(re.search(r"hiring|responsibilit|apply|salary", posting, re.I))
        elif key.startswith("has_"):
            out[key] = noul(found.get(key.removeprefix("has_")))
        elif key.startswith("requires_"):
            out[key] = noul(re.search(docs[key.removeprefix("requires_")], posting, re.I))
        elif key == "work_mode":
            out[key] = choice(_WORK_MODE_KEYS.get(found["work_mode"]), "unknown")
        elif key == "employment_type":
            out[key] = choice(found["employment_type"], "unknown")
        elif key == "upload_mode":
            mode = ("single_combined_file" if re.search(r"single (combined )?file|one file", posting, re.I)
                    else "separate_uploads" if re.search(r"separate", posting, re.I) else None)
            out[key] = choice(mode, "not_stated")
        elif key == "role_category":
            role = next((k for k, p in _ROLE_CATEGORIES if re.search(p, posting, re.I)), None)
            out[key] = choice(role, "other_tech")
        elif key == "applied_through":
            url_text = (posting_url or "").strip()
            ats = next((k for k, p in _APPLIED_THROUGH_URL_PATTERNS if re.search(p, url_text, re.I)), None)
            out[key] = choice(ats, "unknown")
    return out


# -- LLM ----------------------------------------------------------------------


def _answer(question: str, limit: tuple[int, str] | None, long: bool) -> str:
    text = f"This is a sandbox answer to the question: {question} It is generated locally and says nothing real."
    if long:
        return " ".join([text] * 6)
    if limit is None:
        return text
    value, unit = limit
    return " ".join(text.split()[:value]) if unit == "words" else text[:value].rstrip()


def llm_output(user: str, schema: dict[str, Any], long: bool = False) -> dict[str, Any]:
    """JSON matching ``schema`` for extraction, Q&A, Q&A bank review, or salary research."""
    props = schema["properties"]
    if list(props) == ["answers"]:
        ids = props["answers"]["items"]["properties"]["id"]["enum"]
        answers = []
        for qid in ids:
            block = re.search(rf"- id: {re.escape(qid)}\n  question: (.*)\n  limit: (.*)", user)
            question, limit_text = (block.group(1), block.group(2)) if block else ("", "")
            m = re.match(r"max (\d+) (char|word)", limit_text)
            limit = (int(m.group(1)), "words" if m.group(2) == "word" else "chars") if m else None
            answers.append({"id": qid, "answer": _answer(question, limit, long)})
        return {"answers": answers}

    if "redacted_answer" in props and "job_coupled" in props:
        ans_m = re.search(r"ANSWER:\n([\s\S]*?)(?:\n\nSIMILAR|$)", user)
        ans = (ans_m.group(1).strip() if ans_m else user.strip())
        redacted = re.sub(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}", "[EMAIL]", ans)
        return {
            "redacted_answer": redacted,
            "pii_notes": ["Replaced email with [EMAIL]"] if redacted != ans else [],
            "contradictions": [],
            "job_coupled": "salary" in user.lower(),
            "job_coupled_reason": "Looks like a role-specific salary expectation." if "salary" in user.lower() else "",
        }

    if "suggested_answer" in props and "rationale" in props and "min" in props:
        return {
            "min": 95000,
            "max": 115000,
            "currency": "CAD",
            "period": "Year",
            "rationale": "Sandbox market benchmark for this role, level, and location.",
            "suggested_answer": "Based on the scope and location of this role, my expected base salary range is CAD $95,000 to $115,000 per year, depending on total compensation.",
        }

    found = parse_posting(user.removeprefix("<job_posting>\n").removesuffix("\n</job_posting>"))
    out: dict[str, Any] = {}
    from backend.compensation import BANDS_FIELD, MODEL_FIELDS, compensation_values, parse_bands

    band = compensation_values(found.get("compensation"), found.get("location_country"))
    for name, spec in props.items():
        if name == BANDS_FIELD:
            value = parse_bands(found.get("compensation"), found.get("location_country"))
        else:
            value = band[MODEL_FIELDS[name]] if name in MODEL_FIELDS else found.get(name)
        if name in ("work_mode", "employment_type"):
            allowed = spec["anyOf"][0]["enum"]
            key = (value or "").replace("_", " ").replace("co op", "co-op").lower()
            value = next((v for v in allowed if key and key in v.lower()), "Unknown")
        out[name] = value
    return out


# Frankfurter's /latest (backend/fx.py): fixed rates per 1 EUR, dated today.
FX_RATES = {"CAD": 1.5, "USD": 1.08, "GBP": 0.84, "CHF": 0.93, "INR": 90.0, "JPY": 160.0}


def fx_latest() -> dict[str, Any]:
    return {"amount": 1.0, "base": "EUR", "date": date.today().isoformat(), "rates": FX_RATES}


# -- HTTP ---------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args: Any) -> None:  # keep the sandbox console readable
        pass

    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        if path == "/v1/latest":
            return self._send(200, fx_latest())
        if path == "/api/tags":
            return self._send(200, {"models": [{"name": "qwen3.5:9b"}]})
        return self._send(404, {"error": f"unknown path {self.path}"})

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
        body = json.loads(raw or "{}")
        path = self.path.split("?")[0]
        if path == "/__stop":  # `npm run sandbox -- --stop`
            self.server.stop_requested.set()
            return self._send(200, {})
        if path == "/v1/systemone":
            if "[[fail:jev]]" in raw:
                return self._send(400, {"error": "forced Jev failure"})
            state = body.get("state") or {}
            answers = jev_answers(state["posting"], body["questions"], state.get("posting_url"))
            return self._send(200, {"model": "jev-sandbox", "answers": answers, "usage": {}})
        if path == "/api/chat":
            if "[[fail:ollama]]" in raw or "[[fail:llm]]" in raw:
                return self._send(500, {"error": "forced Ollama failure"})
            msgs = body.get("messages") or []
            user = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), "")
            schema = body.get("format") or {"properties": {}}
            text = json.dumps(llm_output(user, schema, long="[[long]]" in raw))
            return self._send(200, {
                "model": body.get("model", "qwen3.5:9b"),
                "message": {"role": "assistant", "content": text},
                "done": True,
                "prompt_eval_count": len(raw) // 4,
                "eval_count": len(text) // 4,
            })
        if path not in ("/v1/messages", "/v1/responses"):
            return self._send(404, {"error": f"unknown path {path}"})

        claude = path == "/v1/messages"
        slow = re.search(r"\[\[slow:(\d+)\]\]", raw)
        if slow:
            time.sleep(min(int(slow.group(1)), 60))
        if "[[credit]]" in raw:
            if claude:
                return self._send(400, {"type": "error", "error": {
                    "type": "invalid_request_error", "message": "Your credit balance is too low (sandbox)."}})
            return self._send(429, {"error": {
                "message": "sandbox", "type": "insufficient_quota", "code": "credit_balance_exhausted"}})
        if "[[fail:llm]]" in raw:
            return self._send(400, {"type": "error", "error": {
                "type": "invalid_request_error", "message": "forced LLM failure"}})
        if "[[fail:websearch]]" in raw and body.get("tools"):
            return self._send(400, {"type": "error", "error": {
                "type": "invalid_request_error", "message": "web search disabled in sandbox"}})

        if claude:
            user, schema = body["messages"][0]["content"], body["output_config"]["format"]["schema"]
        else:
            user, schema = body["input"], body["text"]["format"]["schema"]
        text = json.dumps(llm_output(user, schema, long="[[long]]" in raw))
        tokens = {"input_tokens": len(raw) // 4, "output_tokens": len(text) // 4}
        has_search = bool(body.get("tools"))
        if claude:
            content_blocks: list[dict[str, Any]] = [{"type": "text", "text": text}]
            if has_search:
                content_blocks[0]["citations"] = [{"title": "Levels.fyi Sandbox", "url": "https://www.levels.fyi/"}]
            return self._send(200, {
                "id": "msg_sandbox", "type": "message", "role": "assistant", "model": body["model"],
                "content": content_blocks, "stop_reason": "end_turn", "stop_sequence": None,
                "usage": tokens,
            })
        annotations = [{"type": "url_citation", "title": "Levels.fyi Sandbox", "url": "https://www.levels.fyi/"}] if has_search else []
        return self._send(200, {
            "id": "resp_sandbox", "object": "response", "created_at": 0, "model": body["model"],
            "status": "completed", "parallel_tool_calls": False, "tool_choice": "auto", "tools": [],
            "output": [{"id": "msg_sandbox", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": text, "annotations": annotations}]}],
            "usage": {**tokens, "total_tokens": sum(tokens.values()),
                      "input_tokens_details": {"cached_tokens": 0},
                      "output_tokens_details": {"reasoning_tokens": 0}},
        })


def start(port: int = 0) -> ThreadingHTTPServer:
    """Serve on 127.0.0.1 in a background thread; ``port=0`` picks a free one."""
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    server.stop_requested = threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def provider_env(url: str) -> dict[str, str]:
    """Environment that points the Claude and OpenAI SDKs at the fake server.

    Setting the keys also stops ``.env`` from supplying real ones (dotenv never
    overrides). Jev takes its base URL from ``jev.base_url`` in the config.
    """
    return {
        "TYPESAFE_API_KEY": "sandbox-key",
        "ANTHROPIC_API_KEY": "sandbox-key",
        "OPENAI_API_KEY": "sandbox-key",
        "ANTHROPIC_BASE_URL": url,
        "OPENAI_BASE_URL": f"{url}/v1",
    }
