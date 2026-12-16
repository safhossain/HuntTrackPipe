"""Jev answers -> derive -> schema -> row values (no network)."""
from datetime import date

import pytest

from backend.compensation import COMP_COLUMNS

from backend.columns import meta_payload
from backend.config import JevSettings
from backend.jev.derive import derive
from backend.jev.questions import EXISTENCE, QUESTIONS, ROLE_CATEGORY_VALUES
from backend.llm.postprocess import row_values
from backend.llm.schema_builder import FIELD_TO_COLUMN, build_schema
from backend.pipeline import derived_without_jev


def noul(p: float) -> dict:
    return {"type": "noul", "noul": p}


def choice(c: str, conf: float) -> dict:
    return {"type": "choice", "choice": c, "confidence": conf}


def answers(**over) -> dict:
    base = {k: noul(0.9) for k in EXISTENCE}
    base.update(
        is_job_posting=noul(0.97),
        work_mode=choice("remote", 0.95),
        employment_type=choice("full_time", 0.4),
        upload_mode=choice("separate_uploads", 0.8),
        requires_cover_letter=noul(0.9),
        requires_transcript=noul(0.1),
        requires_portfolio=noul(0.2),
        requires_references=noul(0.05),
    )
    base.update(over)
    return base


def test_question_set_shape():
    assert set(QUESTIONS) >= set(EXISTENCE) | {"work_mode", "employment_type", "upload_mode", "is_job_posting"}
    for q in QUESTIONS.values():
        assert q["type"] in ("noul", "choice") and q["instructions"] and q["criteria"]
    assert QUESTIONS["role_category"]["criteria"].keys() == ROLE_CATEGORY_VALUES.keys()
    assert ROLE_CATEGORY_VALUES["game_engines"] == "Game Engines"
    assert "Game Engines" in meta_payload()["options"]["Role_Category"]


def test_role_categories_include_pool_solutions_and_platforms():
    assert len(ROLE_CATEGORY_VALUES) == 21
    new = {"talent_pool": "Talent Pool", "solutions_engineering": "Solutions / Customer Engineering",
           "enterprise_platforms": "Enterprise Platforms / Low-code"}
    assert new.items() <= ROLE_CATEGORY_VALUES.items()
    assert set(new.values()) <= set(meta_payload()["options"]["Role_Category"])
    assert not any("," in v for v in ROLE_CATEGORY_VALUES.values())  # Excel list delimiter
    assert "talent_pool" in QUESTIONS["role_category"]["instructions"]


def test_derive_gates_fields_and_choices():
    cfg = JevSettings()
    d = derive(answers(has_compensation=noul(0.2), has_deadline=noul(0.35)), cfg)
    assert "compensation" not in d.schema_fields  # below 0.35
    assert "deadline" in d.schema_fields  # boundary is inclusive
    assert d.direct_values == {"Work_Mode": "Remote"}  # conf 0.95 >= 0.7
    assert d.low_confidence_choices == ["employment_type"]  # conf 0.4 -> LLM enum
    assert d.upload_mode == "separate_uploads" and d.upload_mode_confidence == 0.8
    assert d.required_docs == ["CoverLetter"]
    assert not d.warnings


def test_derive_warns_on_missing_answers_and_non_posting():
    d = derive(answers(is_job_posting=noul(0.1), has_recruiter_name=None), JevSettings())
    assert any("may not be a job posting" in w for w in d.warnings)
    assert "recruiter_name" in d.schema_fields  # missing answer -> include
    assert any("no answer for has_recruiter_name" in w for w in d.warnings)


def test_schema_is_strict_and_ordered():
    d = derive(answers(has_requisition_id=noul(0.1)), JevSettings())
    schema = build_schema(d)
    fields = list(schema["properties"])
    assert fields == schema["required"]
    assert schema["additionalProperties"] is False
    assert "requisition_id" not in fields and "work_mode" not in fields
    assert fields.index("organization") < fields.index("employment_type") < fields.index("position_level")
    assert schema["properties"]["employment_type"]["anyOf"][0]["enum"][0] == "Permanent Full-time"
    for spec in schema["properties"].values():
        assert "maxItems" not in spec


