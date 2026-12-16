"""Build the strict JSON schema for the extraction call from Jev's decisions.

Rules: only gated fields are present, every property is
required and nullable, ``additionalProperties: false``. Claude's structured
outputs do not accept ``maxItems``; the 3-category cap lives in the description
and is enforced in ``postprocess``.
"""
from __future__ import annotations

from typing import Any

from ..compensation import CURRENCIES, PERIODS
from ..jev.questions import EMPLOYMENT_TYPE_VALUES, WORK_MODE_VALUES
from ..sessions.models import JevDerived
from ..subroles import SUBROLE_CATEGORIES

MAX_ROLE_CATEGORIES = 3

# field -> Excel column
FIELD_TO_COLUMN: dict[str, str] = {
    "requisition_id": "Requisition_ID",
    "organization": "Organization",
    "position_title": "Position_Title",
    "location_country": "Location_Country",
    "location_region": "Location_Region",
    "location_city": "Location_City",
    "location_raw": "Location_Raw",
    "compensation": "Compensation",
    "work_mode": "Work_Mode",
    "employment_type": "Employment_Type",
    "deadline": "Deadline",
    "recruiter_name": "Recruiter_Name",
    "recruiter_contact": "Recruiter_Contact",
    "subrole_categories": "Subrole_Categories",
    "position_level": "Position_Level",
}


def _nullable_string(description: str) -> dict[str, Any]:
    return {"type": ["string", "null"], "description": description}


def _string_list(description: str) -> dict[str, Any]:
    return {"type": "array", "items": {"type": "string"}, "description": description}


def _nullable_enum(values: list[str], description: str) -> dict[str, Any]:
    return {
        "anyOf": [{"type": "string", "enum": values}, {"type": "null"}],
        "description": description,
    }


FIELD_SPECS: dict[str, dict[str, Any]] = {
    "requisition_id": _nullable_string(
        "The requisition / job / reference ID exactly as written (e.g. 'R-98765', 'JR0012'). null if none."
    ),
    "organization": _nullable_string(
        "Name of the hiring organization (not the job board or staffing agency, unless it is hiring for itself). null if unknown."
    ),
    "position_title": _nullable_string("The job title exactly as written. null if none."),
    "location_country": _string_list(
        "Every country the candidate could work from, primary first: the office countries, or for a remote role the "
        "countries it is open to (e.g. ['United States', 'Canada']). Common English names ('Canada', 'United States', "
        "'United Kingdom'). ['Worldwide'] when it can be done remotely from anywhere. Infer from a city or province "
        "only when unambiguous (Toronto/Ontario -> Canada). Empty if the posting gives no usable country."
    ),
    "location_region": _string_list(
        "Provinces / states the candidate could work from, as two-letter codes, primary first (e.g. ['ON', 'QC'], "
        "['NY']): the provinces of the listed offices, or the provinces a remote role is restricted to. Empty when "
        "a remote role is open to the whole country, when it is restricted by exclusion ('anywhere except SK'), "
        "or outside Canada and the United States."
    ),
    "location_city": _string_list(
        "Every city the candidate could be based in, primary first (e.g. ['Toronto', 'Montreal', 'Ottawa'] when the "
        "posting lists several offices). City names only, no province. Empty for a remote role unless the candidate "
        "must live near a named city; never list a remote employer's headquarters."
    ),
    "location_raw": _nullable_string(
        "The posting's location line(s) copied verbatim, joined with ' | ' when there are several (e.g. "
        "'Primary Location: Toronto, ON | All Available Locations: Toronto, ON; Montreal, QC'). Include remote "
        "restrictions or exclusions as written. null if the posting states no location."
    ),
    "compensation": _nullable_string(
        "Pay as written, including currency and period, e.g. 'CAD 80,000-95,000 / year' or '$35/hour'. "
        "When several bands are given (by location, grade or level), list each with its label, separated by '; ', "
        "e.g. '$97,600 - $139,000 USD (US); $125,320 - $142,783 CAD (Toronto)'. null if no numeric pay is stated."
    ),
    "work_mode": _nullable_enum(
        list(WORK_MODE_VALUES.values()),
        "Where the work happens. 'TBD' only if the posting says it is to be determined; 'Unknown' if not mentioned.",
    ),
    "employment_type": _nullable_enum(
        list(EMPLOYMENT_TYPE_VALUES.values()),
        "Employment type. 'Unknown' if not mentioned.",
    ),
    "deadline": _nullable_string(
        "Application closing date as YYYY-MM-DD if a date is given. If only a phrase is given (e.g. 'Open until filled') return that phrase. null if nothing is stated."
    ),
    "recruiter_name": _nullable_string("Full name of the named contact person (recruiter / hiring manager). null if none."),
    "recruiter_contact": _nullable_string("Email, phone or profile URL of the named contact person. null if none."),
    "subrole_categories": {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            f"Between 1 and {MAX_ROLE_CATEGORIES} short labels for the role's main sub-areas, most specific first. "
            f"Preferred labels (use the exact spelling when one fits): {'; '.join(SUBROLE_CATEGORIES)}. "
            "This list is a guide, not a limit: you are allowed to use a label that is not in it. "
            "When none of the preferred labels describes a sub-area well, write your own short label (no commas). "
            f"Never more than {MAX_ROLE_CATEGORIES}. Empty array if it cannot be inferred."
        ),
    },
    "position_level": _nullable_string(
        "A single seniority label for the role, e.g. 'Intern', 'Co-op', 'Junior', 'Intermediate', 'Senior', 'Staff', 'Lead', 'Manager'. "
        "Infer from stated level or years of experience. null if nothing indicates the level."
    ),
}


