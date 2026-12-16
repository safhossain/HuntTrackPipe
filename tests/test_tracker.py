from datetime import date, timedelta
from pathlib import Path

import pytest
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from backend.excel.tracker import (
    BACKUP_DIR,
    FORMULA_COLS,
    REAPPLIED_FORMULA_COLS,
    Tracker,
    TrackerError,
    TrackerLocked,
)

from .conftest import HEADERS, LEGACY_HEADERS, PRE_COMPENSATION_HEADERS, make_tracker


@pytest.fixture
def tracker(tmp_path: Path) -> Tracker:
    return Tracker(make_tracker(tmp_path / "t.xlsx"), backups_keep=2)


def _table_ref(path: Path) -> str:
    ws = load_workbook(path)["Sheet1"]
    return ws.tables["Applications"].ref


def test_headers_and_seed_row(tracker: Tracker):
    assert tracker.headers() == HEADERS
    assert tracker.read_all() == []  # seed row is empty -> not listed


def test_ghosted_age_and_outcome(tracker: Tracker):
    today = date.today()
    for folder, status, outcome, applied in [
        ("due", "Applied", "Pending", today - timedelta(days=21)),
        ("tomorrow", "Applied", "Pending", today - timedelta(days=20)),
        ("interview", "AI Interview", "Pending", today - timedelta(days=45)),
        ("interest", "Applied", "Early interest", today - timedelta(days=45)),
        ("missing", "Applied", "Pending", None),
        ("invalid", "Applied", "Pending", "unknown"),
    ]:
        tracker.write_row(folder, {"Application_Status": status, "Outcome": outcome, "Applied_Date": applied})
    assert tracker.read_row("due")["Outcome"] == "Ghosted"
    assert tracker.read_row("tomorrow")["Outcome"] == "Pending"
    assert tracker.mark_ghosted_applications(today + timedelta(days=1)) == 1
    assert tracker.read_row("tomorrow")["Outcome"] == "Ghosted"
    assert tracker.mark_ghosted_applications(today + timedelta(days=1)) == 0
    assert tracker.read_row("interest")["Outcome"] == "Early interest"
    for folder in ("interview", "missing", "invalid"):
        assert tracker.read_row(folder)["Outcome"] == "Pending"


def test_first_write_uses_seed_row_and_defaults(tracker: Tracker):
    rep = tracker.write_row("F1", {"Organization": "Acme", "Deadline": date(2026, 12, 1), "Position_Title": None})
    assert rep.row == 2 and rep.created
    row = tracker.read_row("F1")
    assert row["Organization"] == "Acme" and row["Deadline"] == date(2026, 12, 1)
    assert row["Application_Status"] == "Not Applied" and row["Outcome"] == "Pending"
    assert str(row["Days_Since_Applied"]).startswith("=IF(")
    assert row["Position_Title"] is None
    assert _table_ref(tracker.path) == f"A1:{get_column_letter(len(HEADERS))}2"
    assert "Position_Title" not in rep.written


def test_second_folder_appends_and_extends_table(tracker: Tracker):
    tracker.write_row("F1", {"Organization": "Acme"})
    rep = tracker.write_row("F2", {"Organization": "Beta"})
    assert rep.row == 3 and rep.created
    assert _table_ref(tracker.path) == f"A1:{get_column_letter(len(HEADERS))}3"
    assert [r["Folder"] for r in tracker.read_all()] == ["F1", "F2"]
    assert str(tracker.read_row("F2")["Days_Since_Applied"]).startswith("=IF(")


def test_fill_only_empty_then_force(tracker: Tracker):
    tracker.write_row("F1", {"Organization": "Acme", "Compensation": None})
    rep = tracker.write_row("F1", {"Organization": "ACME Inc", "Compensation": "$1"})
    assert not rep.created and rep.row == 2
    assert rep.written == {"Compensation": "$1"}
    assert rep.skipped == {"Organization": ("Acme", "ACME Inc")}
    assert tracker.read_row("F1")["Organization"] == "Acme"

    rep = tracker.write_row("F1", {"Organization": "ACME Inc"}, force_columns={"Organization"})
    assert rep.written == {"Organization": "ACME Inc"} and not rep.skipped
    assert tracker.read_row("F1")["Organization"] == "ACME Inc"

    # Writing the same value again is neither written nor skipped.
    rep = tracker.write_row("F1", {"Organization": "ACME Inc"})
    assert not rep.written and not rep.skipped


