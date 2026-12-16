"""backend/locations.py: the location columns' vocabulary and canonical format."""
from __future__ import annotations

import pytest

from backend.locations import (
    CITY_COL,
    COUNTRY_COL,
    RAW_COL,
    REGION_COL,
    metros,
    normalize_cell,
    normalize_location,
    split_cell,
)


def loc(country=None, region=None, city=None) -> tuple:
    out = normalize_location(country, region, city)
    return out[COUNTRY_COL], out[REGION_COL], out[CITY_COL]


@pytest.mark.parametrize(("given", "expected"), [
    # Every multi-country spelling seen in the tracker becomes one format.
    (("United States/Canada",), ("United States; Canada", None, None)),
    (("United States and Canada",), ("United States; Canada", None, None)),
    (("USA / CA",), ("United States; Canada", None, None)),
    (("Remote (International)",), ("Worldwide", None, None)),  # "Remote" is a work mode, dropped
    (("global",), ("Worldwide", None, None)),
    # Cities: any separator, province suffixes become Location_Region, primary order kept.
    (("Canada", None, "Toronto, ON or Vancouver, BC"), ("Canada", "ON; BC", "Toronto; Vancouver")),
    (("Canada", None, "Mississauga, Stellarton, Dartmouth"), ("Canada", "ON; NS", "Mississauga; Stellarton; Dartmouth")),
    ((None, None, "Montreal (QC); Ottawa (ON); Toronto (ON)"), ("Canada", "QC; ON", "Montreal; Ottawa; Toronto")),
    (("Canada", None, "Toronto, Ontario; Waterloo, Ontario"), ("Canada", "ON", "Toronto; Waterloo")),
    # The country of a city in another country is added, never dropped.
    (("Canada", None, "Toronto GTA; New York"), ("Canada; United States", "ON; NY", "Toronto; New York City")),
    # Accents, misspellings, neighbourhoods and postal codes.
    ((None, None, "Montréal, Québec"), ("Canada", "QC", "Montreal")),
    ((None, None, "Woodbridge, ON, CA, L4L 8K9"), ("Canada", "ON", "Vaughan")),
    ((None, None, "Vaughn, Ontario"), ("Canada", "ON", "Vaughan")),
    # Remote rows: provinces only.
    ((None, "Alberta, British Columbia, Newfoundland and Labrador", None), ("Canada", "AB; BC; NL", None)),
    ((None, "Ontario, Canada", None), ("Canada", "ON", None)),
    (("United States", "il", None), ("United States", "IL", None)),
])
def test_normalize_location_canonical_form(given, expected):
    assert loc(*given) == expected


def test_namesakes_resolve_from_the_country_or_region():
    assert loc("Canada", None, "Kirkland") == ("Canada", "QC", "Kirkland")
    assert loc(None, None, "Kirkland, WA") == ("United States", "WA", "Kirkland")
    assert loc("United Kingdom", None, "London") == ("United Kingdom", None, "London")
    assert loc(None, "ON", "London") == ("Canada", "ON", "London")
    # No clue which London: nothing is guessed.
    assert loc(None, None, "London") == (None, None, "London")


def test_unknown_values_are_kept_as_written():
    assert loc("Atlantis", "Zone 5", "Springfield") == ("Atlantis", "Zone 5", "Springfield")
    assert loc(None, None, "Springfield, IL") == ("United States", "IL", "Springfield")


def test_normalization_is_idempotent():
    once = normalize_location("United States/Canada", "ny", "Toronto GTA; New York")
    assert normalize_location(once[COUNTRY_COL], once[REGION_COL], once[CITY_COL]) == once


def test_normalize_cell_handles_one_hand_edited_cell():
    assert normalize_cell(COUNTRY_COL, "USA / Canada") == "United States; Canada"
    assert normalize_cell(REGION_COL, "on; Québec") == "ON; QC"
    assert normalize_cell(CITY_COL, "Oakville, Toronto") == "Oakville; Toronto"
    assert normalize_cell(RAW_COL, "Toronto, ON / remote") == "Toronto, ON / remote"  # raw text is never touched
    assert normalize_cell("Organization", "a / b") == "a / b"
    assert normalize_cell(CITY_COL, None) is None


def test_split_cell_and_metros():
    assert split_cell("Toronto; Montreal") == ["Toronto", "Montreal"]
    assert split_cell(None) == [] and split_cell("  ") == []
    assert metros("Toronto; Mississauga; Kirkland", "ON; QC", "Canada") == ["Greater Toronto Area", "Greater Montreal"]
    assert metros("Kirkland", "WA", "United States") == ["Seattle area"]
    assert metros("Springfield") == ["Springfield"]  # outside the table: its own metro
    assert metros(None) == []
