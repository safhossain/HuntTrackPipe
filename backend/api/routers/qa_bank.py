"""Curated Q&A Bank CRUD, PII terms, local similarity search, and Plan B/C review."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException

from ...qa.bank import PIITermsStore, QABankEntry, QABankStore
from ...qa.pii import review_for_bank
from ...qa.similarity import find_similar
from ..deps import get_settings
from ..models import (
    BankReviewRequest,
    BankReviewResponse,
    PIIMatchModel,
    PIITermsUpdateRequest,
    QABankCreateRequest,
    QABankResponse,
    QABankUpdateRequest,
    SimilarCheckRequest,
    SimilarCheckResponse,
    SimilarEntryModel,
)

router = APIRouter(prefix="/qa-bank", tags=["qa-bank"])


def _bank_response() -> QABankResponse:
    cfg = get_settings()
    entries = QABankStore(cfg.qa_bank_abs).list_entries()
    terms = PIITermsStore(cfg.pii_terms_abs).list_terms()
    return QABankResponse(
        entries=entries,
        pii_terms=terms,
        bank_path=str(cfg.qa_bank_abs),
        pii_terms_path=str(cfg.pii_terms_abs),
    )


@router.get("", response_model=QABankResponse)
def get_qa_bank() -> QABankResponse:
    return _bank_response()


@router.post("/entries", response_model=QABankEntry)
def create_or_upsert_entry(req: QABankCreateRequest) -> QABankEntry:
    cfg = get_settings()
    return QABankStore(cfg.qa_bank_abs).add_or_update(
        question=req.question,
        answer=req.answer,
        voice_sample=req.voice_sample,
        tags=req.tags,
        source_folder=req.source_folder,
        source_question_id=req.source_question_id,
        entry_id=req.entry_id,
    )


@router.put("/entries/{entry_id}", response_model=QABankEntry)
def update_entry(entry_id: str, req: QABankUpdateRequest) -> QABankEntry:
    cfg = get_settings()
    return QABankStore(cfg.qa_bank_abs).update(
        entry_id,
        question=req.question,
        answer=req.answer,
        voice_sample=req.voice_sample,
        tags=req.tags,
    )


@router.delete("/entries/{entry_id}", response_model=QABankResponse)
def delete_entry(entry_id: str) -> QABankResponse:
    cfg = get_settings()
    QABankStore(cfg.qa_bank_abs).delete(entry_id)
    return _bank_response()


@router.put("/pii-terms", response_model=QABankResponse)
def update_pii_terms(req: PIITermsUpdateRequest) -> QABankResponse:
    cfg = get_settings()
    PIITermsStore(cfg.pii_terms_abs).set_terms(req.terms)
    return _bank_response()


@router.post("/similar", response_model=SimilarCheckResponse)
def search_similar(req: SimilarCheckRequest) -> SimilarCheckResponse:
    cfg = get_settings()
    entries = QABankStore(cfg.qa_bank_abs).list_entries()
    res = find_similar(
        req.text,
        entries,
        cfg,
        top_k=max(1, min(req.top_k, 15)),
        min_score=req.min_score,
        exclude_ids={req.exclude_entry_id} if req.exclude_entry_id else None,
    )
    return SimilarCheckResponse(
        matches=[SimilarEntryModel(entry=m.entry, score=m.score) for m in res.matches],
        backend_used=res.backend_used,
        fallback_reason=res.fallback_reason,
        warn_threshold=cfg.qa.similarity_warn_threshold,
    )


@router.post("/review", response_model=BankReviewResponse)
def review_candidate(req: BankReviewRequest) -> BankReviewResponse:
    if not req.question.strip() or not req.answer.strip():
        raise HTTPException(400, "Both question and answer text are required for review.")
    mode_override: Literal["plan_b", "plan_c"] | None = None
    if req.mode in ("plan_b", "plan_c"):
        mode_override = req.mode  # type: ignore[assignment]
    elif req.mode is not None:
        raise HTTPException(400, f"Unknown review mode {req.mode!r}; expected 'plan_b' or 'plan_c'.")

    cfg = get_settings()
    entries = QABankStore(cfg.qa_bank_abs).list_entries()
    res = review_for_bank(
        question=req.question,
        answer=req.answer,
        entries=entries,
        cfg=cfg,
        mode_override=mode_override,
        exclude_entry_id=req.exclude_entry_id,
    )
    return BankReviewResponse(
        mode_used=res.mode_used,
        redacted_answer=res.redacted_answer,
        pii_matches=[
            PIIMatchModel(
                category=m.category, text=m.text, placeholder=m.placeholder, start=m.start, end=m.end,
            )
            for m in res.pii_matches
        ],
        pii_notes=res.pii_notes,
        similar=[SimilarEntryModel(entry=m.entry, score=m.score) for m in res.similar],
        similarity_backend=res.similarity_backend,
        similarity_fallback_reason=res.similarity_fallback_reason,
        contradictions=res.contradictions,
        job_coupled=res.job_coupled,
        job_coupled_reason=res.job_coupled_reason,
        review_fallback_reason=res.review_fallback_reason,
        model=res.model,
    )
