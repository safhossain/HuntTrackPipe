"""Compensation text -> Comp_Min / Comp_Max / Comp_Currency / Comp_Period.

The cases are the formats found across the real tracker (Dec 2026), so a change
that breaks one of them shows up here.
"""
from __future__ import annotations

import pytest

from backend.compensation import COMP_COLUMNS, band_label, compensation_values, parse_amount, parse_bands, parse_compensation


@pytest.mark.parametrize("text, country, expected", [
    # (min, max, currency, period)
    ("$80,000.00 To $110,000.00 Annually", "Canada", (80000, 110000, "CAD", "Year")),
    ("CAD $88,000 - CAD $110,000", None, (88000, 110000, "CAD", "Year")),
    ("$53,081.00 - $73,146.00 CAD", None, (53081, 73146, "CAD", "Year")),
    ("$21.50 to $31.50", "Canada", (21.5, 31.5, "CAD", "Hour")),
    ("$30.77 - $42.31", "Canada", (30.77, 42.31, "CAD", "Hour")),
    ("USD 60k–107k", None, (60000, 107000, "USD", "Year")),
    ("$120k – $130k / year", "Canada", (120000, 130000, "CAD", "Year")),
    ("CA$70K – CA$80K", None, (70000, 80000, "CAD", "Year")),
    ("56,000 CAD - 83,000 CAD", None, (56000, 83000, "CAD", "Year")),
    ("$80,000-90,000", "Canada", (80000, 90000, "CAD", "Year")),
    ("$65,000 - 75,000 annually", "Canada", (65000, 75000, "CAD", "Year")),
    ("$75,500.00 - 99,100.00", "Canada", (75500, 99100, "CAD", "Year")),
    ("$60000-$100000 / year", "Canada", (60000, 100000, "CAD", "Year")),
    ("$81,924.00 - $95,838.00/Year", "Canada", (81924, 95838, "CAD", "Year")),
    ("Montreal: $34.00 CAD/hour", "Canada", (34, 34, "CAD", "Hour")),
    ("70,000/70 000 - 105,000/105 000", "Canada", (70000, 105000, "CAD", "Year")),
    ("$70,000 USD to $82,000 USD", "United States", (70000, 82000, "USD", "Year")),
    ("CAD 60,000 - CAD 65,000 - yearly", None, (60000, 65000, "CAD", "Year")),
    ("20-25 CAD per hour", None, (20, 25, "CAD", "Hour")),
    ("$20/hour - $25/hour CAD", None, (20, 25, "CAD", "Hour")),
    ("$20–$23 CAD /hr", None, (20, 23, "CAD", "Hour")),
    ("$32.00/hr", "United States", (32, 32, "USD", "Hour")),
    ("$200 - $300 hourly", "United States", (200, 300, "USD", "Hour")),
    ("$70,000 to $100,000 CAD base salary", None, (70000, 100000, "CAD", "Year")),
    ("$125,000 CAD", None, (125000, 125000, "CAD", "Year")),
    ("75000", "Canada", (75000, 75000, "CAD", "Year")),
    ("$60 - $120 / hr", None, (60, 120, None, "Hour")),
    ("£40,000 - £45,000", None, (40000, 45000, "GBP", "Year")),
])
def test_parses_every_format_seen_in_the_tracker(text, country, expected):
    p = parse_compensation(text, country)
    assert p is not None
    assert (p.min, p.max, p.currency, p.period) == expected


def test_several_bands_use_the_first_and_say_so():
    p = parse_compensation(
        "$82,586 to $97,160 (job grade 15); 94,193 to 110,816 (job grade 16)", "Canada")
    assert (p.min, p.max) == (82586, 97160)  # "15" inside the label is not an amount
    assert any("Several pay bands" in n for n in p.notes)
    p = parse_compensation("$97,600 - $139,000 USD (US); $125,320 - $142,783 CAD (Toronto)")
    assert (p.min, p.max, p.currency) == (97600, 139000, "USD")


def test_currency_needs_the_text_or_a_known_country():
    assert parse_compensation("$90,000", "Canada").notes == ["Currency taken from Location_Country (Canada)."]
    assert parse_compensation("$90,000", "United States/Canada").currency is None
    assert parse_compensation("$90,000", None).notes == ["Currency not stated."]


def test_unclear_period_is_left_blank():
    p = parse_compensation("CAD 4,000 - 5,000")
    assert p.period is None and any("period unclear" in n for n in p.notes)


@pytest.mark.parametrize("text", [None, "", "  ", "Competitive salary", "Interns will receive a stipend."])
def test_no_number_means_no_band(text):
    assert parse_compensation(text) is None
    assert compensation_values(text) == dict.fromkeys(COMP_COLUMNS)


def test_compensation_values_marks_the_source_posted():
    assert compensation_values("$59,500 - $84,000 CAD") == {
        "Comp_Min": 59500, "Comp_Max": 84000, "Comp_Currency": "CAD", "Comp_Period": "Year", "Comp_Source": "Posted",
    }


@pytest.mark.parametrize("value, expected", [
    (None, None), ("", None), (85000, 85000), (21.5, 21.5), (85000.0, 85000), ("85,000", 85000),
    ("$85k", 85000), ("CA$85K", 85000), ("21.50", 21.5), (" 1,234.56 ", 1234.56),
])
def test_parse_amount(value, expected):
    assert parse_amount(value) == expected


@pytest.mark.parametrize("value", ["about 90k", "80-90k", "-5", "n/a", True])
def test_parse_amount_refuses_anything_but_one_number(value):
    if value is True:
        assert parse_amount(value) is None  # bools are not amounts
        return
    with pytest.raises(ValueError):
        parse_amount(value)


@pytest.mark.parametrize("segment, label", [
    ("$125,320 - $142,783 CAD (Toronto and Vancouver)", "Toronto and Vancouver"),
    ("94,193 to 110,816 (job grade 16)", "job grade 16"),
    ("Montreal: $34.00 CAD/hour", "Montreal"),
    ("Salary range: $60,000 - $70,000", None),  # names the field, not a band
    ("$60,000 - $70,000 (CAD)", "CAD"),
    ("$59,500 - $84,000 CAD", None),
])
def test_band_label(segment, label):
    assert band_label(segment) == label


def test_parse_bands_reads_every_band_of_a_text():
    text = "$82,586 to $97,160 (job grade 15); 94,193 to 110,816 (job grade 16)"
    assert parse_bands(text, "Canada") == [
        {"label": "job grade 15", "min": 82586, "max": 97160, "currency": "CAD", "period": "Year"},
        {"label": "job grade 16", "min": 94193, "max": 110816, "currency": "CAD", "period": "Year"},
    ]
    assert parse_bands("$20/hour") == [{"label": None, "min": 20, "max": 20, "currency": None, "period": "Hour"}]
    assert parse_bands("Competitive") == [] and parse_bands(None) == []
