from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException

from ...columns import EXTRACTED_COLUMNS, REAPPLIED_COLUMN, list_validation_options
from ...duplicates import posting_hash
from ...excel.tracker import TrackerError, TrackerLocked, tracker_write
from ...files.trash import discard
from ...locations import CITY_COL, COUNTRY_COL, REGION_COL, metros
from ...naming import folder_with_identity, folder_with_requisition, sanitize
from ...pipeline import Extraction, create_application, duplicate_application, extract
from ...sessions.models import PayLine, Posting, Reapply, Session, StageEntry
from ..deps import coerce_row_values, get_settings, get_store, get_tracker, report_model
from ..models import (
    CreateSessionRequest,
    CreateSessionResponse,
    DiffEntry,
    DuplicateSessionRequest,
    ExtractResponse,
    PostingText,
    ReapplyRequest,
    ReextractRequest,
    ReextractResponse,
    RowWriteRequest,
    RowWriteResponse,
    SessionDetail,
    NotesRequest,
    NotesResponse,
    SessionFlagsRequest,
    SessionListResponse,
    SessionSummary,
    StageHistoryRequest,
    WriteReportModel,
)

log = logging.getLogger("htp.api")

router = APIRouter(prefix="/sessions", tags=["sessions"])


def _rows_by_folder() -> tuple[dict[str, dict[str, Any]], str | None]:
    try:
        rows = get_tracker().read_all()
    except (TrackerError, OSError) as exc:
        return {}, str(exc)
    return {str(r.get("Folder")): r for r in rows if r.get("Folder")}, None


def _metros(row: dict[str, Any] | None) -> list[str]:
    if not row:
        return []
    return metros(row.get(CITY_COL), row.get(REGION_COL), row.get(COUNTRY_COL))


@router.get("", response_model=SessionListResponse)
def list_sessions() -> SessionListResponse:
    store = get_store()
    rows, err = _rows_by_folder()
    sessions = [
        SessionSummary(
            folder=s.folder,
            created_at=s.created_at,
            upload_mode=s.upload_mode,
            pending_write=s.review.pending_write is not None,
            row=rows.get(s.folder),
            metros=_metros(rows.get(s.folder)),
            stages=s.stages,
            exclude_time_metrics=s.exclude_time_metrics,
        )
        for s in store.list_sessions()
    ]
    return SessionListResponse(sessions=sessions, unmanaged=store.unmanaged_folders(), tracker_error=err)


@router.post("", response_model=CreateSessionResponse)
@tracker_write()
def create_session(req: CreateSessionRequest) -> CreateSessionResponse:
    text = req.posting_text.strip()
    coerced = coerce_row_values(req.extraction.values)
    if not text and not coerced.get("Organization") and not coerced.get("Position_Title"):
        raise HTTPException(400, "Posting text is empty (enter at least an Organization or Position Title for manual creation).")
    ex = Extraction(
        jev=req.extraction.jev,
        llm=req.extraction.llm,
        derived=req.extraction.derived,
        values=coerced,
        warnings=req.extraction.warnings,
        pay_bands=[b.model_dump() for b in req.extraction.pay_bands],
    )
    session, report = create_application(
        get_settings(),
        posting_text=text,
        posting_url=(req.posting_url or "").strip() or None,
        extraction=ex,
        manual=coerce_row_values(req.manual),
        allow_duplicate=req.allow_duplicate,
        exclude_time_metrics=req.exclude_time_metrics,
    )
    return CreateSessionResponse(session=session, report=report_model(report))


def _load_or_404(folder: str):
    store = get_store()
    try:
        return store, store.load(folder)
    except FileNotFoundError:
        raise HTTPException(404, f"No session for folder {folder!r}")


@router.get("/{folder}", response_model=SessionDetail)
def get_session(folder: str) -> SessionDetail:
    _, session = _load_or_404(folder)
    row, err = None, None
    try:
        row = get_tracker().read_row(folder)
    except (TrackerError, OSError) as exc:
        err = str(exc)
    return SessionDetail(session=session, row=row, row_error=err)