def test_unknown_column_is_an_error(tracker: Tracker):
    with pytest.raises(TrackerError):
        tracker.write_row("F1", {"Nope": 1})


def test_ensure_columns_appends_headers(tmp_path: Path):
    from openpyxl import Workbook
    from openpyxl.worksheet.table import Table, TableStyleInfo

    path = tmp_path / "slim.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    slim = ["Organization", "Folder", "Found_From"]
    ws.append(slim)
    ws.append(["Acme", "F1", None])
    table = Table(displayName="Applications", ref="A1:C2")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(table)
    wb.save(path)

    t = Tracker(path, backups_keep=1)
    assert t.ensure_columns(["Location_Country", "Location_City"]) == ["Location_Country", "Location_City"]
    assert t.headers() == slim + ["Location_Country", "Location_City"]
    assert _table_ref(path) == "A1:E2"
    assert [c.name for c in load_workbook(path)["Sheet1"].tables["Applications"].tableColumns] == t.headers()
    assert t.ensure_columns(["Location_Country", "Location_City"]) == []  # idempotent
    t.write_row("F1", {"Location_Country": "Canada", "Location_City": "Toronto"})
    row = t.read_row("F1")
    assert row["Location_Country"] == "Canada" and row["Location_City"] == "Toronto"


def test_backups_are_rotated(tracker: Tracker):
    for i in range(4):
        tracker.write_row(f"F{i}", {"Organization": f"O{i}"})
    backups = list((tracker.path.parent / BACKUP_DIR).glob("t.*.xlsx"))
    assert len(backups) == 2


def test_lock_detection(tracker: Tracker):
    owner = tracker.path.with_name("~$t.xlsx")
    owner.write_text("")
    with pytest.raises(TrackerLocked):
        tracker.check_writable()
    with pytest.raises(TrackerLocked):
        tracker.write_row("F1", {"Organization": "Acme"})
    owner.unlink()
    tracker.check_writable()


def test_missing_table(tmp_path: Path):
    from openpyxl import Workbook

    p = tmp_path / "plain.xlsx"
    Workbook().save(p)
    with pytest.raises(TrackerError):
        Tracker(p).headers()


def test_sync_list_validations_by_header(tracker: Tracker):
    touched = tracker.sync_list_validations({
        "Applied_Through": ["Org-Portal", "Lever"],
        "Found_From": ["HiringCafe", "Referral"],
        "Missing_Col": ["Nope"],  # ignored
    })
    # The number columns' "decimal >= 0" validation is refreshed with the lists.
    assert set(touched) == {"Applied_Through", "Found_From", "Comp_Min", "Comp_Max"}
    wb = load_workbook(tracker.path)
    dvs = {str(dv.sqref): dv.formula1 for dv in wb.active.data_validations.dataValidation}
    assert any("Lever" in f for f in dvs.values())
    assert any("Referral" in f for f in dvs.values())
    # Table body only (seed data row 2) — not whole-column to 1048576.
    assert all("1048576" not in str(ref) for ref in dvs)
    assert any(str(ref).endswith("2") for ref in dvs)

    # Reinforced on write_row in the same save.
    tracker.write_row("F1", {"Organization": "Acme"}, list_options={"Application_Status": ["Not Applied", "Offer-Stage"]})
    wb = load_workbook(tracker.path)
    formulas = [dv.formula1 for dv in wb.active.data_validations.dataValidation]
    assert any("Offer-Stage" in f for f in formulas)


def test_clear_column_body(tracker: Tracker):
    tracker.write_row("F1", {"Employment_Type": "Permanent Full-time"})
    assert tracker.read_row("F1").get("Employment_Type") == "Permanent Full-time"
    cleared = tracker.clear_column_body("Employment_Type")
    assert cleared >= 1
    assert tracker.read_row("F1").get("Employment_Type") in (None, "")


