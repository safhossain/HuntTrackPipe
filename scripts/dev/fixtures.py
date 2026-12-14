"""Synthetic tracker shared by the test suite and the sandbox."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from backend.excel.tracker import formulas_for

HEADERS = [
    "Requisition_ID", "Organization", "Position_Title", "Compensation", "Work_Mode", "Employment_Type",
    "Deadline", "Applied_Date", "Posting_URL", "Application_Status", "Recruiter_Name", "Recruiter_Contact",
    "Outcome", "Role_Category", "Subrole_Categories", "Position_Level", "Days_Since_Applied", "Applied_Through",
    "Folder", "Found_From", "Location_Country", "Location_City", "Reapplied_Date",
]
# The tracker layout before the Reapplied_Date migration.
LEGACY_HEADERS = [h for h in HEADERS if h != "Reapplied_Date"]


def make_tracker(path: Path, headers: list[str] = HEADERS) -> Path:
    """Minimal clone of the real tracker: 23 headers, table ``Applications`` over A1:W2,
    one empty seed row carrying the Days_Since_Applied formula."""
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
