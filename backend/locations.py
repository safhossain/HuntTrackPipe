"""Location columns: vocabulary, lenient parsing and the canonical cell format.

Four tracker columns describe where a role can be done from:

* ``Location_Country``: the countries you could work from (office countries, or for a
  remote role the countries it is open to). English names; ``Worldwide`` for
  "remote, anywhere".
* ``Location_Region``: the provinces / states you could work from, as two-letter
  codes (Canadian province and US state codes never collide). Blank means no
  restriction within the country. Exclusions ("anywhere in Canada except SK") stay
  in ``Location_Raw`` only.
* ``Location_City``: every city the posting lets you be based in, primary first.
  Blank for remote roles unless you must live near a city. Canonical names, no
  province suffix, no accents.
* ``Location_Raw``: the posting's location line(s), word for word. Never normalized.

Multi-value cells hold the values joined with ``"; "`` (primary first). Parsing is
lenient (any of ``; | / & and or`` and commas; aliases such as "USA", "Ontario",
"Montréal"), and a value it does not recognize is kept as written, never dropped,
so hand edits made in Excel survive the next normalization.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

COUNTRY_COL = "Location_Country"
REGION_COL = "Location_Region"
CITY_COL = "Location_City"
RAW_COL = "Location_Raw"
LOCATION_COLUMNS: tuple[str, ...] = (COUNTRY_COL, REGION_COL, CITY_COL, RAW_COL)
SEP = "; "
WORLDWIDE = "Worldwide"

CANADA = "Canada"
US = "United States"

COUNTRIES: tuple[str, ...] = (
    CANADA, US, "United Kingdom", "Ireland", "Brazil", "Germany", "Netherlands", "Italy", "France",
    "Spain", "Portugal", "Poland", "India", "Mexico", "Australia", WORLDWIDE,
)
COUNTRY_ALIASES: dict[str, str] = {
    "ca": CANADA, "can": CANADA, "canadian": CANADA,
    "us": US, "u.s": US, "u.s.": US, "usa": US, "u.s.a": US, "u.s.a.": US, "united states of america": US,
    "america": US, "the united states": US,
    "uk": "United Kingdom", "u.k.": "United Kingdom", "great britain": "United Kingdom", "britain": "United Kingdom",
    "england": "United Kingdom", "scotland": "United Kingdom", "wales": "United Kingdom",
    "northern ireland": "United Kingdom",
    "international": WORLDWIDE, "global": WORLDWIDE, "anywhere": WORLDWIDE, "worldwide": WORLDWIDE,
    "world": WORLDWIDE,
}

# code -> (name, country)
REGIONS: dict[str, tuple[str, str]] = {
    "AB": ("Alberta", CANADA), "BC": ("British Columbia", CANADA), "MB": ("Manitoba", CANADA),
    "NB": ("New Brunswick", CANADA), "NL": ("Newfoundland and Labrador", CANADA), "NS": ("Nova Scotia", CANADA),
    "NT": ("Northwest Territories", CANADA), "NU": ("Nunavut", CANADA), "ON": ("Ontario", CANADA),
    "PE": ("Prince Edward Island", CANADA), "QC": ("Quebec", CANADA), "SK": ("Saskatchewan", CANADA),
    "YT": ("Yukon", CANADA),
    "AL": ("Alabama", US), "AK": ("Alaska", US), "AZ": ("Arizona", US), "AR": ("Arkansas", US),
    "CA": ("California", US), "CO": ("Colorado", US), "CT": ("Connecticut", US), "DE": ("Delaware", US),
    "DC": ("District of Columbia", US), "FL": ("Florida", US), "GA": ("Georgia", US), "HI": ("Hawaii", US),
    "ID": ("Idaho", US), "IL": ("Illinois", US), "IN": ("Indiana", US), "IA": ("Iowa", US),
    "KS": ("Kansas", US), "KY": ("Kentucky", US), "LA": ("Louisiana", US), "ME": ("Maine", US),
    "MD": ("Maryland", US), "MA": ("Massachusetts", US), "MI": ("Michigan", US), "MN": ("Minnesota", US),
    "MS": ("Mississippi", US), "MO": ("Missouri", US), "MT": ("Montana", US), "NE": ("Nebraska", US),
    "NV": ("Nevada", US), "NH": ("New Hampshire", US), "NJ": ("New Jersey", US), "NM": ("New Mexico", US),
    "NY": ("New York", US), "NC": ("North Carolina", US), "ND": ("North Dakota", US), "OH": ("Ohio", US),
    "OK": ("Oklahoma", US), "OR": ("Oregon", US), "PA": ("Pennsylvania", US), "RI": ("Rhode Island", US),
    "SC": ("South Carolina", US), "SD": ("South Dakota", US), "TN": ("Tennessee", US), "TX": ("Texas", US),
    "UT": ("Utah", US), "VT": ("Vermont", US), "VA": ("Virginia", US), "WA": ("Washington", US),
    "WV": ("West Virginia", US), "WI": ("Wisconsin", US), "WY": ("Wyoming", US),
}
REGION_ALIASES: dict[str, str] = {
    "québec": "QC", "que": "QC", "ont": "ON", "newfoundland": "NL", "labrador": "NL", "pei": "PE",
    "p.e.i": "PE", "washington state": "WA", "d.c": "DC", "washington dc": "DC",
}


@dataclass(frozen=True)
class City:
    name: str
    region: str | None
    country: str
    metro: str | None = None  # None: the city is its own metro


GTA = "Greater Toronto Area"
MTL = "Greater Montreal"
VAN = "Metro Vancouver"
KW = "Waterloo Region"
OTT = "Ottawa-Gatineau"
HFX = "Halifax"
NYC = "New York metro"
SFB = "San Francisco Bay Area"
SEA = "Seattle area"

CITIES: tuple[City, ...] = (
    # Ontario
    City("Toronto", "ON", CANADA, GTA), City("Mississauga", "ON", CANADA, GTA), City("Vaughan", "ON", CANADA, GTA),
    City("Brampton", "ON", CANADA, GTA), City("Markham", "ON", CANADA, GTA), City("Richmond Hill", "ON", CANADA, GTA),
    City("Oakville", "ON", CANADA, GTA), City("Thornhill", "ON", CANADA, GTA), City("Burlington", "ON", CANADA, GTA),
    City("Milton", "ON", CANADA, GTA), City("Pickering", "ON", CANADA, GTA), City("Ajax", "ON", CANADA, GTA),
    City("Oshawa", "ON", CANADA, GTA), City("Whitby", "ON", CANADA, GTA), City("Aurora", "ON", CANADA, GTA),
    City("Newmarket", "ON", CANADA, GTA),
    City("Waterloo", "ON", CANADA, KW), City("Kitchener", "ON", CANADA, KW), City("Cambridge", "ON", CANADA, KW),
    City("Ottawa", "ON", CANADA, OTT), City("Hamilton", "ON", CANADA), City("London", "ON", CANADA),
    City("Guelph", "ON", CANADA), City("Kingston", "ON", CANADA), City("Windsor", "ON", CANADA),
    # Quebec
    City("Montreal", "QC", CANADA, MTL), City("Kirkland", "QC", CANADA, MTL), City("Laval", "QC", CANADA, MTL),
    City("Longueuil", "QC", CANADA, MTL), City("Brossard", "QC", CANADA, MTL), City("Quebec City", "QC", CANADA), City("Gatineau", "QC", CANADA, OTT),
    # West
    City("Vancouver", "BC", CANADA, VAN), City("Burnaby", "BC", CANADA, VAN), City("Surrey", "BC", CANADA, VAN),
    City("Richmond", "BC", CANADA, VAN), City("Victoria", "BC", CANADA),
    City("Calgary", "AB", CANADA), City("Edmonton", "AB", CANADA), City("Winnipeg", "MB", CANADA),
    City("Regina", "SK", CANADA), City("Saskatoon", "SK", CANADA),
    # Atlantic
    City("Halifax", "NS", CANADA, HFX), City("Dartmouth", "NS", CANADA, HFX), City("Stellarton", "NS", CANADA),
    City("Fredericton", "NB", CANADA), City("Moncton", "NB", CANADA), City("St. John's", "NL", CANADA),
    # United States
    City("New York City", "NY", US, NYC), City("Jersey City", "NJ", US, NYC),
    City("San Francisco", "CA", US, SFB), City("San Jose", "CA", US, SFB), City("Los Angeles", "CA", US),
    City("Chicago", "IL", US), City("Seattle", "WA", US, SEA), City("Kirkland", "WA", US, SEA),
    City("Boston", "MA", US), City("Austin", "TX", US), City("Dallas", "TX", US), City("Houston", "TX", US),
    City("Tampa", "FL", US), City("Hartford", "CT", US), City("Eden Prairie", "MN", US), City("McLean", "VA", US),
    City("Nashville", "TN", US), City("Salt Lake City", "UT", US), City("Raleigh", "NC", US),
    City("Atlanta", "GA", US), City("Denver", "CO", US), City("Washington", "DC", US),
    # Elsewhere
    City("London", None, "United Kingdom"), City("Dublin", None, "Ireland"),
)
CITY_ALIASES: dict[str, str] = {
    "montréal": "Montreal", "québec city": "Quebec City",
    "vaughn": "Vaughan", "woodbridge": "Vaughan", "concord": "Vaughan", "maple": "Vaughan",
    "north york": "Toronto", "scarborough": "Toronto", "etobicoke": "Toronto", "toronto gta": "Toronto",
    "gta": "Toronto", "greater toronto area": "Toronto", "downtown toronto": "Toronto",
    "new york": "New York City", "nyc": "New York City", "manhattan": "New York City", "brooklyn": "New York City",
    "sf": "San Francisco", "bay area": "San Francisco", "san francisco bay area": "San Francisco",
    "kitchener-waterloo": "Waterloo", "washington, d.c.": "Washington",
}

_CITY_BY_KEY: dict[str, list[City]] = {}
for _c in CITIES:
    _CITY_BY_KEY.setdefault(_c.name.casefold(), []).append(_c)
_COUNTRY_KEY = {c.casefold(): c for c in COUNTRIES}
_REGION_BY_NAME = {name.casefold(): code for code, (name, _) in REGIONS.items()}

# Phrases with a separator word inside them, protected before splitting.
_PROTECTED = {"newfoundland and labrador": "NL", "trinidad and tobago": "Trinidad and Tobago"}
_NOT_PLACES = {"remote", "hybrid", "on-site", "onsite", "in office", "in-office", "in person", "in-person", "hq"}
_SPLIT = re.compile(r"\s*(?:;|\||/|&|\+|\band\b|\bor\b)\s*", re.I)


def _clean(text: Any) -> str:
    s = unicodedata.normalize("NFKC", str(text))
    return " ".join(s.split()).strip(" ,.-–—()")


def _ascii(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def _key(text: str) -> str:
    return _clean(text).casefold()


def _parts(value: Any) -> list[str]:
    """Split a cell (or an iterable of strings) on the multi-value separators."""
    if value is None:
        return []
    items = [value] if isinstance(value, str) else [str(v) for v in value if v is not None]
    out: list[str] = []
    for item in items:
        text = _clean(str(item).replace("(", ",").replace(")", ","))
        for phrase, repl in _PROTECTED.items():
            text = re.sub(re.escape(phrase), repl, text, flags=re.I)
        out += [p for p in (_clean(x) for x in _SPLIT.split(text)) if p]
    return out


def country_of(token: str) -> str | None:
    key = _key(token)
    return _COUNTRY_KEY.get(key) or COUNTRY_ALIASES.get(key)


def region_of(token: str) -> str | None:
    """Two-letter code for a province / state name or code; None if unknown."""
    cleaned = _clean(token)
    if len(cleaned) == 2 and cleaned.upper() in REGIONS:
        return cleaned.upper()
    key = cleaned.casefold()
    return _REGION_BY_NAME.get(key) or _REGION_BY_NAME.get(_ascii(key)) or REGION_ALIASES.get(key)


def _dedupe(values: Iterable[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        if v and v.casefold() not in {o.casefold() for o in out}:
            out.append(v)
    return out


def normalize_countries(value: Any) -> list[str]:
    out = []
    for part in _parts(value):
        for piece in (p for p in (_clean(x) for x in part.split(",")) if p):
            if piece.casefold() not in _NOT_PLACES:
                out.append(country_of(piece) or piece)
    return _dedupe(out)


def normalize_regions(value: Any) -> list[str]:
    out = []
    for part in _parts(value):
        for piece in (p for p in (_clean(x) for x in part.split(",")) if p):
            if (country_of(piece) and not region_of(piece)) or piece.casefold() in _NOT_PLACES:
                continue  # "Ontario, Canada": the country belongs in Location_Country
            out.append(region_of(piece) or piece)
    return _dedupe(out)


@dataclass
class _CityToken:
    name: str
    region: str | None = None  # qualifier written next to it ("Toronto, ON")
    country: str | None = None


def _city_tokens(value: Any) -> list[_CityToken]:
    """Cities in a cell; a province/state or country after a comma qualifies the city before it."""
    out: list[_CityToken] = []
    for part in _parts(value):
        current: _CityToken | None = None
        for piece in (p for p in (_clean(x) for x in part.split(",")) if p):
            region = region_of(piece) if (piece.isupper() or len(piece) > 2) else None
            country = country_of(piece)
            if current is not None and (region or country):
                current.region = current.region or region
                current.country = current.country or country or (REGIONS[region][1] if region else None)
                continue
            if re.fullmatch(r"[A-Z]\d[A-Z]\s?\d[A-Z]\d|\d{5}", piece) or piece.casefold() in _NOT_PLACES:
                continue  # postal / ZIP code, or a work-mode word
            current = _CityToken(piece)
            out.append(current)
    return out


def lookup_city(name: str, regions: Iterable[str] = (), countries: Iterable[str] = ()) -> City | None:
    """The gazetteer entry for ``name``, using regions / countries to pick between namesakes."""
    key = _key(name)
    key = _key(CITY_ALIASES.get(key) or CITY_ALIASES.get(_ascii(key)) or name)
    candidates = _CITY_BY_KEY.get(key) or _CITY_BY_KEY.get(_ascii(key)) or []
    if len(candidates) <= 1:
        return candidates[0] if candidates else None
    regions, countries = set(regions), set(countries)
    for pick in (
        [c for c in candidates if c.region and c.region in regions],
        [c for c in candidates if c.country in countries],
    ):
        if len(pick) == 1:
            return pick[0]
    return None


def canonical_city(name: str) -> str:
    """Canonical spelling of a city name, namesakes included; unknown names as written."""
    key = _key(name)
    alias = CITY_ALIASES.get(key) or CITY_ALIASES.get(_ascii(key))
    if alias:
        return alias
    hits = _CITY_BY_KEY.get(key) or _CITY_BY_KEY.get(_ascii(key))
    return hits[0].name if hits else _clean(name)


def normalize_cities(value: Any) -> list[str]:
    return _dedupe(canonical_city(t.name) for t in _city_tokens(value))


def join(values: Iterable[str]) -> str | None:
    values = [v for v in values if v]
    return SEP.join(values) if values else None


def split_cell(cell: Any) -> list[str]:
    """Values of a stored location cell (lenient about separators)."""
    return _parts(cell) if cell is not None and str(cell).strip() else []


def normalize_cell(column: str, value: Any) -> Any:
    """One location cell on its own (used for hand edits): separators and aliases only."""
    if value is None or column not in (COUNTRY_COL, REGION_COL, CITY_COL):
        return value
    fn = {COUNTRY_COL: normalize_countries, REGION_COL: normalize_regions, CITY_COL: normalize_cities}[column]
    return join(fn(value))


def normalize_location(country: Any = None, region: Any = None, city: Any = None) -> dict[str, str | None]:
    """The three structured columns in canonical form, filled in from each other.

    Regions implied by the cities, and countries implied by the regions and cities,
    are appended (never removed), so an in-office row always names its province.
    """
    countries = normalize_countries(country)
    regions = normalize_regions(region)
    tokens = _city_tokens(city)
    cities: list[str] = []
    for t in tokens:
        hit = lookup_city(t.name, [t.region, *regions] if t.region else regions,
                          [t.country] if t.country else countries)
        if hit is None and t.region is None and t.country is None:
            cities.append(canonical_city(t.name))
            continue
        cities.append(hit.name if hit else canonical_city(t.name))
        r = hit.region if hit else t.region
        c = hit.country if hit else t.country
        if r and r not in regions:
            regions.append(r)
        if c and c not in countries and WORLDWIDE not in countries:
            countries.append(c)
    for r in regions:
        if r in REGIONS and REGIONS[r][1] not in countries and WORLDWIDE not in countries:
            countries.append(REGIONS[r][1])
    return {COUNTRY_COL: join(_dedupe(countries)), REGION_COL: join(_dedupe(regions)), CITY_COL: join(_dedupe(cities))}


def metros(city: Any, region: Any = None, country: Any = None) -> list[str]:
    """Metro areas of a row's cities (a city outside the table is its own metro)."""
    regions, countries = normalize_regions(region), normalize_countries(country)
    out = []
    for name in normalize_cities(city):
        hit = lookup_city(name, regions, countries)
        out.append((hit.metro or hit.name) if hit else name)
    return _dedupe(out)


def prompt_vocabulary() -> str:
    """Short rules for the extraction LLM."""
    return (
        "Country names in English (e.g. 'Canada', 'United States', 'United Kingdom'); 'Worldwide' when the role "
        "can be done remotely from anywhere. Provinces/states as two-letter codes (ON, QC, BC, NY, CA...)."
    )
