"""Normalize LLM output + Jev direct values into Excel row values."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from ..compensation import BANDS_FIELD, MODEL_FIELDS, checked_bands, compensation_values, model_band, parse_bands
from ..locations import CITY_COL, COUNTRY_COL, REGION_COL, normalize_location
from ..sessions.models import JevDerived
from ..subroles import normalize_subroles
from .schema_builder import FIELD_TO_COLUMN, MAX_ROLE_CATEGORIES

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOCATION = {"location_country": COUNTRY_COL, "location_region": REGION_COL, "location_city": CITY_COL}


def parse_iso_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and _ISO.match(value.strip()):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _clean_str(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def row_values(derived: JevDerived, llm_output: dict[str, Any], posting_text: str | None = None) -> dict[str, Any]:
    """Return {Excel column: value} in Excel column order (deadline as date when ISO).

    The pay columns come from the model's chosen band when it passes
    ``compensation.model_band`` (checked against ``posting_text``), else from the
    Compensation text; a rejected band adds a warning to ``derived.warnings``."""
    out: dict[str, Any] = {}
    for fld, column in FIELD_TO_COLUMN.items():
        if column in derived.direct_values:
            out[column] = derived.direct_values[column]
            continue
        if fld not in llm_output:
            continue
        raw = llm_output[fld]
        if fld in _LOCATION:
            out[column] = None  # keeps column order; normalized together below
        if fld == "subrole_categories":
            cats = normalize_subroles((str(x) for x in (raw or []) if x is not None), MAX_ROLE_CATEGORIES)
            out[column] = ", ".join(cats) if cats else None
        elif fld == "deadline":
            out[column] = parse_iso_date(raw) or _clean_str(raw)
        else:
            out[column] = _clean_str(raw)
    asked = {fld: llm_output[fld] for fld in _LOCATION if fld in llm_output}
    if asked:
        loc = normalize_location(asked.get("location_country"), asked.get("location_region"), asked.get("location_city"))
        out.update({col: loc[col] for col in _LOCATION.values() if col in out or loc[col]})
    if "Compensation" in out:
        pay = compensation_values(out["Compensation"], out.get("Location_Country"))
        if out["Compensation"] is not None and any(f in llm_output for f in MODEL_FIELDS):
            band, problem = model_band(llm_output, posting_text)
            if band is None:
                derived.warnings.append(f"Pay band from the model not used ({problem}); read from the Compensation text.")
            else:
                pay.update({col: v for col, v in band.items() if v is not None})
        out.update(pay)
    return out


def pay_bands(derived: JevDerived, llm_output: dict[str, Any], values: dict[str, Any],
              posting_text: str | None = None) -> list[dict[str, Any]]:
    """Every band the posting lists, for ``Session.pay_bands``: the model's bands that pass
    ``compensation.checked_bands``, else the bands read from the Compensation text.
    Dropped bands add a warning to ``derived.warnings``. ``values`` is ``row_values``' result."""
    text = values.get("Compensation")
    if text is None:
        return []
    from_text = parse_bands(text, values.get("Location_Country"))
    if BANDS_FIELD not in llm_output:
        return from_text
    kept, problems = checked_bands(llm_output[BANDS_FIELD], posting_text)
    if problems:
        derived.warnings.append(f"Pay bands from the model dropped ({'; '.join(problems)}).")
    if not kept:
        return from_text
    return kept