@router.delete("/{folder}")
@tracker_write()
def delete_session(folder: str) -> dict[str, str | None]:
    store = get_store()
    path = store.folder_path(folder)
    if (folder not in store.existing_folder_names()
            or path.resolve() != store.root.resolve() / folder
            or store.load(folder).folder != folder):
        raise HTTPException(404, "No managed application with this folder name.")
    tracker = get_tracker()
    if tracker.path.resolve().is_relative_to(path.resolve()):
        raise HTTPException(409, "The tracker is inside this application folder.")
    tracker.check_writable()
    staged = store.root / f".htp-delete-{uuid4().hex}"
    try:
        path.rename(staged)
        try:
            tracker.delete_row(folder)
        except Exception:
            staged.rename(path)
            raise
    except PermissionError as exc:
        raise HTTPException(409, "Close Excel and any open application files, then retry.") from exc
    try:
        # Back under its own name first, so the Recycle Bin shows (and restores) the real folder.
        try:
            staged.rename(path)
            staged = path
        except OSError:
            pass
        discard(staged)
    except OSError:
        log.exception("Could not finish removing %s for %s", staged, folder)
        return {"warning": f"Application removed. Close any open files and remove the remaining folder: {staged}"}
    return {"warning": None}


@router.post("/{folder}/duplicate", response_model=CreateSessionResponse)
@tracker_write()
def duplicate_session(folder: str, req: DuplicateSessionRequest) -> CreateSessionResponse:
    """Clone this application into a new folder dated today.

    Copies posting + Jev/LLM; files and Q&A start empty. Pass ``values`` to
    change identifying fields (e.g. Requisition_ID) before the folder is named.
    """
    _, source = _load_or_404(folder)
    session, report = duplicate_application(
        get_settings(),
        source,
        values=coerce_row_values(req.values),
    )
    return CreateSessionResponse(session=session, report=report_model(report))


@router.put("/{folder}/notes", response_model=NotesResponse)
def put_session_notes(folder: str, req: NotesRequest) -> NotesResponse:
    """Free-text Notes tab body (session.json only)."""
    store, _ = _load_or_404(folder)
    session = store.update(folder, lambda s: setattr(s, "notes", req.notes))
    return NotesResponse(notes=session.notes)


@router.put("/{folder}/pay-line", response_model=PayLine)
def put_session_pay_line(folder: str, req: PayLine) -> PayLine:
    """The ends of the Compensation card's number line (session.json only; null = automatic)."""
    store, _ = _load_or_404(folder)
    session = store.update(folder, lambda s: setattr(s, "pay_line", req))
    return session.pay_line


@router.put("/{folder}/stages", response_model=list[StageEntry])
def put_session_stages(folder: str, req: StageHistoryRequest) -> list[StageEntry]:
    """Ordered pipeline stages this application reached (session.json only)."""
    store, _ = _load_or_404(folder)
    session = store.update(folder, lambda s: setattr(s, "stages", list(req.stages)))
    return session.stages


@router.put("/{folder}/flags", response_model=SessionFlagsRequest)
def put_session_flags(folder: str, req: SessionFlagsRequest) -> SessionFlagsRequest:
    """Per-session analytics flags (session.json only)."""
    store, _ = _load_or_404(folder)
    session = store.update(folder, lambda s: setattr(s, "exclude_time_metrics", req.exclude_time_metrics))
    return SessionFlagsRequest(exclude_time_metrics=session.exclude_time_metrics)


@router.put("/{folder}/posting", response_model=Posting)
def put_session_posting(folder: str, req: PostingText) -> Posting:
    if not req.text.strip():
        raise HTTPException(400, "Posting text is empty.")
    return get_store().update_posting(folder, req.text, posting_hash(req.text))


FOLDER_COLUMNS = ("Requisition_ID", "Organization", "Position_Title")


def _renamed_folder(store, folder: str, session: Session, row: dict[str, Any] | None,
                    values: dict[str, Any], force: set[str]) -> str:
    """The folder name after this write: the folder carries the requisition ID,
    organization and position title, so changing any of them renames it."""
    current = {col: (row or session.review.values).get(col) for col in FOLDER_COLUMNS}
    applied = {
        col: values[col] for col in FOLDER_COLUMNS
        if col in values and (col in force or (values[col] is not None and current[col] in (None, "", values[col])))
    }
    if any(sanitize(applied[col]) != sanitize(current[col]) for col in ("Organization", "Position_Title") if col in applied):
        new = {**current, **applied}
        return folder_with_identity(
            folder, *(new[col] for col in FOLDER_COLUMNS), store.existing_folder_names(),
            base_path_len=len(str(store.root)),
        )
    if "Requisition_ID" in applied:
        previous = [current["Requisition_ID"], session.review.values.get("Requisition_ID")]
        return folder_with_requisition(folder, applied["Requisition_ID"], previous)
    return folder


