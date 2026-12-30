"""Pydantic models for ``session.json``."""
from __future__ import annotations

from datetime import date as date_type, datetime, timezone
import hashlib
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

SCHEMA_VERSION = 1

UploadMode = Literal["single_document", "separate_uploads", "single_combined_file", "not_stated"]


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Posting(BaseModel):
    text: str
    url: str | None = None
    hash: str | None = None  # posting_hash(text); None for sessions created before step 5


class JevDerived(BaseModel):
    schema_fields: list[str] = Field(default_factory=list)
    direct_values: dict[str, str] = Field(default_factory=dict)
    low_confidence_choices: list[str] = Field(default_factory=list)
    upload_mode: UploadMode = "not_stated"
    upload_mode_confidence: float | None = None
    required_docs: list[str] = Field(default_factory=list)
    is_job_posting: float | None = None
    warnings: list[str] = Field(default_factory=list)


class JevRecord(BaseModel):
    model: str
    at: str = Field(default_factory=utc_now)
    answers: dict[str, Any]
    usage: dict[str, Any] = Field(default_factory=dict)
    derived: JevDerived


class LLMRecord(BaseModel):
    model: str
    at: str = Field(default_factory=utc_now)
    schema_: dict[str, Any] = Field(default_factory=dict, alias="schema")
    output: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class Review(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    written_at: str | None = None
    pending_write: dict[str, Any] | None = None
    # Legacy: the Compensation "Estimated" toggle before Comp_Source. Nothing reads it
    # except scripts/one_time/migrate_compensation.py, which moves it into Comp_Source.
    compensation_estimated: bool = False


class PayBand(BaseModel):
    """One pay band the posting lists (by location, grade, level...). Saved per application;
    the Comp_ columns hold the band that applies. Figures accept "85k" / "$85,000"."""

    label: str | None = None
    min: int | float | None = None
    max: int | float | None = None
    currency: str | None = None
    period: str | None = None

    @field_validator("min", "max", mode="before")
    @classmethod
    def _amount(cls, v: Any) -> Any:
        from ..compensation import parse_amount

        return parse_amount(v)

    @field_validator("label", "currency", "period", mode="before")
    @classmethod
    def _blank_is_none(cls, v: Any) -> Any:
        return (v.strip() or None) if isinstance(v, str) else v

    @field_validator("currency")
    @classmethod
    def _currency(cls, v: str | None) -> str | None:
        from ..compensation import CURRENCIES

        if v is not None and v not in CURRENCIES:
            raise ValueError(f"currency must be one of {CURRENCIES}")
        return v

    @field_validator("period")
    @classmethod
    def _period(cls, v: str | None) -> str | None:
        from ..compensation import PERIODS

        if v is not None and v not in PERIODS:
            raise ValueError(f"period must be one of {PERIODS}")
        return v


class StageEntry(BaseModel):
    """One pipeline stage this application reached (session.json only). Used by the dashboard
    Outcome Sankey to trace the exact path; falls back to (Application_Status, Outcome) when empty."""

    stage: str
    date: str | None = None  # YYYY-MM-DD (optional)

    @field_validator("stage", mode="before")
    @classmethod
    def _stage(cls, v: Any) -> str:
        text = str(v).strip() if v is not None else ""
        if not text:
            raise ValueError("stage is required")
        return text

    @field_validator("date", mode="before")
    @classmethod
    def _date(cls, v: Any) -> str | None:
        if v is None:
            return None
        text = str(v).strip()
        if not text:
            return None
        if len(text) >= 10:
            text = text[:10]
        date_type.fromisoformat(text)
        return text


class Reapply(BaseModel):
    """The one re-apply this application allows. ``date`` mirrors Excel's
    Reapplied_Date; the previous status, outcome and stages are history kept only here."""

    date: str  # YYYY-MM-DD
    previous_status: str | None = None
    previous_outcome: str | None = None
    previous_stages: list[StageEntry] = Field(default_factory=list)
    at: str = Field(default_factory=utc_now)


class InputFile(BaseModel):
    id: str = ""
    index: int
    file: str
    doc_type: str | None = None
    original: str
    size: int | None = None
    pages: int | None = None
    added_at: str = Field(default_factory=utc_now)
    source_id: str | None = None
    converted_format: str | None = None

    @model_validator(mode="after")
    def _ensure_id(self) -> "InputFile":
        if not self.id:
            # Deterministic fallback for legacy session.json files that predate InputFile.id.
            raw = f"{self.index}:{self.file}:{self.added_at}".encode("utf-8")
            self.id = hashlib.sha1(raw).hexdigest()[:8]
        return self


class FinalFile(BaseModel):
    file: str
    doc_type: str
    from_index: int | None = Field(default=None, alias="from")
    at: str = Field(default_factory=utc_now)

    model_config = {"populate_by_name": True}


class CombinedFile(BaseModel):
    file: str
    from_indices: list[int]
    pages: int | None = None
    at: str = Field(default_factory=utc_now)


class Files(BaseModel):
    inputs: list[InputFile] = Field(default_factory=list)
    finals: list[FinalFile] = Field(default_factory=list)
    combined: CombinedFile | None = None


class Limit(BaseModel):
    unit: Literal["chars", "words"]
    value: int


class Question(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:8])
    text: str
    limit: Limit | None = None
    status: Literal["pending", "answered"] = "pending"
    answer: str | None = None
    feedback: str | None = None  # last revision feedback given to the model
    answered_at: str | None = None
    model: str | None = None  # model id, or "manual" when the user typed/edited the answer
    note: str | None = None  # engine remark, e.g. "still 12 chars over the limit after re-ask"
    created_at: str = Field(default_factory=utc_now)


class QA(BaseModel):
    questions: list[Question] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)  # cumulative input/output tokens
    last_answered_at: str | None = None


class PayLine(BaseModel):
    """The ends the user set on the Compensation card's number line, in yearly amounts
    (hourly pay is drawn as yearly). None = automatic: 30,000 and 200,000, moved out to fit the pay."""

    min: float | None = Field(default=None, ge=0)
    max: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> "PayLine":
        if self.min is not None and self.max is not None and self.min >= self.max:
            raise ValueError("The line's start must be below its end.")
        return self


class Session(BaseModel):
    schema_version: int = SCHEMA_VERSION
    session_id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: str = Field(default_factory=utc_now)
    folder: str
    posting: Posting
    jev: JevRecord | None = None
    llm: LLMRecord | None = None
    review: Review = Field(default_factory=Review)
    upload_mode: UploadMode = "not_stated"
    upload_mode_source: Literal["jev", "user"] = "jev"
    files: Files = Field(default_factory=Files)
    qa: QA = Field(default_factory=QA)
    notes: str = ""  # free-text Notes tab; session.json only
    # Every pay band the posting lists (session.json only; Excel keeps the chosen one in Comp_*).
    pay_bands: list[PayBand] = Field(default_factory=list)
    pay_line: PayLine = Field(default_factory=PayLine)  # session.json only
    stages: list[StageEntry] = Field(default_factory=list)  # session.json only
    # When true, excluded from time-period analytics (avg/day, busiest day, week/month timeline).
    exclude_time_metrics: bool = False
    reapply: Reapply | None = None
