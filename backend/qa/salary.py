"""Dedicated salary-expectation answering with strict zero-candidate-PII isolation.

1. Default (``research=False``): uses the application's posted pay band directly with
   0 remote LLM calls.
2. Independent research (``research=True``): sends ONLY job-side fields (organization,
   role, level, location, work mode, employment type, job scope) to a remote provider
   with web search enabled — never ``candidate_context.txt``, ``qa_bank.json``,
   ``candidate_name``, or prior answers.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from ..compensation import COMP_CURRENCY, COMP_MAX, COMP_MIN, COMP_PERIOD, COMP_SOURCE, CURRENCIES, PERIODS
from ..config import ModelProvider, Settings
from ..llm.client import ClaudeClient, OpenAIClient, client_for_provider
from ..sessions.models import Limit, PayBand, Session
from .answer import clean_answer, limit_text, over_limit, unit_word

log = logging.getLogger("htp.qa.salary")

_SALARY_QUESTION_RE = re.compile(
    r"\b(?:salary|compensation|desired\s+pay|expected\s+pay|pay\s+expectation|pay\s+range|hourly\s+rate|total\s+comp)\b",
    re.I,
)

SALARY_SYSTEM = """You research realistic market compensation ranges for a specific job role and draft a concise, professional salary-expectation response.