def test_list_validation_rejects_comma_and_overlong(tracker: Tracker):
    with pytest.raises(TrackerError, match="commas"):
        tracker.sync_list_validations({"Applied_Through": ["A,B"]})
    with pytest.raises(TrackerError, match="too long"):
        tracker.sync_list_validations({"Applied_Through": ["x" * 256]})


def test_role_category_validation_roundtrip_and_growth(tracker: Tracker):
    from backend.columns import list_validation_options
    from backend.config import Settings

    options = list_validation_options(Settings())
    roles = options["Role_Category"]
    assert "Game Engines" in roles
    # A short legacy list still fits Excel's inline limit; the full list needs the hidden-sheet range.
    legacy_roles = [role for role in roles if role != "Game Engines"][:10]
    assert len(",".join(legacy_roles)) <= 255 < len(",".join(roles))
    tracker.sync_list_validations({"Role_Category": legacy_roles})
    assert tracker.read_list_options(["Role_Category"]) == {"Role_Category": legacy_roles}
    assert load_workbook(tracker.path).sheetnames == ["Sheet1"]

    tracker.sync_list_validations(options)
    assert tracker.read_list_options(["Role_Category"]) == {"Role_Category": roles}
    tracker.write_row("F1", {"Role_Category": "Backend"}, list_options=options)

    expanded_roles = [*roles, "Former Role Category"]
    tracker.sync_list_validations({"Role_Category": expanded_roles})
    assert tracker.read_list_options(["Role_Category"]) == {"Role_Category": expanded_roles}
    tracker.write_row("F2", {"Role_Category": "Game Engines"}, list_options=options)
    assert tracker.read_list_options(["Role_Category"]) == {"Role_Category": roles}
    assert tracker.read_row("F2")["Role_Category"] == "Game Engines"

    wb = load_workbook(tracker.path)
    assert wb.sheetnames == ["Sheet1", "_HTP_Lists"]
    assert wb["_HTP_Lists"].sheet_state == "veryHidden"
    assert wb["_HTP_Lists"].cell(len(roles) + 1, 1).value is None
    assert list(wb.defined_names["HTP_Role_Category_Options"].destinations) == [
        ("_HTP_Lists", f"$A$1:$A${len(roles)}"),
    ]
    validations = {str(dv.sqref): dv.formula1 for dv in wb["Sheet1"].data_validations.dataValidation}
    assert validations["N2:N3"] == "HTP_Role_Category_Options"
    assert validations["M2:M3"] == '"' + ",".join(options["Outcome"]) + '"'


def test_read_list_options_roundtrip(tracker: Tracker):
    tracker.sync_list_validations({"Found_From": ["HiringCafe", "Referral"]})
    got = tracker.read_list_options(["Found_From", "Applied_Through"])
    assert got["Found_From"] == ["HiringCafe", "Referral"]
    assert got["Applied_Through"] is None  # no DV on that column yet


def test_parse_list_formula_strips_excel_spaces():
    from backend.excel.tracker import parse_list_formula

    # Excel UI often writes "a, b, c"; HTP writes "a,b,c". Both must compare equal.
    spaced = parse_list_formula('"Not Applied, Applied, Recruiter-Screening"')
    tight = parse_list_formula('"Not Applied,Applied,Recruiter-Screening"')
    assert spaced == ["Not Applied", "Applied", "Recruiter-Screening"]
    assert spaced == tight


