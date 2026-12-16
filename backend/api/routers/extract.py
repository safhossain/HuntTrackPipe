from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ...compensation import PARSED_COLUMNS, parse_compensation
from ...duplicates import find_duplicates
from ...pipeline import extract
from ..deps import get_settings
from ..models import CompensationParseRequest, CompensationParseResponse, ExtractRequest, ExtractResponse

router = APIRouter(prefix="/extract", tags=["extract"])


@router.post("", response_model=ExtractResponse)
def run_extract(req: ExtractRequest) -> ExtractResponse:
    text = req.posting_text.strip()
    if not text:
        raise HTTPException(400, "Posting text is empty.")
    cfg = get_settings()
    ex = extract(text, cfg, use_jev=req.use_jev, use_llm=req.use_llm)
    return ExtractResponse(
        jev=ex.jev,
        llm=ex.llm,
        derived=ex.derived,
        values=ex.values,
        warnings=ex.warnings,
        duplicates=find_duplicates(cfg, text, ex.values),
    )


@router.post("/compensation", response_model=CompensationParseResponse)
def parse_pay(req: CompensationParseRequest) -> CompensationParseResponse:
    """Read the structured pay columns from a Compensation text. Writes nothing:
    the UI puts the result in the form, where the user reviews it before saving."""
    parsed = parse_compensation(req.text, req.country)
    if parsed is None:
        return CompensationParseResponse(values=dict.fromkeys(PARSED_COLUMNS), notes=["No number found in Compensation."])
    values = dict(zip(PARSED_COLUMNS, (parsed.min, parsed.max, parsed.currency, parsed.period)))
    return CompensationParseResponse(values=values, notes=parsed.notes)
