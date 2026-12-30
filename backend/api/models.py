"""Pydantic request / response models for the API."""
from __future__ import annotations

from datetime import date as Date
from typing import Any

from pydantic import BaseModel, Field

from ..duplicates import DuplicateHit
from ..qa.bank import QABankEntry
from ..sessions.models import QA, Files, JevDerived, JevRecord, LLMRecord, Limit, PayBand, Question, Session, StageEntry, UploadMode


class ExtractRequest(BaseModel):
    posting_text: str
    use_jev: bool = True
    use_llm: bool = True
    posting_url: str | None = None


class CompensationParseRequest(BaseModel):
    text: str | None = None
    country: str | None = None


class CompensationParseResponse(BaseModel):
    """Comp_Min / Comp_Max / Comp_Currency / Comp_Period read from the text (None when absent)."""

    values: dict[str, Any]
    notes: list[str] = Field(default_factory=list)
    bands: list[PayBand] = Field(default_factory=list)  # every ";"-separated band in the text


class ExtractResponse(BaseModel):
    jev: JevRecord | None = None
    llm: LLMRecord | None = None
    derived: JevDerived = Field(default_factory=JevDerived)
    values: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    duplicates: list[DuplicateHit] = Field(default_factory=list)
    pay_bands: list[PayBand] = Field(default_factory=list)


class ReextractRequest(BaseModel):
    use_jev: bool = True
    use_llm: bool = True


class DiffEntry(BaseModel):
    column: str
    current: Any = None
    proposed: Any = None
    changed: bool


class ReextractResponse(BaseModel):
    extraction: ExtractResponse
    row: dict[str, Any] | None = None
    diff: list[DiffEntry]


class SettingsUpdate(BaseModel):
    """Partial ``htp.config.json`` update; nested dicts are merged key by key."""

    config: dict[str, Any]


class AddOptionRequest(BaseModel):
    value: str


class AddOptionResponse(BaseModel):
    column: str
    value: str
    options: dict[str, list[str]]
    excel_synced: bool = True
    excel_error: str | None = None


class DropdownColumnDiffModel(BaseModel):
    column: str
    htp: list[str]
    excel: list[str] | None = None
    changed: bool


class DropdownSyncStatusModel(BaseModel):
    status: str  # in_sync | mismatched | locked | missing | error
    columns: list[DropdownColumnDiffModel] = Field(default_factory=list)
    checked_at: str | None = None
    tracker_mtime: float | None = None
    detail: str | None = None


class TrackerStatusResponse(BaseModel):
    locked: bool
    lock_source: str | None = None
    owner_file: str | None = None
    tracker_path: str
    changed_at: str | None = None
    watching: bool = False
    dropdown_sync: DropdownSyncStatusModel
    suggest_sync: bool = False
    claude_credit_low: bool
    openai_credit_low: bool
    ollama_reachable: bool = False
    ollama_models: list[str] = Field(default_factory=list)


class LogsResponse(BaseModel):
    path: str
    lines: list[str]


class WriteReportModel(BaseModel):
    row: int
    created: bool
    written: dict[str, Any] = Field(default_factory=dict)
    skipped: dict[str, list[Any]] = Field(default_factory=dict)  # column -> [existing, attempted]


class CreateSessionRequest(BaseModel):
    posting_text: str = ""
    posting_url: str | None = None
    extraction: ExtractResponse
    manual: dict[str, Any] = Field(default_factory=dict)
    allow_duplicate: bool = False
    exclude_time_metrics: bool = False


class DuplicateSessionRequest(BaseModel):
    """Optional tracker-column overrides applied before the new folder is named."""

    values: dict[str, Any] = Field(default_factory=dict)


class NotesRequest(BaseModel):
    notes: str = ""


class NotesResponse(BaseModel):
    notes: str


class PostingText(BaseModel):
    text: str


class SessionDetail(BaseModel):
    session: Session
    row: dict[str, Any] | None = None
    row_error: str | None = None


class CreateSessionResponse(BaseModel):
    session: Session
    report: WriteReportModel


class SessionSummary(BaseModel):
    folder: str
    created_at: str
    upload_mode: str
    pending_write: bool = False
    row: dict[str, Any] | None = None
    # Metro areas of the row's cities (backend/locations.py), for the dashboard.
    metros: list[str] = Field(default_factory=list)
    # Recorded pipeline stages (session.json only), for the dashboard Outcome Sankey.
    stages: list[StageEntry] = Field(default_factory=list)
    # When true, excluded from time-period analytics (avg/day, busiest day, submission timeline).
    exclude_time_metrics: bool = False


class StageHistoryRequest(BaseModel):
    stages: list[StageEntry] = Field(default_factory=list)


class SessionFlagsRequest(BaseModel):
    exclude_time_metrics: bool = False


class SessionListResponse(BaseModel):
    sessions: list[SessionSummary]
    unmanaged: list[str] = Field(default_factory=list)
    tracker_error: str | None = None


class RowWriteRequest(BaseModel):
    values: dict[str, Any]
    force_columns: list[str] = Field(default_factory=list)
    confirmed_folder: str | None = None
    # Replaces Session.pay_bands in the same save (None: leave them as they are).
    pay_bands: list[PayBand] | None = None


class ReapplyRequest(BaseModel):
    date: Date | None = None  # default: today


