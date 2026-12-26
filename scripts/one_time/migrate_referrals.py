"""One-time: add ``Referred`` and ``Referrer_Name`` columns to the tracker table
and refresh Excel's dropdown validations.

Previews by default; nothing changes without ``--apply`` (Excel closed).

Usage (repo root)::

    npm run py -- -m scripts.one_time.migrate_referrals
    npm run py -- -m scripts.maint.bulk_edit --allow Referred --allow Referrer_Name --allow Found_From --real -- -m scripts.one_time.migrate_referrals --apply
"""
from __future__ import annotations

import argparse
import logging

from backend.columns import list_validation_options
from backend.config import settings
from backend.excel.tracker import ColumnSpec, Tracker
from backend.logs import setup_logging

SPECS = [
    ColumnSpec("Referred", like="Found_From"),
    ColumnSpec("Referrer_Name", like="Recruiter_Name"),
]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write; without it, only preview")
    args = ap.parse_args(argv)

    cfg = settings()
    setup_logging(cfg, console_level=logging.WARNING)
    tracker = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep)
    missing = [s.name for s in SPECS if s.name not in tracker.headers()]
    print(f"tracker: {cfg.tracker_abs}")
    print(f"columns to add: {missing or 'none (already there)'}")

    if not args.apply:
        print("Preview only. Close Excel and re-run with --apply to write.")
        return 0
    tracker.check_writable()
    added = tracker.add_columns(SPECS, list_options=list_validation_options(cfg))
    print(f"columns added: {added or 'none'}")
    print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
