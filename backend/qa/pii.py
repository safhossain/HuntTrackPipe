"""Plan B deterministic/blocklist PII scanner and Plan C optional Ollama bank review.

Every PII category respects ``cfg.qa.pii`` toggles (configurable in Settings).
Plan C review runs strictly on local Ollama (never sends unsanitized text to a remote API)
and falls back visibly to Plan B when Ollama is unreachable.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from ..config import QAPiiSettings, Settings
from ..llm.client import LLMError, OllamaClient
from .bank import PIITermsStore, QABankEntry
from .similarity import SimilarMatch, find_similar

log = logging.getLogger("htp.qa.pii")

# Alphabetic TLD avoids false positives on metrics like "mAP@0.5".
_RE_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b")
_RE_PHONE = re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\w)")
_RE_POSTAL_CA = re.compile(r"\b[A-Za-z]\d[A-Za-z][ -]?\d[A-Za-z]\d\b")
_RE_STREET = re.compile(
    r"\b\d{1,5}\s+[A-Z][A-Za-z0-9.'-]+(?:\s+[A-Z][A-Za-z0-9.'-]+){0,3}\s+"
    r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Drive|Dr\.?|Lane|Ln\.?|Court|Ct\.?|Crescent|Cres\.?|Way|Place|Pl\.?)\b"
)
_RE_LINKEDIN = re.compile(r"https?://(?:[\w-]+\.)?linkedin\.com/[^\s)<>\"']+", re.I)
_RE_DRIVE = re.compile(
    r"https?://(?:(?:drive|docs)\.google\.com|(?:www\.)?dropbox\.com|1drv\.ms|onedrive\.live\.com)/[^\s)<>\"']+",
    re.I,
)
_RE_GITHUB = re.compile(r"https?://(?:www\.)?github\.com/[^\s)<>\"']+", re.I)
_RE_ANY_URL = re.compile(r"https?://[^\s)<>\"']+", re.I)
_RE_TITLED_PERSON = re.compile(r"\b(?:Dr|Mr|Mrs|Ms|Prof)\.\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}\b")
_RE_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_RE_MONTH_DATE = re.compile(
    r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}\b",
    re.I,
)
_RE_LEGAL_VISA = re.compile(
    r"\b(?:Canadian\s+citizen|US\s+citizen|permanent\s+resident|work\s+permit|visa\s+sponsorship|"
    r"employer\s+sponsorship|Youth\s+Mobility\s+Scheme|security\s+clearance|SIN\b|SSN\b)\b",
    re.I,
)
_RE_SCHOOL = re.compile(
    r"\b[A-Z][A-Za-z&-]+(?:\s+[A-Z][A-Za-z&-]+){0,4}\s+(?:University|College|Polytechnic|Institute\s+of\s+Technology)\b"
)

_NON_PORTFOLIO_HOSTS = (
    "github.com", "linkedin.com", "google.com", "dropbox.com", "1drv.ms", "onedrive.live.com",
    "youtube.com", "youtu.be", "medium.com", "stackoverflow.com", "docs.python.org",
    "npmjs.com", "pypi.org", "arxiv.org", "kaggle.com", "huggingface.co", "levels.fyi",
)


@dataclass
class PIIMatch:
    category: str
    text: str
    placeholder: str
    start: int
    end: int


@dataclass
class PIIScanResult:
    matches: list[PIIMatch] = field(default_factory=list)
    redacted_text: str = ""


def _add_spans(
    spans: list[PIIMatch],
    pattern: re.Pattern[str],
    text: str,
    category: str,
    placeholder: str,
) -> None:
    for m in pattern.finditer(text):
        spans.append(PIIMatch(category=category, text=m.group(0), placeholder=placeholder, start=m.start(), end=m.end()))


def scan_pii(
    text: str,
    cfg: Settings,
    *,
    extra_terms: list[str] | None = None,
) -> PIIScanResult:
    """Find enabled PII spans and produce a non-overlapping ``redacted_text``."""
    if not text:
        return PIIScanResult(matches=[], redacted_text="")
    pii: QAPiiSettings = cfg.qa.pii
    raw_spans: list[PIIMatch] = []

    if pii.contact_info:
        _add_spans(raw_spans, _RE_EMAIL, text, "contact_info", "[EMAIL]")
        _add_spans(raw_spans, _RE_PHONE, text, "contact_info", "[PHONE]")

    if pii.address:
        _add_spans(raw_spans, _RE_STREET, text, "address", "[ADDRESS]")
        _add_spans(raw_spans, _RE_POSTAL_CA, text, "address", "[POSTAL_CODE]")

    if pii.linkedin_url:
        _add_spans(raw_spans, _RE_LINKEDIN, text, "linkedin_url", "[LINKEDIN_URL]")
    if pii.drive_url:
        _add_spans(raw_spans, _RE_DRIVE, text, "drive_url", "[DRIVE_URL]")
    if pii.github_url:
        _add_spans(raw_spans, _RE_GITHUB, text, "github_url", "[GITHUB_URL]")

    # Allowed URL spans (e.g. GitHub/portfolio when toggled off) must not be mangled by full_name/city matches.
    protected_spans: list[tuple[int, int]] = []
    for m in _RE_ANY_URL.finditer(text):
        url = m.group(0)
        low = url.casefold()
        is_linkedin = bool(_RE_LINKEDIN.match(url))
        is_drive = bool(_RE_DRIVE.match(url))
        is_github = bool(_RE_GITHUB.match(url))
        is_known = any(host in low for host in _NON_PORTFOLIO_HOSTS)
        if is_github and not pii.github_url:
            protected_spans.append((m.start(), m.end()))
        elif not is_known and pii.portfolio_url:
            raw_spans.append(PIIMatch("portfolio_url", url, "[PORTFOLIO_URL]", m.start(), m.end()))
        elif not is_known and not pii.portfolio_url and not pii.other_urls:
            protected_spans.append((m.start(), m.end()))
        elif pii.other_urls and not (is_linkedin or is_drive or is_github):
            raw_spans.append(PIIMatch("other_urls", url, "[URL]", m.start(), m.end()))

    def _in_protected(start: int, end: int) -> bool:
        return any(ps <= start and end <= pe for ps, pe in protected_spans)

    if pii.full_name and cfg.candidate_name.strip():
        full = cfg.candidate_name.strip()
        if full.casefold() not in ("candidate name", "sandbox candidate", "test candidate"):
            names = [full, *(p for p in full.split() if len(p) >= 3)]
        else:
            names = [full]
        for nm in names:
            pat = re.compile(rf"\b{re.escape(nm)}\b", re.I)
            for m in pat.finditer(text):
                if not _in_protected(m.start(), m.end()):
                    raw_spans.append(PIIMatch("full_name", m.group(0), "[NAME]", m.start(), m.end()))

    if pii.third_party_names:
        _add_spans(raw_spans, _RE_TITLED_PERSON, text, "third_party_names", "[PERSON_NAME]")

    if pii.city_location and cfg.candidate_location.strip():
        city = cfg.candidate_location.split(",")[0].strip()
        if len(city) >= 3:
            for m in re.compile(rf"\b{re.escape(city)}\b", re.I).finditer(text):
                if not _in_protected(m.start(), m.end()):
                    raw_spans.append(PIIMatch("city_location", m.group(0), "[CITY]", m.start(), m.end()))

    if pii.legal_visa:
        _add_spans(raw_spans, _RE_LEGAL_VISA, text, "legal_visa", "[WORK_AUTH]")

    if pii.specific_dates:
        _add_spans(raw_spans, _RE_ISO_DATE, text, "specific_dates", "[DATE]")
        _add_spans(raw_spans, _RE_MONTH_DATE, text, "specific_dates", "[DATE]")

    if pii.school_names:
        _add_spans(raw_spans, _RE_SCHOOL, text, "school_names", "[SCHOOL]")

    if pii.custom_terms:
        terms = list(PIITermsStore(cfg.pii_terms_abs).list_terms())
        if extra_terms:
            terms.extend(extra_terms)
        for term in terms:
            if not term.strip():
                continue
            pat = re.compile(re.escape(term.strip()), re.I)
            _add_spans(raw_spans, pat, text, "custom_terms", "[REDACTED]")

    # Deduplicate overlapping spans (prefer earlier start, then longer match).
    raw_spans.sort(key=lambda s: (s.start, -(s.end - s.start)))
    kept: list[PIIMatch] = []
    cursor = 0
    for sp in raw_spans:
        if sp.start < cursor:
            continue
        kept.append(sp)
        cursor = sp.end

    pieces: list[str] = []
    pos = 0
    for sp in kept:
        pieces.append(text[pos:sp.start])
        pieces.append(sp.placeholder)
        pos = sp.end
    pieces.append(text[pos:])
    return PIIScanResult(matches=kept, redacted_text="".join(pieces))


# -- Plan C: Optional Local Ollama Review -------------------------------------

_REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "redacted_answer": {"type": "string"},
        "pii_notes": {"type": "array", "items": {"type": "string"}},
        "contradictions": {"type": "array", "items": {"type": "string"}},
        "job_coupled": {"type": "boolean"},
        "job_coupled_reason": {"type": "string"},
    },
    "required": ["redacted_answer", "pii_notes", "contradictions", "job_coupled", "job_coupled_reason"],
    "additionalProperties": False,
}

_REVIEW_SYSTEM = """You review a job-application Q&A before saving it to a reusable candidate Q&A bank.

