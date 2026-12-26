"""One-time: retire ``Early interest`` (and legacy ``Some interest``) from ``Outcome``.

* Rows with ``Application_Status`` of ``Applied`` or blank get ``Application_Status = Initial Contact``
  and ``Outcome = Pending``.
* Rows already at a higher stage keep their ``Application_Status`` and get ``Outcome = Pending``.
* Syncs Excel list validations so ``Initial Contact`` is added to ``Application_Status`` and
  ``Early interest`` is removed from ``Outcome``.

Previews by default; nothing changes without ``--apply`` (Excel closed).

Usage (repo root)::

    npm run py -- -m scripts.one_time.migrate_early_interest
    npm run py -- -m scripts.maint.bulk_edit --allow Application_Status --allow Outcome --real -- -m scripts.one_time.migrate_early_interest --apply
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from typing import Any

from backend.columns import list_validation_options
from backend.config import Settings, settings
from backend.excel.tracker import Tracker
from backend.logs import setup_logging
from backend.sessions.store import SessionStore

LEGACY_OUTCOMES = {"Early interest", "Some interest"}


@dataclass
class Plan:
    folder: str
    values: dict[str, Any]
    before_status: Any
    before_outcome: Any


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def plan(cfg: Settings) -> list[Plan]:
    rows = Tracker(cfg.tracker_abs).read_all()
    out: list[Plan] = []
    for row in rows:
        folder = row.get("Folder")
        if not folder:
            continue
        outcome = str(row.get("Outcome") or "").strip()
        if outcome not in LEGACY_OUTCOMES:
            continue
        status = row.get("Application_Status")
        status_str = "" if _blank(status) else str(status).strip()
        values: dict[str, Any] = {"Outcome": "Pending"}
        if status_str in ("", "Applied"):
            values["Application_Status"] = "Initial Contact"
        out.append(Plan(folder=str(folder), values=values, before_status=status, before_outcome=outcome))
    return out


def apply(cfg: Settings, plans: list[Plan]) -> None:
    store = SessionStore(cfg.applications_abs)
    tracker = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep)
    lists = list_validation_options(cfg)
    if not plans:
        tracker.sync_list_validations(lists)
        return
    for p in plans:
        tracker.write_row(
            p.folder,
            p.values,
            force_columns=set(p.values),
            list_options=lists,
            session_update=lambda result, p=p: store.update_with_workbook(p.folder, p.folder, result.written),
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write; without it, only preview")
    args = ap.parse_args(argv)

    cfg = settings()
    setup_logging(cfg, console_level=logging.WARNING)
    todo = plan(cfg)
    print(f"tracker: {cfg.tracker_abs}")
    for p in todo:
        print(f"  {p.folder}: ({p.before_status!r}, {p.before_outcome!r}) -> {p.values}")
    print(f"{'Writing' if args.apply else 'Would write'} {len(todo)} row(s).")
    if not args.apply:
        print("Preview only. Close Excel and re-run with --apply to write.")
        return 0
    Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep).check_writable()
    apply(cfg, todo)
    print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
