"""Subrole vocabulary: aliases fold, free labels survive, old rows migrate."""
from backend.excel.tracker import Tracker
from backend.jev.derive import derive
from backend.config import JevSettings
from backend.llm.postprocess import row_values
from backend.llm.schema_builder import FIELD_SPECS
from backend.sessions.store import SessionStore
from backend.subroles import SUBROLE_ALIASES, SUBROLE_CATEGORIES, normalize_subroles
from scripts.one_time import migrate_subroles

from .test_jev_schema import answers


def test_vocabulary_is_about_sixty_comma_free_labels():
    assert 50 <= len(SUBROLE_CATEGORIES) <= 70
    assert len({s.casefold() for s in SUBROLE_CATEGORIES}) == len(SUBROLE_CATEGORIES)
    assert not any("," in s for s in SUBROLE_CATEGORIES)
    # Every alias points at a listed label (or is deliberately dropped).
    assert {v for v in SUBROLE_ALIASES.values() if v is not None} <= set(SUBROLE_CATEGORIES)
    assert not set(SUBROLE_ALIASES) & {s.casefold() for s in SUBROLE_CATEGORIES}


def test_normalize_folds_aliases_and_keeps_free_labels():
    raw = ["full stack", "ReactJS", "Next.js", "Software Development", "Quantum Widgets", "LLM"]
    assert normalize_subroles(raw) == ["Full-stack", "React", "Quantum Widgets", "Generative AI"]
    assert normalize_subroles(raw, 3) == ["Full-stack", "React", "Quantum Widgets"]
    assert normalize_subroles([" ", "", "python", "Python"]) == ["Python"]


def test_extraction_prompts_the_vocabulary_and_normalizes_output():
    description = FIELD_SPECS["subrole_categories"]["description"]
    assert all(label in description for label in SUBROLE_CATEGORIES)
    assert "allowed to use a label that is not in it" in description
    out = row_values(derive(answers(), JevSettings()), {"subrole_categories": ["Kubernetes", "Docker", "Bespoke Thing"]})
    assert out["Subrole_Categories"] == "Docker / Kubernetes, Bespoke Thing"


def test_migration_rewrites_tracker_and_session(env, session):
    tracker = Tracker(env.tracker_abs)
    old = "Full-stack development, Software Development, ReactJS, Bespoke"
    tracker.write_row(session.folder, {"Subrole_Categories": old}, fill_only_empty=False)
    store = SessionStore(env.applications_abs)
    s = store.load(session.folder)
    s.review.values["Subrole_Categories"] = old
    store.save(s)

    assert migrate_subroles.main(["--dry-run"]) == 0
    assert tracker.read_row(session.folder)["Subrole_Categories"] == old

    assert migrate_subroles.main([]) == 0
    assert tracker.read_row(session.folder)["Subrole_Categories"] == "Full-stack, React, Bespoke"
    assert store.load(session.folder).review.values["Subrole_Categories"] == "Full-stack, React, Bespoke"
    assert migrate_subroles.remap("Software Development") is None


def test_role_category_map_migration(env, session, tmp_path):
    from scripts.one_time import migrate_role_category_map as mig

    tracker = Tracker(env.tracker_abs)
    store = SessionStore(env.applications_abs)
    good = tmp_path / "map.json"
    good.write_text(f'{{"{session.folder}": "Talent Pool"}}', encoding="utf-8")
    bad = tmp_path / "bad.json"
    bad.write_text(f'{{"{session.folder}": "Not A Category"}}', encoding="utf-8")

    assert mig.main(["--map", str(bad)]) == 1
    assert mig.main(["--map", str(good), "--dry-run"]) == 0
    assert tracker.read_row(session.folder)["Role_Category"] == "Backend"
    assert mig.main(["--map", str(good)]) == 0
    assert tracker.read_row(session.folder)["Role_Category"] == "Talent Pool"
    assert store.load(session.folder).review.values["Role_Category"] == "Talent Pool"
    assert "Talent Pool" in tracker.read_list_options(["Role_Category"])["Role_Category"]
