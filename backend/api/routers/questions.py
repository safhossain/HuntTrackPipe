"""Read-only index of application questions across every managed session."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ...excel.tracker import TrackerError
from ..deps import get_store, get_tracker
from ..models import QuestionIndexItem, QuestionIndexResponse

router = APIRouter(prefix="/questions", tags=["questions"])


def _text(value: Any) -> str | None:
    return (str(value).strip() or None) if value is not None else None


@router.get("", response_model=QuestionIndexResponse)
def list_questions() -> QuestionIndexResponse:
    """Every question from every session.json, newest application first, each
    application's questions in their saved order. Organization / title come from
    the Excel row when readable, else the engine's last written values."""
    rows: dict[str, dict[str, Any]] = {}
    tracker_error: str | None = None
    try:
        rows = {str(r.get("Folder")): r for r in get_tracker().read_all() if r.get("Folder")}
    except (TrackerError, OSError) as exc:
        tracker_error = str(exc)

    items: list[QuestionIndexItem] = []
    for session in get_store().list_sessions():
        if not session.qa.questions:
            continue
        src = rows.get(session.folder) or session.review.values
        organization, title = _text(src.get("Organization")), _text(src.get("Position_Title"))
        items.extend(
            QuestionIndexItem(
                folder=session.folder,
                created_at=session.created_at,
                organization=organization,
                title=title,
                question=q,
            )
            for q in session.qa.questions
        )
    return QuestionIndexResponse(items=items, tracker_error=tracker_error)
