"""FastAPI app.  Run:  uvicorn backend.main:app --reload --reload-dir backend --port 8010"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime, time, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.routers import extract, files, fx, qa, qa_bank, questions, sessions, settings
from .columns import EDITABLE_OPTION_COLUMNS
from .config import Settings, settings as get_settings
from .duplicates import DuplicateError
from .excel.dropdown_sync import compare_dropdowns, dropdown_cache, record_dropdowns
from .excel.lock_watch import lock_watch
from .excel.tracker import Tracker, TrackerError, TrackerLocked
from .files.convert import ConversionError
from .jev.client import JevError
from .llm.client import LLMError
from .logs import setup_logging
from .qa.answer import CandidateContextMissing
from .sessions.store import SessionLockTimeout

log = logging.getLogger("htp.api")


def _mark_ghosted() -> None:
    cfg = get_settings()
    try:
        count = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep).mark_ghosted_applications(date.today())
        if count:
            log.info("marked %d application(s) Ghosted", count)
    except TrackerLocked:
        pass  # The unlock callback retries with fresh workbook values.
    except Exception:
        log.exception("could not check for Ghosted applications")


async def _check_at_midnight() -> None:
    while True:
        tomorrow = datetime.combine(date.today() + timedelta(days=1), time.min)
        await asyncio.sleep(max(1, tomorrow.timestamp() - datetime.now().timestamp()))
        await asyncio.to_thread(_mark_ghosted)


def _startup_tracker_sync(cfg: Settings) -> None:
    """Run Ghosted check + dropdown comparison in a single workbook open."""
    if not cfg.tracker_abs.exists():
        return
    try:
        changed, excel_lists = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep).startup_check(
            date.today(), EDITABLE_OPTION_COLUMNS,
        )
        if changed:
            log.info("marked %d application(s) Ghosted", changed)
        result = record_dropdowns(cfg, excel_lists)
        log.info("tracker startup sync complete; dropdown_sync=%s", result.status)
    except TrackerLocked:
        pass  # The unlock callback retries with fresh workbook values.
    except Exception:
        log.exception("could not run startup tracker check")


def _on_tracker_unlocked() -> None:
    """sigOFF: safe to open the workbook — refresh ghosted + dropdown drift once."""
    cfg = get_settings()
    dropdown_cache.clear()
    try:
        changed, excel_lists = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep).startup_check(
            date.today(), EDITABLE_OPTION_COLUMNS,
        )
        if changed:
            log.info("marked %d application(s) Ghosted", changed)
        result = record_dropdowns(cfg, excel_lists)
        log.info("tracker unlocked; dropdown_sync=%s", result.status)
    except TrackerLocked:
        pass
    except Exception:
        log.exception("could not refresh tracker after unlock")
        compare_dropdowns(cfg, locked=False, force=True)


@asynccontextmanager
async def _lifespan(_: FastAPI):
    cfg = get_settings()
    path = setup_logging(cfg)
    lock_watch.set_unlock_callback(_on_tracker_unlocked)
    snap = lock_watch.start(cfg.tracker_abs)
    startup_sync: asyncio.Task[None] | None = None
    if not snap.locked:
        if os.environ.get("HTP_BG_STARTUP") == "1":
            # Real server launch (scripts/app.py): run workbook check in the background
            # so /api/health answers immediately.
            startup_sync = asyncio.create_task(asyncio.to_thread(_startup_tracker_sync, cfg))
        else:
            _startup_tracker_sync(cfg)
    log.info(
        "API started; applications_dir=%s tracker=%s log=%s locked=%s watching=%s",
        cfg.applications_abs, cfg.tracker_abs, path, snap.locked, snap.watching,
    )
    daily_check = asyncio.create_task(_check_at_midnight())
    try:
        yield
    finally:
        daily_check.cancel()
        with suppress(asyncio.CancelledError):
            await daily_check
        if startup_sync is not None:
            with suppress(asyncio.CancelledError, Exception):
                await startup_sync
        lock_watch.stop()
        log.info("API stopped")


app = FastAPI(title="HuntTrackPipe API", version="0.1.0", lifespan=_lifespan)

API = "/api"
app.include_router(extract.router, prefix=API)
app.include_router(sessions.router, prefix=API)
app.include_router(files.router, prefix=API)
app.include_router(qa.router, prefix=API)
app.include_router(qa_bank.router, prefix=API)
app.include_router(questions.router, prefix=API)
app.include_router(settings.router, prefix=API)
app.include_router(fx.router, prefix=API)


@app.get(f"{API}/health")
def health() -> dict:
    return {"ok": True}


def _mount_spa() -> None:
    """Serve the pre-built Vue SPA when present (single-process serve mode via scripts/app.py)."""
    if os.environ.get("HTP_SERVE_UI", "1") == "0":
        return
    dist_dir = Path(
        os.environ.get("HTP_DIST_DIR")
        or (Path(__file__).resolve().parent.parent / "frontend" / "dist")
    ).resolve()
    index_html = dist_dir / "index.html"
    if not index_html.is_file():
        return
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa_assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, "Not Found")
        if full_path:
            candidate = (dist_dir / full_path).resolve()
            if candidate.is_relative_to(dist_dir) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(index_html)


_mount_spa()


def _err(status: int, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": str(exc), "type": type(exc).__name__})


@app.exception_handler(TrackerLocked)
async def _locked(_: Request, exc: TrackerLocked):
    return _err(423, exc)


@app.exception_handler(TrackerError)
async def _tracker(_: Request, exc: TrackerError):
    return _err(400, exc)


@app.exception_handler(JevError)
async def _jev(_: Request, exc: JevError):
    log.error("jev: %s", exc)
    return _err(502, exc)


@app.exception_handler(LLMError)
async def _llm(_: Request, exc: LLMError):
    log.error("llm: %s", exc)
    return _err(502, exc)


@app.exception_handler(DuplicateError)
async def _duplicate(_: Request, exc: DuplicateError):
    return JSONResponse(
        status_code=409,
        content={"detail": str(exc), "type": "DuplicateError", "duplicates": [d.model_dump() for d in exc.hits]},
    )


@app.exception_handler(SessionLockTimeout)
async def _session_lock(_: Request, exc: SessionLockTimeout):
    return _err(423, exc)  # another HTP process (e.g. a maintenance script) is writing sessions


@app.exception_handler(FileExistsError)
async def _exists(_: Request, exc: FileExistsError):
    return _err(409, exc)


@app.exception_handler(CandidateContextMissing)
async def _no_context(_: Request, exc: CandidateContextMissing):
    return _err(412, exc)  # precondition: the user must write candidate_context.txt first


@app.exception_handler(FileNotFoundError)
async def _missing(_: Request, exc: FileNotFoundError):
    return _err(404, exc)


@app.exception_handler(ConversionError)
async def _conversion(_: Request, exc: ConversionError):
    log.error("files: %s", exc)
    return _err(400, exc)


@app.exception_handler(ValueError)
async def _value(_: Request, exc: ValueError):
    return _err(400, exc)


@app.exception_handler(RuntimeError)
async def _runtime(_: Request, exc: RuntimeError):
    # e.g. missing API key from config.api_key()
    log.exception("unhandled: %s", exc)
    return _err(500, exc)