NON_PROGRESSED_STATUSES = {"", "Not Applied", "Applied"}


@router.put("/{folder}/row", response_model=RowWriteResponse)
@tracker_write()
def write_row(folder: str, req: RowWriteRequest) -> RowWriteResponse:
    """Write edited cells. Columns in ``force_columns`` overwrite existing values;
    everything else is fill-only-empty. ``pay_bands`` (when given) replaces the saved
    bands in the same save; with no cells to write, only session.json changes."""
    store, session = _load_or_404(folder)
    values = coerce_row_values(req.values)
    tracker = get_tracker()
    bands = req.pay_bands

    def set_bands(s: Session) -> None:
        if bands is not None:
            s.pay_bands = list(bands)

    if not values and bands is not None:  # bands live in session.json only: Excel may stay open
        updated = store.update(folder, set_bands)
        row = tracker.read_row(folder)
        report = WriteReportModel(row=tracker.find_row(folder) or 0, created=False)
        return RowWriteResponse(folder=folder, report=report, row=row, stages=updated.stages)
    lists = list_validation_options(get_settings())
    force = set(req.force_columns)
    target = folder
    saved_stages: list[StageEntry] | None = None
    try:
        tracker.check_writable()
        if any(col in values for col in FOLDER_COLUMNS):
            target = _renamed_folder(store, folder, session, tracker.read_row(folder), values, force)
            if target != folder and req.confirmed_folder != target:
                raise HTTPException(409, {"rename_to": target})

        def _after_write(result):
            def _mutate(s: Session) -> None:
                nonlocal saved_stages
                set_bands(s)
                status = result.written.get("Application_Status")
                if isinstance(status, str) and status.strip() and status.strip() not in NON_PROGRESSED_STATUSES:
                    st = status.strip()
                    if not s.stages or s.stages[-1].stage != st:
                        s.stages.append(StageEntry(stage=st, date=date.today().isoformat()))
                saved_stages = list(s.stages)

            return store.update_with_workbook(folder, target, result.written, mutate=_mutate)

        report = tracker.write_row(
            folder, values, force_columns=force, list_options=lists,
            new_folder=target if target != folder else None,
            session_update=_after_write,
        )
    except PermissionError as exc:
        raise HTTPException(409, "Close Excel and any open application files, then retry.") from exc
    except TrackerLocked:
        # The cells wait for Excel to close (Retry); the bands need no workbook and are saved now.
        def queue(s: Session) -> None:
            set_bands(s)
            prev = s.review.pending_write or {"values": {}, "force_columns": []}
            s.review.pending_write = {
                "values": {**prev.get("values", {}), **req.values},
                "force_columns": sorted(set(prev.get("force_columns", [])) | set(req.force_columns)),
            }

        store.update(folder, queue)
        raise
    return RowWriteResponse(folder=target, report=report_model(report), row=tracker.read_row(target), stages=saved_stages)


def _text(v: Any) -> str | None:
    return (str(v).strip() or None) if v is not None else None