Rules:
1. PII redaction: Replace ONLY categories listed under REDACT_CATEGORIES with clear [PLACEHOLDER] tokens (e.g. [EMAIL], [PHONE], [NAME], [ADDRESS], [LINKEDIN_URL], [DRIVE_URL], [PERSON_NAME]). Keep everything listed under ALLOWED_CATEGORIES untouched. Keep technical skills, projects, and metrics intact.
2. Contradictions: Compare ANSWER against SIMILAR BANK ENTRIES. List concrete factual contradictions (numbers, years, timelines) in contradictions[]; return [] if none.
3. Job coupling: Set job_coupled=true only if the answer is tied solely to one employer/posting (such as salary expectations, one-off company flattery, or start dates) and would add noise to future applications.
4. Preserve the candidate's voice and wording outside redacted spans. Return JSON only."""


@dataclass
class BankReviewResult:
    mode_used: Literal["plan_b", "plan_c"]
    redacted_answer: str
    pii_matches: list[PIIMatch] = field(default_factory=list)
    pii_notes: list[str] = field(default_factory=list)
    similar: list[SimilarMatch] = field(default_factory=list)
    similarity_backend: str = "fastembed"
    similarity_fallback_reason: str | None = None
    contradictions: list[str] = field(default_factory=list)
    job_coupled: bool = False
    job_coupled_reason: str = ""
    review_fallback_reason: str | None = None
    model: str | None = None


