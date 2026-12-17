"""Exchange rates for the Compensation number line (backend/fx.py)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ...config import settings as get_settings
from ...fx import FxRates, FxUnavailable, get_rates

router = APIRouter(prefix="/fx", tags=["fx"])


@router.get("/rates", response_model=FxRates)
def fx_rates() -> FxRates:
    """Every rate against EUR (cached; ``stale`` when the last refresh failed). 503 without any."""
    try:
        return get_rates(get_settings())
    except FxUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
