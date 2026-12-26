"""Synthetic tracker shared by the test suite and the sandbox."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from backend.compensation import COMP_COLUMNS
from backend.excel.tracker import formulas_for
from backend.locations import RAW_COL, REGION_COL

HEADERS = [
    "Requisition_ID", "Organization", "Position_Title", "Compensation", "Work_Mode", "Employment_Type",
    "Deadline", "Applied_Date", "Posting_URL", "Application_Status", "Recruiter_Name", "Recruiter_Contact",
    "Outcome", "Role_Category", "Subrole_Categories", "Position_Level", "Days_Since_Applied", "Applied_Through",
    "Folder", "Found_From", "Location_Country", "Location_City", "Reapplied_Date",
    # Appended by scripts/one_time/migrate_compensation.py.
    *COMP_COLUMNS,
    # Appended by scripts/one_time/standardize_locations.py.
    REGION_COL, RAW_COL,
    "Posted_Date",
    # Appended by scripts/one_time/migrate_referrals.py.
    "Referred", "Referrer_Name",
]
# New columns are appended; these are the layouts before each addition, newest first.
PRE_REFERRAL_HEADERS = [h for h in HEADERS if h not in ("Referred", "Referrer_Name")]
PRE_POSTED_DATE_HEADERS = [h for h in PRE_REFERRAL_HEADERS if h != "Posted_Date"]
PRE_LOCATION_HEADERS = [h for h in PRE_POSTED_DATE_HEADERS if h not in (REGION_COL, RAW_COL)]
PRE_COMPENSATION_HEADERS = [h for h in PRE_LOCATION_HEADERS if h not in COMP_COLUMNS]
LEGACY_HEADERS = [h for h in PRE_COMPENSATION_HEADERS if h != "Reapplied_Date"]  # before Reapplied_Date


def make_tracker(path: Path, headers: list[str] = HEADERS) -> Path:
    """Minimal clone of the real tracker: the current headers, table ``Applications``
    over the header row and one empty seed row carrying the Days_Since_Applied formula."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(headers)
    ws.cell(2, headers.index("Days_Since_Applied") + 1).value = formulas_for(headers)["Days_Since_Applied"]
    table = Table(displayName="Applications", ref=f"A1:{get_column_letter(len(headers))}2")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(table)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