def _heuristic_job_coupled(question: str) -> tuple[bool, str]:
    low = question.casefold()
    if any(k in low for k in ("salary", "compensation", "desired pay", "expected pay", "pay expectation")):
        return True, "Salary expectations are role-specific and handled by Salary Research."
    if any(k in low for k in ("cover letter", "message to the hiring", "why do you want to work at")):
        return True, "Company-specific pitch or cover letter; consider generalizing before banking."
    return False, ""


def review_for_bank(
    *,
    question: str,
    answer: str,
    entries: list[QABankEntry],
    cfg: Settings,
    mode_override: Literal["plan_b", "plan_c"] | None = None,
    exclude_entry_id: str | None = None,
) -> BankReviewResult:
    """Run Plan B (deterministic PII + local similarity) and optionally Plan C (local Ollama)."""
    pii_res = scan_pii(answer, cfg)
    sim_res = find_similar(
        question, entries, cfg, top_k=3, min_score=0.2,
        exclude_ids={exclude_entry_id} if exclude_entry_id else None,
    )
    coupled, coupled_reason = _heuristic_job_coupled(question)
    wanted_mode = mode_override or cfg.qa.review_mode

    base = BankReviewResult(
        mode_used="plan_b",
        redacted_answer=pii_res.redacted_text,
        pii_matches=pii_res.matches,
        pii_notes=[f"{m.category}: replaced with {m.placeholder}" for m in pii_res.matches],
        similar=sim_res.matches,
        similarity_backend=sim_res.backend_used,
        similarity_fallback_reason=sim_res.fallback_reason,
        job_coupled=coupled,
        job_coupled_reason=coupled_reason,
    )
    if wanted_mode != "plan_c":
        return base

    # Privacy guarantee: Plan C review runs ONLY on local Ollama, never a remote provider.
    provider, model = cfg.resolve_task("qa_review")
    if provider != "ollama":
        base.review_fallback_reason = (
            f"Plan C bank review is restricted to local Ollama (configured: {provider}); using Plan B instead."
        )
        return base

    pii_dict = cfg.qa.pii.model_dump()
    redact_cats = [k for k, v in pii_dict.items() if v]
    allow_cats = [k for k, v in pii_dict.items() if not v]
    similar_block = "\n\n".join(
        f"- ({m.score:.2f}) Q: {m.entry.question}\n  A: {m.entry.answer[:500]}"
        for m in sim_res.matches
    ) or "(none)"
    user = (
        f"REDACT_CATEGORIES: {', '.join(redact_cats) or 'none'}\n"
        f"ALLOWED_CATEGORIES: {', '.join(allow_cats) or 'none'}\n\n"
        f"QUESTION:\n{question.strip()}\n\n"
        f"ANSWER:\n{pii_res.redacted_text.strip()}\n\n"
        f"SIMILAR BANK ENTRIES:\n{similar_block}"
    )

    try:
        res = OllamaClient(cfg).structured(
            model=model,
            system=_REVIEW_SYSTEM,
            user=user,
            schema=_REVIEW_SCHEMA,
        )
    except LLMError as exc:
        log.warning("Plan C Ollama review unavailable; falling back to Plan B: %s", type(exc).__name__)
        base.review_fallback_reason = (
            "Local Ollama is unreachable for Plan C review; fell back to Plan B deterministic checks."
        )
        return base

    out = res.output
    redacted = str(out.get("redacted_answer") or "").strip() or pii_res.redacted_text
    # Ensure deterministic redactions still hold even if the local model missed one.
    redacted = scan_pii(redacted, cfg).redacted_text
    ollama_pii_notes = [str(x).strip() for x in (out.get("pii_notes") or []) if str(x).strip()]
    contradictions = [str(x).strip() for x in (out.get("contradictions") or []) if str(x).strip()]
    return BankReviewResult(
        mode_used="plan_c",
        redacted_answer=redacted,
        pii_matches=pii_res.matches,
        pii_notes=list(dict.fromkeys([*base.pii_notes, *ollama_pii_notes])),
        similar=sim_res.matches,
        similarity_backend=sim_res.backend_used,
        similarity_fallback_reason=sim_res.fallback_reason,
        contradictions=contradictions,
        job_coupled=bool(out.get("job_coupled")) or coupled,
        job_coupled_reason=str(out.get("job_coupled_reason") or "").strip() or coupled_reason,
        review_fallback_reason=None,
        model=res.model,
    )