def test_dropdown_compare_and_cache(env):
    from backend.columns import editable_list_options
    from backend.excel.dropdown_sync import compare_dropdowns, dropdown_cache

    dropdown_cache.clear()
    opts = editable_list_options(env)
    Tracker(env.tracker_abs, backups_keep=2).sync_list_validations(opts)

    a = compare_dropdowns(env, locked=False, force=True)
    assert a.status == "in_sync"
    b = compare_dropdowns(env, locked=False, force=False)
    assert b.status == "in_sync" and b.checked_at == a.checked_at  # cache hit

    locked = compare_dropdowns(env, locked=True)
    assert locked.status == "locked"

    Tracker(env.tracker_abs, backups_keep=2).sync_list_validations({"Found_From": ["X"]})
    dropdown_cache.clear()
    c = compare_dropdowns(env, locked=False, force=True)
    assert c.status == "mismatched"
    assert any(d.column == "Found_From" and d.changed for d in c.columns)
    assert editable_list_options(env)["Found_From"] != ["X"]


def test_days_formula_counts_from_reapplied_date(tracker: Tracker):
    tracker.write_row("F1", {"Organization": "Acme"})
    assert tracker.read_row("F1")["Days_Since_Applied"] == REAPPLIED_FORMULA_COLS["Days_Since_Applied"]


def test_legacy_tracker_never_references_missing_column(tmp_path: Path):
    t = Tracker(make_tracker(tmp_path / "legacy.xlsx", LEGACY_HEADERS))
    t.write_row("F1", {"Organization": "Acme"})
    t.write_row("F2", {"Organization": "Beta"})
    for folder in ("F1", "F2"):
        assert t.read_row(folder)["Days_Since_Applied"] == FORMULA_COLS["Days_Since_Applied"]
    with pytest.raises(TrackerError):
        t.write_row("F1", {"Reapplied_Date": date.today()})


def test_ghosted_counts_from_reapplied_date(tracker: Tracker):
    today = date.today()
    base = {"Application_Status": "Applied", "Outcome": "Pending", "Applied_Date": today - timedelta(days=60)}
    tracker.write_row("recent", {**base, "Reapplied_Date": today - timedelta(days=5)})
    tracker.write_row("old", {**base, "Reapplied_Date": today - timedelta(days=21)})
    tracker.write_row("bad", {**base, "Reapplied_Date": "soon"})
    assert tracker.read_row("recent")["Outcome"] == "Pending"
    assert tracker.read_row("old")["Outcome"] == "Ghosted"
    assert tracker.read_row("bad")["Outcome"] == "Pending"
    assert tracker.read_row("recent")["Reapplied_Date"] == today - timedelta(days=5)
    assert tracker.mark_ghosted_applications(today + timedelta(days=16)) == 1
    assert tracker.read_row("recent")["Outcome"] == "Ghosted"


def test_add_reapplied_column_migrates_legacy_tracker(tmp_path: Path):
    from openpyxl.worksheet.table import TableFormula

    path = make_tracker(tmp_path / "legacy.xlsx", LEGACY_HEADERS)
    t = Tracker(path, backups_keep=2)
    t.write_row("F1", {"Organization": "Acme", "Applied_Date": date(2026, 11, 16)})
    t.write_row("F2", {"Organization": "Beta"})
    wb = load_workbook(path)
    table = wb["Sheet1"].tables["Applications"]
    for col in table.tableColumns:
        if col.name == "Days_Since_Applied":
            col.calculatedColumnFormula = TableFormula(attr_text=FORMULA_COLS["Days_Since_Applied"][1:])
    wb.save(path)

    result = t.add_reapplied_column()
    assert result == {"added": True, "formulas_updated": 2, "calculated_columns": ["Days_Since_Applied"]}
    assert t.headers() == PRE_COMPENSATION_HEADERS
    assert _table_ref(path) == "A1:W3"
    ws = load_workbook(path)["Sheet1"]
    table = ws.tables["Applications"]
    assert [c.name for c in table.tableColumns] == PRE_COMPENSATION_HEADERS
    calc = next(c for c in table.tableColumns if c.name == "Days_Since_Applied").calculatedColumnFormula
    assert calc.attr_text == REAPPLIED_FORMULA_COLS["Days_Since_Applied"][1:]
    assert ws.cell(2, len(PRE_COMPENSATION_HEADERS)).number_format == "yyyy-mm-dd"
    for folder in ("F1", "F2"):
        assert t.read_row(folder)["Days_Since_Applied"] == REAPPLIED_FORMULA_COLS["Days_Since_Applied"]
    assert t.read_row("F1")["Applied_Date"] == date(2026, 11, 16)

    assert t.add_reapplied_column() == {"added": False, "formulas_updated": 0, "calculated_columns": []}
    t.write_row("F1", {"Reapplied_Date": date(2026, 12, 9)})
    assert t.read_row("F1")["Reapplied_Date"] == date(2026, 12, 9)