def _nullable_number(description: str) -> dict[str, Any]:
    return {"type": ["number", "null"], "description": description}


def pay_band_specs(candidate_location: str | None) -> dict[str, dict[str, Any]]:
    """comp_min / comp_max / comp_currency / comp_period: the one band that applies to the
    candidate. Asked together with ``compensation``; checked in ``compensation.model_band``."""
    where = (candidate_location or "").strip()
    location_rule = (
        f"The candidate is based in {where}. Bands by location: use the band for where the candidate would "
        "work: their own location if the role can be done from there, else the role's own location; when no "
        "band names that place, the band for its country."
        if where else
        "The candidate's location is unknown: when bands differ by location, use the first band listed."
    )
    rules = (
        "Pick the ONE pay band that applies to this candidate. " + location_rule + " Bands by grade, level, "
        "experience or year of study: span from the lowest minimum to the highest maximum. A single figure: "
        "comp_min and comp_max are both that figure. Copy figures from the posting as plain numbers "
        "('85k' -> 85000, '$21.50' -> 21.5); never compute, convert or round. null when no numeric pay is stated."
    )
    band = {
        "type": "object",
        "properties": {
            "label": _nullable_string(
                "Who or where this band is for, as the posting says (e.g. 'Toronto and Vancouver', 'US', "
                "'job grade 16', 'Research Analyst 2'). null when the posting gives a single band."
            ),
            "min": _nullable_number("Lower figure, a plain number copied from the posting ('85k' -> 85000)."),
            "max": _nullable_number("Upper figure (equal to min for a single figure)."),
            "currency": _nullable_enum(list(CURRENCIES), "Stated or clear from the band's location; else null."),
            "period": _nullable_enum(list(PERIODS), "'Year' or 'Hour'; null if unclear."),
        },
        "required": ["label", "min", "max", "currency", "period"],
        "additionalProperties": False,
    }
    return {
        "pay_bands": {
            "type": "array",
            "items": band,
            "description": (
                "Every pay band the posting lists, in posting order, one entry per location / grade / level / "
                "year of study band (one entry when there is a single range or figure). Base pay only: not "
                "bonuses, sign-on amounts, stipends or benefits. Copy figures, never compute. Empty when no "
                "numeric pay is stated."
            ),
        },
        "comp_min": _nullable_number("Lower end of the applicable pay band. " + rules),
        "comp_max": _nullable_number("Upper end of the applicable pay band (same rules as comp_min)."),
        "comp_currency": _nullable_enum(
            list(CURRENCIES),
            "Currency of that band. Only when the posting states it or it is clear from the band's location "
            "(a Canada band in dollars is CAD); a bare '$' with no location stays null.",
        ),
        "comp_period": _nullable_enum(list(PERIODS), "'Year' for salaries, 'Hour' for hourly rates. null if unclear."),
    }


def ordered_fields(derived: JevDerived) -> list[str]:
    wanted = set(derived.schema_fields) | set(derived.low_confidence_choices)
    return [f for f in FIELD_SPECS if f in wanted]


def build_schema(derived: JevDerived, candidate_location: str | None = None) -> dict[str, Any]:
    fields = ordered_fields(derived)
    if not fields:
        raise ValueError("No fields selected for extraction; nothing to ask the LLM.")
    properties: dict[str, Any] = {}
    for f in fields:
        properties[f] = FIELD_SPECS[f]
        if f == "compensation":
            properties.update(pay_band_specs(candidate_location))
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