Rules:
- Base your estimate ONLY on market compensation data for the given organization, title, level, role category, location, work mode, and employment type.
- Use web search when available to check current market benchmarks (Levels.fyi, Glassdoor, Job Bank, public salary bands).
- Return plain numbers for min and max (e.g., 95000, not "95k"), a 3-letter currency (CAD, USD, EUR, GBP), and period (Year or Hour).
- suggested_answer: write a concise first-person answer stating the researched range naturally, respecting any character/word limit. Plain text only, ASCII punctuation, no markdown.
- rationale: 2-4 concise sentences explaining the market benchmark factors (company tier, level, location).
- Return JSON only."""

_SALARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "min": {"type": "number"},
        "max": {"type": "number"},
        "currency": {"type": "string", "enum": list(CURRENCIES)},
        "period": {"type": "string", "enum": list(PERIODS)},
        "rationale": {"type": "string"},
        "suggested_answer": {"type": "string"},
    },
    "required": ["min", "max", "currency", "period", "rationale", "suggested_answer"],
    "additionalProperties": False,
}


def is_salary_question(text: str) -> bool:
    return bool(_SALARY_QUESTION_RE.search(text or ""))


def _fmt_money(amount: float | int, currency: str | None, period: str | None) -> str:
    sym = {"CAD": "$", "USD": "$", "EUR": "EUR ", "GBP": "GBP "}.get(currency or "", "$")
    num = f"{int(round(amount)):,}" if float(amount).is_integer() else f"{amount:,.2f}"
    return f"{sym}{num}"


def _format_range_answer(
    low: float | int,
    high: float | int,
    currency: str | None,
    period: str | None,
    limit: Limit | None = None,
) -> str:
    cur = f"{currency} " if currency in ("CAD", "USD") else ""
    per = "/hour" if period == "Hour" else "/year" if period == "Year" else ""
    if low == high:
        band = f"{cur}{_fmt_money(low, currency, period)}{per}".strip()
    else:
        band = f"{cur}{_fmt_money(low, currency, period)} - {_fmt_money(high, currency, period)}{per}".strip()
    full = f"Based on the posted compensation range for this role, my expected salary is {band}, depending on the full compensation package."
    if limit and over_limit(full, limit):
        short = f"{band}, depending on total compensation."
        return band if over_limit(short, limit) else short
    return full


@dataclass
class SalaryResult:
    source: Literal["posted", "researched", "none"]
    min: float | None = None
    max: float | None = None
    currency: str | None = None
    period: str | None = None
    suggested_answer: str = ""
    rationale: str = ""
    sources: list[dict[str, str]] = field(default_factory=list)
    model: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    web_search_used: bool = False
    fallback_reason: str | None = None
    has_posted_band: bool = False
    warnings: list[str] = field(default_factory=list)


def _posted_band_from_row(row: dict[str, Any], pay_bands: list[PayBand]) -> tuple[float, float, str | None, str | None] | None:
    src = str(row.get(COMP_SOURCE) or "").strip()
    cmin = row.get(COMP_MIN)
    cmax = row.get(COMP_MAX)
    if src != "Estimated" and (cmin is not None or cmax is not None):
        lo = float(cmin if cmin is not None else cmax)
        hi = float(cmax if cmax is not None else cmin)
        cur = str(row.get(COMP_CURRENCY) or "").strip() or None
        per = str(row.get(COMP_PERIOD) or "").strip() or None
        return lo, hi, cur, per
    for b in pay_bands:
        if b.min is not None or b.max is not None:
            lo = float(b.min if b.min is not None else b.max)
            hi = float(b.max if b.max is not None else b.min)
            return lo, hi, b.currency, b.period
    return None


def build_salary_user_prompt(
    *,
    organization: str | None,
    title: str | None,
    position_level: str | None,
    role_category: str | None,
    subrole_categories: str | None,
    location_country: str | None,
    location_region: str | None,
    location_city: str | None,
    work_mode: str | None,
    employment_type: str | None,
    posting_snippet: str,
    question_text: str | None,
    limit: Limit | None,
) -> str:
    """Strictly job-side prompt. Never takes candidate details, context, or prior Q/As."""
    loc = ", ".join(x for x in (location_city, location_region, location_country) if x) or "not stated"
    lines = [
        f"ORGANIZATION: {organization or 'not stated'}",
        f"POSITION TITLE: {title or 'not stated'}",
        f"LEVEL: {position_level or 'not stated'}",
        f"ROLE CATEGORY: {role_category or 'not stated'}",
        f"SUBROLES: {subrole_categories or 'not stated'}",
        f"LOCATION: {loc}",
        f"WORK MODE: {work_mode or 'not stated'}",
        f"EMPLOYMENT TYPE: {employment_type or 'not stated'}",
        f"QUESTION: {(question_text or 'What are your salary expectations?').strip()}",
        f"LIMIT: {limit_text(limit)}",
    ]
    if posting_snippet.strip():
        lines.append("\nJOB POSTING EXCERPT (scope/responsibilities only):\n" + posting_snippet.strip()[:3000])
    return "\n".join(lines)


def _pick_remote_provider(cfg: Settings) -> tuple[ModelProvider, str, str | None]:
    provider, model = cfg.resolve_task("salary_research")
    if provider != "ollama":
        return provider, model, None
    # Local Ollama has no built-in web search; fall back to an available remote provider.
    if os.environ.get("OPENAI_API_KEY"):
        return (
            "openai",
            cfg.openai.qa_model,
            "Salary research requires a remote provider with web search; routed from Ollama to OpenAI.",
        )
    if os.environ.get("ANTHROPIC_API_KEY"):
        return (
            "anthropic",
            cfg.llm.qa_model,
            "Salary research requires a remote provider with web search; routed from Ollama to Claude.",
        )
    raise RuntimeError(
        "Salary research needs a remote provider (OpenAI or Claude) for web search, "
        "and neither OPENAI_API_KEY nor ANTHROPIC_API_KEY is set."
    )


def answer_salary_expectation(
    session: Session,
    row: dict[str, Any] | None,
    cfg: Settings,
    *,
    question_text: str | None = None,
    limit: Limit | None = None,
    research: bool = False,
    client: ClaudeClient | OpenAIClient | None = None,
) -> SalaryResult:
    """Return a posted-band answer by default (0 API calls) or run independent market research."""
    src_row = row or session.review.values or {}
    posted = _posted_band_from_row(src_row, session.pay_bands)
    has_posted = posted is not None

    if not research:
        if posted is not None:
            lo, hi, cur, per = posted
            return SalaryResult(
                source="posted",
                min=lo,
                max=hi,
                currency=cur,
                period=per,
                suggested_answer=_format_range_answer(lo, hi, cur, per, limit),
                rationale="Derived automatically from this posting's stated pay band (no remote LLM call made).",
                has_posted_band=True,
            )
        return SalaryResult(
            source="none",
            rationale="No posted pay band is recorded for this application. Click Research market range to look up benchmarks.",
            has_posted_band=False,
        )

    def _s(col: str) -> str | None:
        v = src_row.get(col)
        return (str(v).strip() or None) if v is not None else None

    user = build_salary_user_prompt(
        organization=_s("Organization"),
        title=_s("Position_Title"),
        position_level=_s("Position_Level"),
        role_category=_s("Role_Category"),
        subrole_categories=_s("Subrole_Categories"),
        location_country=_s("Location_Country"),
        location_region=_s("Location_Region"),
        location_city=_s("Location_City"),
        work_mode=_s("Work_Mode"),
        employment_type=_s("Employment_Type"),
        posting_snippet=session.posting.text or "",
        question_text=question_text,
        limit=limit,
    )

    fallback_notes: list[str] = []
    if client is None:
        provider, model, route_fallback = _pick_remote_provider(cfg)
        if route_fallback:
            fallback_notes.append(route_fallback)
        resolved = client_for_provider(cfg, provider)
        assert isinstance(resolved, (ClaudeClient, OpenAIClient))
        client = resolved
    else:
        _, model = cfg.resolve_task("salary_research")

    res = client.web_search_structured(
        model=model,
        system=SALARY_SYSTEM,
        user=user,
        schema=_SALARY_SCHEMA,
    )
    if res.fallback_reason:
        fallback_notes.append(res.fallback_reason)

    out = res.output
    lo = float(out["min"])
    hi = float(out["max"])
    if lo > hi:
        lo, hi = hi, lo
    cur = str(out.get("currency") or "CAD")
    per = str(out.get("period") or "Year")
    suggested = clean_answer(str(out.get("suggested_answer") or ""))
    rationale = clean_answer(str(out.get("rationale") or ""))
    warnings = list(res.warnings)
    if limit and over_limit(suggested, limit):
        over = over_limit(suggested, limit)
        warnings.append(f"Suggested salary answer is {over} {unit_word(limit)} over the limit; trim before saving.")

    log.info(
        "%s: salary research model=%s web_search=%s sources=%d usage=%s",
        session.folder, res.model, res.web_search_used, len(res.sources), res.usage,
    )
    return SalaryResult(
        source="researched",
        min=lo,
        max=hi,
        currency=cur,
        period=per,
        suggested_answer=suggested,
        rationale=rationale,
        sources=res.sources,
        model=res.model,
        usage=res.usage,
        web_search_used=res.web_search_used,
        fallback_reason=" ".join(fallback_notes) if fallback_notes else None,
        has_posted_band=has_posted,
        warnings=warnings,
    )