def test_schema_without_jev_asks_everything():
    d = derived_without_jev()
    assert list(build_schema(d)["properties"]) == list(FIELD_TO_COLUMN)
    assert d.upload_mode == "separate_uploads"


def test_unstated_upload_mode_defaults_to_separate_uploads():
    assert derive(answers(upload_mode=choice("not_stated", 0.95)), JevSettings()).upload_mode == "separate_uploads"
    missing = answers()
    del missing["upload_mode"]
    assert derive(missing, JevSettings()).upload_mode == "separate_uploads"
    assert derive(answers(upload_mode=choice("single_document", 0.9)), JevSettings()).upload_mode == "single_document"


def test_schema_with_nothing_selected_raises():
    d = derive({k: noul(0.0) for k in EXISTENCE} | {"work_mode": choice("remote", 0.9), "employment_type": choice("full_time", 0.9)}, JevSettings())
    with pytest.raises(ValueError):
        build_schema(d)


def test_row_values_merge_direct_and_llm():
    d = derive(answers(), JevSettings())
    out = row_values(d, {
        "requisition_id": " R-1 ",
        "organization": "Acme",
        "position_title": "Dev",
        "location_country": [" Canada "],
        "location_region": [],
        "location_city": "Toronto",  # a plain string is accepted too
        "location_raw": " Toronto, ON (hybrid) ",
        "compensation": None,
        "employment_type": "Permanent Full-time",
        "deadline": "2026-12-01",
        "recruiter_name": "",
        "recruiter_contact": "x@y.z",
        "subrole_categories": ["Backend", " Cloud ", "Data", "ML", ""],
        "position_level": "Senior",
        "work_mode": "Hybrid",  # ignored: Jev decided Remote directly
    })
    assert out["Work_Mode"] == "Remote"
    assert out["Requisition_ID"] == "R-1"
    assert out["Location_Country"] == "Canada" and out["Location_City"] == "Toronto"
    assert out["Location_Region"] == "ON"  # implied by the city
    assert out["Location_Raw"] == "Toronto, ON (hybrid)"
    assert out["Compensation"] is None and out["Recruiter_Name"] is None
    assert out["Deadline"] == date(2026, 12, 1)
    assert out["Subrole_Categories"] == "Backend, Cloud, Data"
    # Compensation's structured columns follow, all blank when there is no pay.
    assert list(out) == [*FIELD_TO_COLUMN.values(), *COMP_COLUMNS]
    assert all(out[c] is None for c in COMP_COLUMNS)


def test_derive_gates_location_fields():
    cfg = JevSettings()
    d = derive(answers(has_location_country=noul(0.9), has_location_city=noul(0.1)), cfg)
    assert "location_country" in d.schema_fields
    assert "location_city" not in d.schema_fields
    # Region and raw text have no Jev question: they follow either location gate.
    assert {"location_region", "location_raw"} <= set(d.schema_fields)
    d = derive(answers(has_location_country=noul(0.1), has_location_city=noul(0.1)), cfg)
    assert not {"location_region", "location_raw"} & set(d.schema_fields)
    assert {"location_region", "location_raw"} <= set(derived_without_jev().schema_fields)


def test_row_values_normalize_multi_location_and_skip_currency_guess():
    out = row_values(derived_without_jev(), {
        "location_country": ["USA", "Canada"],
        "location_region": [],
        "location_city": ["Toronto, ON", "New York"],
        "location_raw": "Toronto; New York",
        "compensation": "$90,000 - $110,000 / year",
    })
    assert out["Location_Country"] == "United States; Canada"
    assert out["Location_Region"] == "ON; NY"
    assert out["Location_City"] == "Toronto; New York City"
    assert out["Comp_Currency"] is None  # two countries: "$" stays ambiguous


def test_row_values_keeps_deadline_phrase():
    assert row_values(derived_without_jev(), {"deadline": "Open until filled"})["Deadline"] == "Open until filled"
