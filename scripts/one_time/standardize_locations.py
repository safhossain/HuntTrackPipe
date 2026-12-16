"""One-time: add Location_Region and Location_Raw to the tracker and rewrite the
location columns in the canonical format of ``backend/locations.py``.

* Location_Country / Location_Region / Location_City are re-parsed and written back
  in canonical form ("; " between values, primary first; regions and countries
  implied by the cities filled in). Cells already canonical are left alone.
* Location_Raw is only written from ``--fixes`` (fill-only-empty otherwise).
* ``--fixes FILE``: per-folder corrections, applied before normalizing and
  overwriting the cell (null clears it)::

      {"<folder>": {"reason": "...", "Location_Country": "United States; Canada",
                    "Location_Region": null, "Location_City": null,
                    "Location_Raw": "Remote (United States | Canada)"}}

  Any key may be left out. Corrections name real applications, so keep the file
  outside the repo (next to the backup).
* Prints values the vocabulary does not know, so they can be checked by hand.

Previews by default; nothing changes without ``--apply`` (Excel closed). Before the
first write the tracker is copied to ``.htp_backup/pre-standardize_locations_<time>.xlsx``,
which the rolling per-write backups never prune. Session files are written under the
session lock together with each tracker save.

Usage (repo root)::

    npm run py -- -m scripts.one_time.standardize_locations --fixes fixes.json
    npm run py -- -m scripts.one_time.standardize_locations --fixes fixes.json --apply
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
from backend.config import Settings, settings
from backend.excel.tracker import BACKUP_DIR, ColumnSpec, Tracker
from backend.locations import (
    CITY_COL,
    COUNTRIES,
    COUNTRY_COL,
    LOCATION_COLUMNS,
    RAW_COL,
    REGION_COL,
    REGIONS,
    lookup_city,
    normalize_location,
    split_cell,
)
from backend.logs import setup_logging
from backend.sessions.store import SessionStore

SPECS = [ColumnSpec(REGION_COL, like=CITY_COL), ColumnSpec(RAW_COL, like=CITY_COL)]
STRUCTURED = (COUNTRY_COL, REGION_COL, CITY_COL)


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _text(v: Any) -> str | None:
    return None if _blank(v) else str(v).strip()


@dataclass
class Plan:
    folder: str
    values: dict[str, Any]  # what to write
    before: dict[str, Any]
    force: set[str] = field(default_factory=set)
    reason: str | None = None


def unknown_values(values: dict[str, Any]) -> list[str]:
    """Values outside the vocabulary (kept as written; worth a look)."""
    out = [f"country {c!r}" for c in split_cell(values.get(COUNTRY_COL)) if c not in COUNTRIES]
    out += [f"region {r!r}" for r in split_cell(values.get(REGION_COL)) if r not in REGIONS]
    regions = split_cell(values.get(REGION_COL))
    countries = split_cell(values.get(COUNTRY_COL))
    out += [f"city {c!r}" for c in split_cell(values.get(CITY_COL)) if lookup_city(c, regions, countries) is None]
    return out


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
        bad = set(fix) - set(LOCATION_COLUMNS) - {"reason"}
        if bad:
            raise SystemExit(f"--fixes {session.folder}: unknown keys {sorted(bad)}")
        before = {c: _text(row.get(c)) for c in LOCATION_COLUMNS}
        p = Plan(session.folder, {}, before, reason=fix.pop("reason", None))
        source = {c: fix[c] if c in fix else before[c] for c in STRUCTURED}
        after = normalize_location(source[COUNTRY_COL], source[REGION_COL], source[CITY_COL])
        for col in STRUCTURED:
            if after[col] != before[col]:
                p.values[col] = after[col]
                p.force.add(col)
        if RAW_COL in fix and _text(fix[RAW_COL]) != before[RAW_COL]:
            p.values[RAW_COL] = _text(fix[RAW_COL])
            p.force.add(RAW_COL)
        if p.values:
            out.append(p)
    return out


def apply(cfg: Settings, plans: list[Plan]) -> None:
    store = SessionStore(cfg.applications_abs)
    tracker = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep)
    lists = list_validation_options(cfg)
    for p in plans:
        tracker.write_row(
            p.folder, p.values, force_columns=p.force, list_options=lists,
            session_update=lambda result, p=p: store.update_with_workbook(p.folder, p.folder, result.written),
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
    review: list[tuple[str, list[str]]] = []
    for p in todo:
        print(p.folder)
        for col, new in p.values.items():
            print(f"    {col}: {p.before[col]!r} -> {new!r}")
        if p.reason:
            print(f"    fix: {p.reason}")
        odd = unknown_values({**p.before, **p.values})
        if odd:
            review.append((p.folder, odd))
    print(f"{'Writing' if args.apply else 'Would write'} {len(todo)} row(s); {len(fixes)} fix(es).")
    if review:
        print("Not in the vocabulary (kept as written; check by hand):")
        for folder, odd in review:
            print(f"  {folder}: {', '.join(odd)}")

    if not args.apply:
        print("Preview only. Close Excel and re-run with --apply to write.")
        return 0
    tracker.check_writable()
    bdir = cfg.tracker_abs.parent / BACKUP_DIR
    bdir.mkdir(exist_ok=True)
    keep = bdir / f"pre-standardize_locations_{datetime.now():%Y%m%d-%H%M%S}{cfg.tracker_abs.suffix}"
    shutil.copy2(cfg.tracker_abs, keep)
    print(f"backup: {keep}")
    added = tracker.add_columns(SPECS, list_options=list_validation_options(cfg))
    print(f"columns added: {added or 'none'}")
    apply(cfg, todo)
    print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