@router.post("/{folder}/reapply", response_model=RowWriteResponse)
@tracker_write()
def reapply(folder: str, req: ReapplyRequest) -> RowWriteResponse:
    """Mark the one allowed re-apply: Reapplied_Date = ``date`` (default today),
    Application_Status = Applied, Outcome = Pending. The previous status and outcome
    are kept in session.json, saved together with the workbook."""
    store, session = _load_or_404(folder)
    tracker = get_tracker()
    tracker.check_writable()
    if REAPPLIED_COLUMN not in tracker.headers():
        raise HTTPException(
            400,
            f"The tracker has no {REAPPLIED_COLUMN} column yet. Close Excel and run: "
            "python -m scripts.one_time.migrate_reapplied_date",
        )
    row = tracker.read_row(folder)
    if row is None:
        raise HTTPException(400, "This application has no tracker row yet. Save the row first.")
    applied = _norm(row.get("Applied_Date"))
    if not isinstance(applied, str) or len(applied) < 10:
        raise HTTPException(400, "Set Applied_Date before marking a re-apply.")
    if _norm(row.get(REAPPLIED_COLUMN)) is not None:
        raise HTTPException(
            409, f"Already re-applied on {_norm(row[REAPPLIED_COLUMN])}. Edit or clear Reapplied_Date in the tracker row instead.",
        )
    when = req.date or date.today()
    try:
        too_early = when < date.fromisoformat(applied[:10])
    except ValueError:
        raise HTTPException(400, f"Applied_Date {applied!r} is not a date; fix it before marking a re-apply.")
    if too_early:
        raise HTTPException(400, f"The re-apply date cannot be before Applied_Date ({applied[:10]}).")

    def record(s: Session) -> None:
        s.reapply = Reapply(
            date=when.isoformat(),
            previous_status=_text(row.get("Application_Status")),
            previous_outcome=_text(row.get("Outcome")),
            previous_stages=list(s.stages),
        )
        s.stages = []

    values = {REAPPLIED_COLUMN: when, "Application_Status": "Applied", "Outcome": "Pending"}
    report = tracker.write_row(
        folder, values, force_columns=set(values), list_options=list_validation_options(get_settings()),
        session_update=lambda result: store.update_with_workbook(folder, folder, result.written, mutate=record),
    )
    log.info(
        "reapply %s on %s (was %s / %s)",
        folder, when.isoformat(), _text(row.get("Application_Status")), _text(row.get("Outcome")),
    )
    return RowWriteResponse(folder=folder, report=report_model(report), row=tracker.read_row(folder))


def _norm(v: Any) -> Any:
    """Comparable form of a cell / extracted value (dates -> ISO, blanks -> None)."""
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def row_diff(current: dict[str, Any] | None, proposed: dict[str, Any]) -> list[DiffEntry]:
    """Per-column comparison for every extracted column (never manual/engine ones)."""
    current = current or {}
    out: list[DiffEntry] = []
    for col in EXTRACTED_COLUMNS:
        cur, new = _norm(current.get(col)), _norm(proposed.get(col))
        out.append(DiffEntry(column=col, current=cur, proposed=new, changed=cur != new))
    return out


@router.post("/{folder}/reextract", response_model=ReextractResponse)
def reextract(folder: str, req: ReextractRequest) -> ReextractResponse:
    """Run Jev/LLM again on the stored posting and return a per-column diff
    against the Excel row. Nothing is written; the UI applies chosen columns
    through ``PUT /row`` with ``force_columns``. The new Jev/LLM records replace
    the ones in session.json so the Log tab shows the latest run."""
    store, session = _load_or_404(folder)
    cfg = get_settings()
    ex = extract(session.posting.text, cfg, use_jev=req.use_jev, use_llm=req.use_llm, task="reextraction")
    row = None
    try:
        row = get_tracker().read_row(folder)
    except (TrackerError, OSError) as exc:
        log.warning("reextract %s: tracker unreadable (%s); diffing against session values", folder, exc)
    baseline = row if row is not None else session.review.values
    def record(s: Session) -> None:
        if ex.jev is not None:
            s.jev = ex.jev
        if ex.llm is not None:
            s.llm = ex.llm

    store.update(folder, record)
    diff = row_diff(baseline, ex.values)
    log.info("reextract %s: %d column(s) differ", folder, sum(d.changed for d in diff))
    return ReextractResponse(
        extraction=ExtractResponse(
            jev=ex.jev, llm=ex.llm, derived=ex.derived, values=ex.values, warnings=ex.warnings, pay_bands=ex.pay_bands,
        ),
        row=row,
        diff=diff,
    )


@router.post("/{folder}/row/retry", response_model=RowWriteResponse)
@tracker_write()
def retry_pending(folder: str, confirmed_folder: str | None = None) -> RowWriteResponse:
    _, session = _load_or_404(folder)
    pending = session.review.pending_write
    if not pending:
        raise HTTPException(400, "Nothing pending for this session.")
    return write_row(folder, RowWriteRequest(**pending, confirmed_folder=confirmed_folder))
