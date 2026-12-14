"""One-time: add the ``Reapplied_Date`` column to the tracker's Applications table
and switch ``Days_Since_Applied`` to count from it when it is set.

Touches only the table header row, the new column, the Days_Since_Applied cells
that still hold the original formula, and the table's calculated-column formula.
A backup goes to ``.htp_backup/`` first (as with every tracker save). Safe to re-run.

Usage (repo root, venv active, Excel closed)::

    python -m scripts.one_time.migrate_reapplied_date
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.config import settings  # noqa: E402
from backend.excel.tracker import Tracker  # noqa: E402
from backend.logs import setup_logging  # noqa: E402


def main() -> int:
    cfg = settings()
    setup_logging(cfg, console_level=logging.WARNING)
    tracker = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep)
    print(f"tracker: {cfg.tracker_abs}")
    result = tracker.add_reapplied_column()
    print(f"Reapplied_Date column added: {result['added']}")
    print(f"Days_Since_Applied cells updated: {result['formulas_updated']}")
    print(f"table calculated-column formula updated: {bool(result['calculated_columns'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