def test_add_reapplied_column_refuses_occupied_neighbour(tmp_path: Path):
    path = make_tracker(tmp_path / "legacy.xlsx", LEGACY_HEADERS)
    wb = load_workbook(path)
    wb["Sheet1"].cell(1, len(LEGACY_HEADERS) + 1).value = "my notes"
    wb.save(path)
    with pytest.raises(TrackerError):
        Tracker(path).add_reapplied_column()


def test_old_formula_is_upgraded_on_write(tmp_path: Path):
    path = make_tracker(tmp_path / "t.xlsx")
    wb = load_workbook(path)
    wb["Sheet1"].cell(2, HEADERS.index("Days_Since_Applied") + 1).value = FORMULA_COLS["Days_Since_Applied"]
    wb.save(path)
    t = Tracker(path)
    t.write_row("F1", {"Organization": "Acme"})
    assert t.read_row("F1")["Days_Since_Applied"] == REAPPLIED_FORMULA_COLS["Days_Since_Applied"]


def test_numbers_get_a_number_format_and_the_columns_a_number_validation(tracker: Tracker):
    tracker.write_row("F1", {"Comp_Min": 59500, "Comp_Max": 21.5}, list_options={"Comp_Currency": ["CAD", "USD"]})
    ws = load_workbook(tracker.path)["Sheet1"]
    assert ws.cell(2, HEADERS.index("Comp_Min") + 1).number_format == "#,##0"
    assert ws.cell(2, HEADERS.index("Comp_Max") + 1).number_format == "#,##0.00"
    assert tracker.read_row("F1")["Comp_Min"] == 59500
    decimals = {str(dv.sqref): dv for dv in ws.data_validations.dataValidation if dv.type == "decimal"}
    letters = {get_column_letter(HEADERS.index(c) + 1) for c in ("Comp_Min", "Comp_Max")}
    assert {ref[0:2].rstrip("0123456789") for ref in decimals} == letters
    assert all(dv.operator == "greaterThanOrEqual" and dv.formula1 == "0" for dv in decimals.values())


def test_add_columns_appends_styled_columns_once(tmp_path: Path):
    from backend.excel.tracker import ColumnSpec

    path = make_tracker(tmp_path / "old.xlsx", PRE_COMPENSATION_HEADERS)
    t = Tracker(path, backups_keep=2)
    t.write_row("F1", {"Organization": "Acme", "Compensation": "$1"})
    specs = [ColumnSpec("Comp_Min", like="Compensation", number_format="#,##0"), ColumnSpec("Comp_Currency")]
    assert t.add_columns(specs, list_options={"Comp_Currency": ["CAD", "USD"]}) == ["Comp_Min", "Comp_Currency"]
    assert t.headers() == [*PRE_COMPENSATION_HEADERS, "Comp_Min", "Comp_Currency"]
    ws = load_workbook(path)["Sheet1"]
    assert [c.name for c in ws.tables["Applications"].tableColumns] == t.headers()
    assert ws.cell(2, len(PRE_COMPENSATION_HEADERS) + 1).number_format == "#,##0"
    assert any(dv.type == "list" and "USD" in dv.formula1 for dv in ws.data_validations.dataValidation)
    assert t.add_columns(specs) == []
    assert t.read_row("F1")["Compensation"] == "$1"


def test_a_missing_migrated_column_names_its_migration(tmp_path: Path):
    t = Tracker(make_tracker(tmp_path / "old.xlsx", PRE_COMPENSATION_HEADERS))
    with pytest.raises(TrackerError, match="migrate_compensation --apply"):
        t.write_row("F1", {"Comp_Min": 1})
