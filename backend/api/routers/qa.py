"""Application questions."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, HTTPException

from ...columns import list_validation_options
from ...compensation import COMP_CURRENCY, COMP_MAX, COMP_MIN, COMP_PERIOD, COMP_SOURCE
from ...excel.tracker import TrackerError, TrackerLocked, tracker_write
from ...llm.client import client_for_task, selected_client as _default_selected_client
from ...qa.answer import ANSWERS_FILE, AnswerRun, answer_questions, write_answers_md

selected_client = _default_selected_client
from ...qa.bank import QABankStore
from ...qa.salary import answer_salary_expectation
from ...sessions.models import PayBand, Question, Session, utc_now
from ..deps import coerce_row_values, get_settings, get_store, get_tracker, report_model
from ..models import (
    AnswerRequest,
    ApplySalaryEstimateRequest,
    QAView,
    QuestionOrderRequest,
    QuestionsCreate,
    QuestionUpdate,
    RegenerateRequest,
    RowWriteResponse,
    SalaryResearchRequest,
    SalaryResearchResponse,
    SalarySourceModel,
)

router = APIRouter(prefix="/sessions/{folder}/qa", tags=["qa"])


def _load(folder: str) -> Session:
    try:
        return get_store().load(folder)
    except FileNotFoundError:
        raise HTTPException(404, f"No session for folder {folder!r}")


def _org_title(session: Session) -> tuple[str | None, str | None]:
    src = None
    try:
        src = get_tracker().read_row(session.folder)
    except (TrackerError, OSError):
        pass
    src = src or session.review.values
    org, title = src.get("Organization"), src.get("Position_Title")
    return (str(org).strip() or None) if org else None, (str(title).strip() or None) if title else None


def _view(
    session: Session,
    warnings: list[str] | None = None,
    fallback_notes: list[str] | None = None,
) -> QAView:
    cfg = get_settings()
    org, title = _org_title(session)
    folder = get_store().folder_path(session.folder)
    banked_ids = [
        e.source_question_id
        for e in QABankStore(cfg.qa_bank_abs).list_entries()
        if e.source_folder == session.folder and e.source_question_id
    ]
    return QAView(
        qa=session.qa,
        candidate_context_exists=cfg.candidate_context_abs.exists(),
        candidate_context_path=str(cfg.candidate_context_abs),
        answers_md=ANSWERS_FILE if (folder / ANSWERS_FILE).exists() else None,
        organization=org,
        title=title,
        warnings=warnings or [],
        banked_question_ids=banked_ids,
        review_mode=cfg.qa.review_mode,
        similarity_backend=cfg.qa.similarity_backend,
        fallback_notes=fallback_notes or [],
    )


def _save(session: Session, warnings: list[str] | None = None) -> QAView:
    """Save the question list after an edit to it."""
    return _write(session.folder, lambda s: setattr(s, "qa", session.qa), warnings)


def _write(
    folder: str,
    mutate: Callable[[Session], None],
    warnings: list[str] | None = None,
    fallback_notes: list[str] | None = None,
) -> QAView:
    store = get_store()
    session = store.update(folder, mutate)
    org, title = _org_title(session)
    write_answers_md(store.folder_path(folder), session, org, title)
    return _view(session, warnings, fallback_notes)


def _answer(session: Session, **kwargs) -> tuple[AnswerRun, Callable[[Session], None]]:
    """Run the model on ``session``, and return how to apply its answers to the
    copy on disk. Questions may have been edited during the call: a deleted one
    stays deleted, and an answer saved meanwhile is kept."""
    before = {q.id: (q.answer, q.answered_at) for q in session.qa.questions}
    cfg = get_settings()
    org, title = _org_title(session)
    if selected_client is not _default_selected_client:
        client = selected_client(cfg)
        _, model = cfg.resolve_task("qa")
    else:
        client, model = client_for_task(cfg, "qa")
    run = answer_questions(session, cfg, client, organization=org, title=title, model=model, **kwargs)

    def apply(fresh: Session) -> None:
        current = {q.id: q for q in fresh.qa.questions}
        for done in run.answered:
            q = current.get(done.id)
            if q is None or (q.answer, q.answered_at) != before[done.id]:
                continue
            for name in ("answer", "status", "answered_at", "model", "feedback", "note"):
                setattr(q, name, getattr(done, name))
            if q.text != done.text:
                q.note = "Question changed after it was answered; regenerate if needed."
        for key, value in run.usage.items():
            fresh.qa.usage[key] = fresh.qa.usage.get(key, 0) + value
        if run.answered:
            fresh.qa.last_answered_at = session.qa.last_answered_at

    return run, apply


def _question(session: Session, qid: str) -> Question:
    for q in session.qa.questions:
        if q.id == qid:
            return q
    raise HTTPException(404, f"No question {qid!r}")


@router.get("", response_model=QAView)
def get_qa(folder: str) -> QAView:
    return _view(_load(folder))


@router.post("/questions", response_model=QAView)
def add_questions(folder: str, req: QuestionsCreate) -> QAView:
    session = _load(folder)
    added = 0
    for item in req.questions:
        text = " ".join(item.text.split())
        if not text:
            continue
        session.qa.questions.append(Question(text=text, limit=item.limit))
        added += 1
    if not added:
        raise HTTPException(400, "No question text given.")
    return _save(session)


@router.put("/questions/order", response_model=QAView)
def reorder_questions(folder: str, req: QuestionOrderRequest) -> QAView:
    session = _load(folder)
    by_id = {q.id: q for q in session.qa.questions}
    if sorted(req.order) != sorted(by_id):
        raise HTTPException(400, "order must list every question id exactly once.")
    session.qa.questions = [by_id[i] for i in req.order]
    return _save(session)


@router.put("/questions/{qid}", response_model=QAView)
def update_question(folder: str, qid: str, req: QuestionUpdate) -> QAView:
    session = _load(folder)
    q = _question(session, qid)
    if req.text is not None:
        text = " ".join(req.text.split())
        if not text:
            raise HTTPException(400, "Question text cannot be empty.")
        if text != q.text:
            q.text = text
            if q.answer:
                q.note = "Question changed after it was answered; regenerate if needed."
    if req.clear_limit:
        q.limit = None
    elif req.limit is not None:
        q.limit = req.limit
    if req.answer is not None:
        ans = req.answer.strip()
        if ans:
            q.answer, q.status, q.model, q.answered_at, q.note = ans, "answered", "manual", utc_now(), None
        else:
            q.answer, q.status, q.model, q.answered_at, q.note = None, "pending", None, None, None
    return _save(session)


@router.delete("/questions/{qid}", response_model=QAView)
def delete_question(folder: str, qid: str) -> QAView:
    session = _load(folder)
    q = _question(session, qid)
    session.qa.questions.remove(q)
    return _save(session)


@router.post("/answer", response_model=QAView)
def answer_pending(folder: str, req: AnswerRequest) -> QAView:
    session = _load(folder)
    run, apply = _answer(session, ids=req.ids)
    if not run.answered and not run.warnings:
        raise HTTPException(400, "No pending questions.")
    fb = [run.fallback_reason] if run.fallback_reason else []
    return _write(folder, apply, run.warnings, fb)


@router.post("/regenerate/{qid}", response_model=QAView)
def regenerate(folder: str, qid: str, req: RegenerateRequest) -> QAView:
    session = _load(folder)
    q = _question(session, qid)
    fb = (req.feedback or "").strip() or None
    run, apply = _answer(session, ids=[q.id], feedback={q.id: fb} if fb else None)
    fb_notes = [run.fallback_reason] if run.fallback_reason else []
    return _write(folder, apply, run.warnings, fb_notes)


@router.post("/salary", response_model=SalaryResearchResponse)
def salary_expectation(folder: str, req: SalaryResearchRequest) -> SalaryResearchResponse:
    """Posted pay band first (0 remote LLM calls); set ``research=true`` for independent
    market research with zero candidate details."""
    session = _load(folder)
    row = None
    try:
        row = get_tracker().read_row(folder)
    except (TrackerError, OSError):
        pass
    q_text = req.question_text
    q_limit = req.limit
    if req.question_id:
        q = _question(session, req.question_id)
        q_text = q_text or q.text
        q_limit = q_limit or q.limit
    res = answer_salary_expectation(
        session, row, get_settings(), question_text=q_text, limit=q_limit, research=req.research,
    )
    return SalaryResearchResponse(
        source=res.source,
        min=res.min,
        max=res.max,
        currency=res.currency,
        period=res.period,
        suggested_answer=res.suggested_answer,
        rationale=res.rationale,
        sources=[SalarySourceModel(title=s["title"], url=s["url"]) for s in res.sources],
        model=res.model,
        usage=res.usage,
        web_search_used=res.web_search_used,
        fallback_reason=res.fallback_reason,
        has_posted_band=res.has_posted_band,
        warnings=res.warnings,
    )


@router.post("/salary/apply-estimate", response_model=RowWriteResponse)
@tracker_write()
def apply_salary_estimate(folder: str, req: ApplySalaryEstimateRequest) -> RowWriteResponse:
    """Save an accepted market-researched salary range as ``Comp_Source=Estimated``
    in the tracker row and append/update a matching band in ``session.pay_bands``."""
    store = get_store()
    _load(folder)
    tracker = get_tracker()
    cfg = get_settings()
    raw_values = {
        COMP_MIN: req.min,
        COMP_MAX: req.max,
        COMP_CURRENCY: req.currency,
        COMP_PERIOD: req.period,
        COMP_SOURCE: "Estimated",
    }
    values = coerce_row_values(raw_values)
    force = set(values)
    new_band = PayBand(
        label=req.label.strip() or "Market research estimate",
        min=req.min,
        max=req.max,
        currency=req.currency,
        period=req.period,
    )

    def _add_band(s: Session) -> None:
        s.pay_bands = [b for b in s.pay_bands if b.label != new_band.label]
        s.pay_bands.append(new_band)

    try:
        tracker.check_writable()
        report = tracker.write_row(
            folder,
            values,
            force_columns=force,
            list_options=list_validation_options(cfg),
            session_update=lambda result: store.update_with_workbook(folder, folder, result.written, mutate=_add_band),
        )
    except TrackerLocked:
        def queue(s: Session) -> None:
            _add_band(s)
            prev = s.review.pending_write or {"values": {}, "force_columns": []}
            s.review.pending_write = {
                "values": {**prev.get("values", {}), **raw_values},
                "force_columns": sorted(set(prev.get("force_columns", [])) | force),
            }

        store.update(folder, queue)
        raise
    return RowWriteResponse(folder=folder, report=report_model(report), row=tracker.read_row(folder))