class RowWriteResponse(BaseModel):
    folder: str
    report: WriteReportModel
    row: dict[str, Any] | None = None
    stages: list[StageEntry] | None = None


class FilesView(BaseModel):
    files: Files
    upload_mode: str
    upload_mode_source: str
    required_docs: list[str] = Field(default_factory=list)
    untracked: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    x: str
    candidate: str
    tools: dict[str, Any] = Field(default_factory=dict)


class OrderRequest(BaseModel):
    order: list[int]


class DocTypeRequest(BaseModel):
    doc_type: str | None = None


class IndicesRequest(BaseModel):
    indices: list[int] | None = None


class ConvertRequest(BaseModel):
    target: str


class NameRequest(BaseModel):
    name: str


class UploadModeRequest(BaseModel):
    upload_mode: UploadMode


class QAView(BaseModel):
    qa: QA
    candidate_context_exists: bool
    candidate_context_path: str
    answers_md: str | None = None  # file name when it exists
    organization: str | None = None
    title: str | None = None
    warnings: list[str] = Field(default_factory=list)
    banked_question_ids: list[str] = Field(default_factory=list)
    review_mode: str = "plan_b"
    similarity_backend: str = "fastembed"
    fallback_notes: list[str] = Field(default_factory=list)


class SimilarEntryModel(BaseModel):
    entry: QABankEntry
    score: float


class SimilarCheckRequest(BaseModel):
    text: str
    top_k: int = 4
    min_score: float = 0.0
    exclude_entry_id: str | None = None


class SimilarCheckResponse(BaseModel):
    matches: list[SimilarEntryModel] = Field(default_factory=list)
    backend_used: str = "fastembed"
    fallback_reason: str | None = None
    warn_threshold: float = 0.62


class PIIMatchModel(BaseModel):
    category: str
    text: str
    placeholder: str
    start: int
    end: int


class BankReviewRequest(BaseModel):
    question: str
    answer: str
    mode: str | None = None  # "plan_b" | "plan_c" | None (use Settings)
    exclude_entry_id: str | None = None


class BankReviewResponse(BaseModel):
    mode_used: str
    redacted_answer: str
    pii_matches: list[PIIMatchModel] = Field(default_factory=list)
    pii_notes: list[str] = Field(default_factory=list)
    similar: list[SimilarEntryModel] = Field(default_factory=list)
    similarity_backend: str = "fastembed"
    similarity_fallback_reason: str | None = None
    contradictions: list[str] = Field(default_factory=list)
    job_coupled: bool = False
    job_coupled_reason: str = ""
    review_fallback_reason: str | None = None
    model: str | None = None


class QABankResponse(BaseModel):
    entries: list[QABankEntry] = Field(default_factory=list)
    pii_terms: list[str] = Field(default_factory=list)
    bank_path: str
    pii_terms_path: str


class QABankCreateRequest(BaseModel):
    question: str
    answer: str
    voice_sample: bool = False
    tags: list[str] = Field(default_factory=list)
    source_folder: str | None = None
    source_question_id: str | None = None
    entry_id: str | None = None


class QABankUpdateRequest(BaseModel):
    question: str | None = None
    answer: str | None = None
    voice_sample: bool | None = None
    tags: list[str] | None = None


class PIITermsUpdateRequest(BaseModel):
    terms: list[str] = Field(default_factory=list)


class SalarySourceModel(BaseModel):
    title: str
    url: str


class SalaryResearchRequest(BaseModel):
    question_id: str | None = None
    question_text: str | None = None
    limit: Limit | None = None
    research: bool = False  # False = posted band first (0 LLM calls); True = independent market research


class SalaryResearchResponse(BaseModel):
    source: str  # posted | researched | none
    min: float | None = None
    max: float | None = None
    currency: str | None = None
    period: str | None = None
    suggested_answer: str = ""
    rationale: str = ""
    sources: list[SalarySourceModel] = Field(default_factory=list)
    model: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    web_search_used: bool = False
    fallback_reason: str | None = None
    has_posted_band: bool = False
    warnings: list[str] = Field(default_factory=list)


class ApplySalaryEstimateRequest(BaseModel):
    min: float
    max: float
    currency: str
    period: str
    label: str = "Market research estimate"


class QuestionIndexItem(BaseModel):
    folder: str
    created_at: str
    organization: str | None = None
    title: str | None = None
    question: Question


class QuestionIndexResponse(BaseModel):
    items: list[QuestionIndexItem]
    tracker_error: str | None = None


class QuestionCreate(BaseModel):
    text: str
    limit: Limit | None = None


class QuestionsCreate(BaseModel):
    questions: list[QuestionCreate]


class QuestionUpdate(BaseModel):
    text: str | None = None
    limit: Limit | None = None
    clear_limit: bool = False
    answer: str | None = None  # manual answer edit


class AnswerRequest(BaseModel):
    ids: list[str] | None = None  # default: every pending question


class RegenerateRequest(BaseModel):
    feedback: str | None = None


class QuestionOrderRequest(BaseModel):
    order: list[str]


class SettingsResponse(BaseModel):
    config: dict[str, Any]
    paths: dict[str, str]
    keys: dict[str, bool]
    tracker_exists: bool
    candidate_context_exists: bool
    qa_bank_exists: bool = False
    qa_bank_count: int = 0
    tracker_status: TrackerStatusResponse | None = None
