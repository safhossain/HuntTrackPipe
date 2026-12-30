from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ...compensation import PARSED_COLUMNS, parse_bands, parse_compensation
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
    ex = extract(text, cfg, use_jev=req.use_jev, use_llm=req.use_llm, posting_url=req.posting_url)
    return ExtractResponse(
        jev=ex.jev,
        llm=ex.llm,
        derived=ex.derived,
        values=ex.values,
        warnings=ex.warnings,
        duplicates=find_duplicates(cfg, text, ex.values),
        pay_bands=ex.pay_bands,
    )


@router.post("/compensation", response_model=CompensationParseResponse)
def parse_pay(req: CompensationParseRequest) -> CompensationParseResponse:
    """Read the pay bands (and the first band's structured columns) from a Compensation
    text. Writes nothing: the UI puts the result in the form for review before saving."""
    parsed = parse_compensation(req.text, req.country)
    if parsed is None:
        return CompensationParseResponse(values=dict.fromkeys(PARSED_COLUMNS), notes=["No number found in Compensation."])
    values = dict(zip(PARSED_COLUMNS, (parsed.min, parsed.max, parsed.currency, parsed.period)))
    bands = parse_bands(req.text, req.country)
    # The UI lists every band and applies none, so "the first band is used" would mislead.
    notes = [n for n in parsed.notes if not n.startswith("Several pay bands")]
    if len(bands) > 1:
        notes.append(f"Found {len(bands)} pay bands. Press Apply on the one that applies to you.")
    return CompensationParseResponse(values=values, notes=notes, bands=bands)
