"""Structured pay columns derived from the free-text ``Compensation`` column.

``Compensation`` keeps the posting's wording. These columns hold the band that
applies to this application, as numbers Excel can sort and filter:

* ``Comp_Min`` / ``Comp_Max``: numbers (equal for a single figure).
* ``Comp_Currency``: CAD, USD, EUR or GBP. The text's own currency wins; a bare
  ``$`` never decides it; otherwise ``Location_Country``; otherwise blank.
* ``Comp_Period``: Year or Hour. The text's own wording wins; otherwise a top
  figure under 500 means Hour and 10,000 or more means Year; otherwise blank.
* ``Comp_Source``: Posted (from the posting) or Estimated (the user's guess).

Which band: the extraction model picks the band that applies to the candidate
(``model_band``; its figures must appear in the posting). Without an accepted
model band, the parser reads the text: with several bands, separated by ``;``,
the first is used and a note asks the user to check which band applies.

No imports from the rest of the backend, so the tracker, the API and the
scripts can all use it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

COMP_MIN = "Comp_Min"
COMP_MAX = "Comp_Max"
COMP_CURRENCY = "Comp_Currency"
COMP_PERIOD = "Comp_Period"
COMP_SOURCE = "Comp_Source"
# Filled from the text by ``compensation_values`` (Comp_Source is not: it is the user's call).
PARSED_COLUMNS: tuple[str, ...] = (COMP_MIN, COMP_MAX, COMP_CURRENCY, COMP_PERIOD)
COMP_COLUMNS: tuple[str, ...] = (*PARSED_COLUMNS, COMP_SOURCE)
# Excel cells that hold numbers (number format + "decimal >= 0" validation).
NUMBER_COLUMNS: tuple[str, ...] = (COMP_MIN, COMP_MAX)

CURRENCIES = ["CAD", "USD", "EUR", "GBP"]
PERIODS = ["Year", "Hour"]
SOURCES = ["Posted", "Estimated"]
POSTED, ESTIMATED = SOURCES

COUNTRY_CURRENCY = {"Canada": "CAD", "United States": "USD", "United Kingdom": "GBP", "Ireland": "EUR"}
HOURLY_BELOW = 500
YEARLY_FROM = 10_000

_CURRENCY_PATTERNS = (
    ("CAD", re.compile(r"\bCAD\b|\bCA?\$", re.I)),
    ("USD", re.compile(r"\bUSD\b|\bUS\$", re.I)),
    ("EUR", re.compile(r"\bEUR\b|€", re.I)),
    ("GBP", re.compile(r"\bGBP\b|£", re.I)),
)
_HOUR = re.compile(r"hour|/\s*hr\b|\bhr\b|hourly|l[’']heure", re.I)
_YEAR = re.compile(r"year|annual|annum|yearly|/\s*yr\b", re.I)
# "70,000/70 000" (English/French): keep the English figure.
_BILINGUAL = re.compile(r"(\d[\d,.]*)\s*/\s*\d[\d ]*\d")
_PARENS = re.compile(r"\([^)]*\)")
_AMOUNT = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*([kK])?(?![\w])")


@dataclass
class ParsedPay:
    min: int | float
    max: int | float
    currency: str | None
    period: str | None
    notes: list[str] = field(default_factory=list)


def _number(text: str, decimals: str | None, k: str | None) -> float:
    n = float(text.replace(",", "") + (decimals or ""))
    return n * 1000 if k else n


def _tidy(n: float) -> int | float:
    return int(n) if float(n).is_integer() else round(n, 2)


def parse_amount(value: Any) -> int | float | None:
    """One number typed by a person or read from Excel: 85000, "85,000", "$85k", "21.50".
    Blank -> None. Raises ValueError for text that is not one number."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _tidy(float(value))
    s = str(value).strip()
    if not s:
        return None
    cleaned = re.sub(r"^(?:CAD|USD|EUR|GBP|CA|US)?\s*[$€£]?\s*", "", s, flags=re.I).strip()
    m = re.fullmatch(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*([kK])?", cleaned)
    if not m:
        raise ValueError(f"Not a number: {s!r}. Type digits only, e.g. 85000 or 21.50.")
    return _tidy(_number(m.group(1), m.group(2), m.group(3)))


def _currency(text: str) -> str | None:
    for code, pattern in _CURRENCY_PATTERNS:
        if pattern.search(text):
            return code
    return None


def parse_compensation(text: Any, country: Any = None) -> ParsedPay | None:
    """The pay band in ``text``; None when it holds no number."""
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        text = str(text)
    raw = str(text).strip()
    if not raw:
        return None
    notes: list[str] = []
    bands = [b for b in (part.strip() for part in raw.split(";")) if b]
    band = bands[0] if bands else raw
    if len(bands) > 1:
        notes.append("Several pay bands; the first is used. Check which one applies to you.")
    band = _PARENS.sub(" ", _BILINGUAL.sub(r"\1", band))

    found = [(m, _number(m.group(1), m.group(2), m.group(3))) for m in _AMOUNT.finditer(band)]
    amounts = [n for _, n in found[:2]]
    if not amounts:
        return None
    # "$65,000 - 75,000" is fine; "60k-107" (k only on the first figure) scales the second too.
    if len(found) >= 2 and found[0][0].group(3) and not found[1][0].group(3) and amounts[1] < 1000:
        amounts[1] *= 1000
    lo, hi = min(amounts), max(amounts)

    currency = _currency(band) or _currency(raw)
    if currency is None and isinstance(country, str):
        currency = COUNTRY_CURRENCY.get(country.strip())
        if currency:
            notes.append(f"Currency taken from Location_Country ({country.strip()}).")
    if currency is None:
        notes.append("Currency not stated.")

    if _HOUR.search(band):
        period = "Hour"
    elif _YEAR.search(band):
        period = "Year"
    elif hi < HOURLY_BELOW:
        period = "Hour"
    elif lo >= YEARLY_FROM:
        period = "Year"
    else:
        period = None
        notes.append("Pay period unclear (hour or year?).")
    return ParsedPay(min=_tidy(lo), max=_tidy(hi), currency=currency, period=period, notes=notes)


def compensation_values(text: Any, country: Any = None) -> dict[str, Any]:
    """{Comp_Min, Comp_Max, Comp_Currency, Comp_Period, Comp_Source} for an extracted
    Compensation text: all None when the text has no number, else Comp_Source = Posted."""
    parsed = parse_compensation(text, country)
    if parsed is None:
        return dict.fromkeys(COMP_COLUMNS)
    return {
        COMP_MIN: parsed.min,
        COMP_MAX: parsed.max,
        COMP_CURRENCY: parsed.currency,
        COMP_PERIOD: parsed.period,
        COMP_SOURCE: POSTED,
    }


# Extraction-schema field holding every band the posting lists (see ``checked_bands``).
BANDS_FIELD = "pay_bands"
# Extraction-schema fields for the model's chosen band -> the column each fills.
MODEL_FIELDS: dict[str, str] = {
    "comp_min": COMP_MIN, "comp_max": COMP_MAX, "comp_currency": COMP_CURRENCY, "comp_period": COMP_PERIOD,
}
_SPACED_THOUSANDS = re.compile(r"(?<![\w.])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+)(?![\w])")


def posted_amounts(text: str) -> set[float]:
    """Every figure written in ``text`` ("85,000", "85k", "21.50", French "85 000")."""
    found = {round(_number(m.group(1), m.group(2), m.group(3)), 2) for m in _AMOUNT.finditer(text)}
    found |= {float(re.sub(r"\D", "", m.group(1))) for m in _SPACED_THOUSANDS.finditer(text)}
    return found


def model_band(output: dict[str, Any], posting_text: str | None) -> tuple[dict[str, Any] | None, str | None]:
    """The model's band as column values, or (None, why it was not used).

    Accepted only when both figures are written in the posting (no arithmetic, no
    invented numbers), min <= max, and currency / period are allowed values.
    """
    raw = {field: output.get(field) for field in MODEL_FIELDS}
    if raw["comp_min"] is None and raw["comp_max"] is None:
        return None, "the model gave no band"
    try:
        lo, hi = parse_amount(raw["comp_min"]), parse_amount(raw["comp_max"])
    except ValueError:
        return None, f"not numbers: {raw['comp_min']!r} - {raw['comp_max']!r}"
    lo, hi = (lo if lo is not None else hi), (hi if hi is not None else lo)
    if lo > hi:
        return None, f"min {lo} is above max {hi}"
    posted = posted_amounts(posting_text or "")
    missing = [n for n in (lo, hi) if round(float(n), 2) not in posted]
    if missing:
        return None, f"{', '.join(str(n) for n in missing)} not written in the posting"
    if raw["comp_currency"] not in (None, *CURRENCIES) or raw["comp_period"] not in (None, *PERIODS):
        return None, f"unknown currency/period {raw['comp_currency']!r} / {raw['comp_period']!r}"
    return {COMP_MIN: lo, COMP_MAX: hi, COMP_CURRENCY: raw["comp_currency"], COMP_PERIOD: raw["comp_period"]}, None


# -- pay bands ------------------------------------------------------------------------------
# Every band a posting lists, saved per application in session.json (``Session.pay_bands``):
# {"label", "min", "max", "currency", "period"}. The Comp_ columns hold the one that applies.
BAND_KEYS: tuple[str, ...] = ("label", "min", "max", "currency", "period")
_LABEL_PARENS = re.compile(r"\(([^)]*[A-Za-z][^)]*)\)")
_LABEL_PREFIX = re.compile(r"^\s*([A-Za-z][^:$\d]{0,160}?)\s*:")
# A prefix such as "Salary range:" names the field, not a band.
_GENERIC_LABEL = {"salary", "pay", "compensation", "rate", "range", "base", "hourly", "wage", "wages", "annual",
                  "expected", "target", "the", "for", "this", "role", "position", "is", "of", "starting", "band"}


def infer_period(lo: float, hi: float) -> str | None:
    """Hour below 500, Year from 10,000, else unknown."""
    if hi < HOURLY_BELOW:
        return "Hour"
    if lo >= YEARLY_FROM:
        return "Year"
    return None


def band_label(segment: str) -> str | None:
    """"$1 - $2 CAD (Toronto)" -> "Toronto"; "Canada: $1 - $2" -> "Canada"."""
    for m in (_LABEL_PARENS.search(segment), _LABEL_PREFIX.match(segment)):
        if m and set(re.findall(r"[a-z]+", m.group(1).lower())) - _GENERIC_LABEL:
            return " ".join(m.group(1).split())
    return None


def parse_bands(text: Any, country: Any = None) -> list[dict[str, Any]]:
    """One band per ``;``-separated part of a Compensation text that holds a number."""
    if not isinstance(text, str) or not text.strip():
        return []
    bands = []
    for segment in (s.strip() for s in text.split(";")):
        parsed = parse_compensation(segment, country)
        if parsed is not None:
            bands.append({"label": band_label(segment), "min": parsed.min, "max": parsed.max,
                          "currency": parsed.currency, "period": parsed.period})
    return bands


def checked_bands(raw: Any, posting_text: str | None) -> tuple[list[dict[str, Any]], list[str]]:
    """The model's bands that pass the same check as its chosen band (figures written in the
    posting, min <= max, known currency / period), and why each other one was dropped."""
    posted = posting_text and posted_amounts(posting_text)
    kept: list[dict[str, Any]] = []
    problems: list[str] = []
    for i, band in enumerate(raw if isinstance(raw, list) else [], 1):
        if not isinstance(band, dict):
            problems.append(f"band {i} is not an object")
            continue
        try:
            lo, hi = parse_amount(band.get("min")), parse_amount(band.get("max"))
        except ValueError:
            problems.append(f"band {i}: not numbers")
            continue
        lo, hi = (lo if lo is not None else hi), (hi if hi is not None else lo)
        if lo is None:
            problems.append(f"band {i}: no figures")
        elif lo > hi:
            problems.append(f"band {i}: min {lo} is above max {hi}")
        elif not posted or any(round(float(n), 2) not in posted for n in (lo, hi)):
            problems.append(f"band {i}: {lo} - {hi} not written in the posting")
        else:
            label = band.get("label")
            currency, period = band.get("currency"), band.get("period")
            kept.append({
                "label": " ".join(label.split()) if isinstance(label, str) and label.strip() else None,
                "min": lo, "max": hi,
                "currency": currency if currency in CURRENCIES else None,
                "period": period if period in PERIODS else infer_period(lo, hi),
            })
    return kept, problems
