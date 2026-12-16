"""One-time: add the structured pay columns (Comp_Min, Comp_Max, Comp_Currency,
Comp_Period, Comp_Source) to the tracker and fill them from each row's Compensation
text (see ``backend/compensation.py``). Offline: no Jev / LLM calls.

* Comp_Source = Estimated where the old session-only "Estimated" toggle was on
  (``review.compensation_estimated``, cleared once moved), Posted for other rows with pay.
* Fill-only-empty: a cell that already holds a value is never changed, so re-running
  is safe and keeps edits made since.
* ``--fixes FILE``: per-folder corrections, applied first and overwriting the cell::

      {"<folder>": {"reason": "...", "Compensation": "<new text or null>",
                    "Comp_Min": 1, "Comp_Max": 2, "Comp_Currency": "CAD", "Comp_Period": "Year"}}

  Any key may be left out; structured keys replace what the parser would read.
* Prints the rows the parser is unsure about (several bands, unclear period or
  currency) so they can be checked by hand.

Previews by default; nothing changes without ``--apply`` (Excel closed). Before the
first write the tracker is copied to ``.htp_backup/pre-migrate_compensation_<time>.xlsx``,
which the rolling per-write backups never prune. Session files are written under the
session lock together with each tracker save.

Usage (repo root)::

    npm run py -- -m scripts.one_time.migrate_compensation
    npm run py -- -m scripts.one_time.migrate_compensation --fixes fixes.json --apply
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.columns import list_validation_options
from backend.compensation import (
    COMP_COLUMNS,
    COMP_CURRENCY,
    COMP_MAX,
    COMP_MIN,
    COMP_PERIOD,
    COMP_SOURCE,
    ESTIMATED,
    POSTED,
    compensation_values,
    parse_compensation,
)
from backend.config import Settings, settings
from backend.excel.tracker import BACKUP_DIR, NUMBER_FORMAT, ColumnSpec, Tracker
from backend.logs import setup_logging
from backend.sessions.models import Session
from backend.sessions.store import SESSION_FILE, SessionStore

SPECS = [
    ColumnSpec(COMP_MIN, like="Compensation", number_format=NUMBER_FORMAT),
    ColumnSpec(COMP_MAX, like="Compensation", number_format=NUMBER_FORMAT),
    ColumnSpec(COMP_CURRENCY, like="Compensation"),
    ColumnSpec(COMP_PERIOD, like="Compensation"),
    ColumnSpec(COMP_SOURCE, like="Compensation"),
]
FIX_KEYS = {"Compensation", *COMP_COLUMNS}
# Notes that need no human check: the country rule is the documented default.
ROUTINE_NOTE = "Currency taken from Location_Country"


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


@dataclass
class Plan:
    folder: str
    values: dict[str, Any]  # what to write
    force: set[str] = field(default_factory=set)  # columns a fix overwrites
    notes: list[str] = field(default_factory=list)
    reason: str | None = None
    clear_flag: bool = False


def _legacy_estimated(store: SessionStore, folder: str) -> bool:
    raw = json.loads((store.folder_path(folder) / SESSION_FILE).read_text(encoding="utf-8"))
    return bool((raw.get("review") or {}).get("compensation_estimated"))


def plan(cfg: Settings, fixes: dict[str, dict[str, Any]]) -> list[Plan]:
    store = SessionStore(cfg.applications_abs)
    rows = {str(r.get("Folder")): r for r in Tracker(cfg.tracker_abs).read_all() if r.get("Folder")}
    unknown = sorted(set(fixes) - set(rows))
    if unknown:
        raise SystemExit(f"--fixes names folders with no tracker row: {unknown}")
    out: list[Plan] = []
    for session in store.list_sessions():
        row = rows.get(session.folder)
        if row is None:
            continue
        fix = dict(fixes.get(session.folder, {}))
        bad = set(fix) - FIX_KEYS - {"reason"}
        if bad:
            raise SystemExit(f"--fixes {session.folder}: unknown keys {sorted(bad)}")
        p = Plan(session.folder, {}, reason=fix.pop("reason", None))

        text = row.get("Compensation")
        if "Compensation" in fix and fix["Compensation"] != text:
            text = fix["Compensation"]
            p.values["Compensation"] = text
            p.force.add("Compensation")
        derived = compensation_values(text, row.get("Location_Country"))
        parsed = parse_compensation(text, row.get("Location_Country"))
        p.notes = [n for n in (parsed.notes if parsed else []) if not n.startswith(ROUTINE_NOTE)]

        estimated = _legacy_estimated(store, session.folder)
        p.clear_flag = estimated
        if estimated and derived[COMP_SOURCE] == POSTED:
            derived[COMP_SOURCE] = ESTIMATED
        for col in COMP_COLUMNS:
            if col in fix:
                derived[col] = fix[col]
                p.force.add(col)
            if col in p.force:
                if row.get(col) != derived[col]:
                    p.values[col] = derived[col]
            elif derived[col] is not None and _blank(row.get(col)):
                p.values[col] = derived[col]
        if p.values or p.clear_flag:
            out.append(p)
    return out


def _clear_flag(s: Session) -> None:
    s.review.compensation_estimated = False


def apply(cfg: Settings, plans: list[Plan]) -> None:
    store = SessionStore(cfg.applications_abs)
    tracker = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep)
    lists = list_validation_options(cfg)
    for p in plans:
        tracker.write_row(
            p.folder, p.values, force_columns=p.force, list_options=lists,
            session_update=lambda result, p=p: store.update_with_workbook(
                p.folder, p.folder, result.written, mutate=_clear_flag if p.clear_flag else None,
            ),
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--fixes", type=Path, help="JSON file of per-folder corrections (see the module docstring)")
    ap.add_argument("--apply", action="store_true", help="write; without it, only preview")
    args = ap.parse_args(argv)

    cfg = settings()
    setup_logging(cfg, console_level=logging.WARNING)
    fixes = json.loads(args.fixes.read_text(encoding="utf-8")) if args.fixes else {}
    tracker = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep)
    missing = [s.name for s in SPECS if s.name not in tracker.headers()]
    print(f"tracker: {cfg.tracker_abs}")
    print(f"columns to add: {missing or 'none (already there)'}")

    todo = plan(cfg, fixes)
    review: list[Plan] = []
    for p in todo:
        shown = {k: v for k, v in p.values.items()}
        line = f"{p.folder}: {shown}" + (" [forced: " + ", ".join(sorted(p.force)) + "]" if p.force else "")
        if p.clear_flag:
            line += " [Estimated toggle -> Comp_Source]"
        print(line)
        if p.reason:
            print(f"    fix: {p.reason}")
        if p.notes and not p.force:
            review.append(p)
    print(f"{'Writing' if args.apply else 'Would write'} {len(todo)} row(s); {len(fixes)} fix(es).")
    if review:
        print("Check by hand (the parser was unsure):")
        for p in review:
            print(f"  {p.folder}: {'; '.join(p.notes)}")

    if not args.apply:
        print("Preview only. Close Excel and re-run with --apply to write.")
        return 0
    tracker.check_writable()
    bdir = cfg.tracker_abs.parent / BACKUP_DIR
    bdir.mkdir(exist_ok=True)
    keep = bdir / f"pre-migrate_compensation_{datetime.now():%Y%m%d-%H%M%S}{cfg.tracker_abs.suffix}"
    shutil.copy2(cfg.tracker_abs, keep)
    print(f"backup: {keep}")
    added = tracker.add_columns(SPECS, list_options=list_validation_options(cfg))
    print(f"columns added: {added or 'none'}")
    apply(cfg, todo)
    print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
