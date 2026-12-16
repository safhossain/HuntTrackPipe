"""One-time: save the pay bands of every application that has none yet, read from its
tracker row's Compensation text (one band per ``;``-separated part; see
``backend/compensation.parse_bands``). Offline: no Jev / LLM calls.

Writes ``session.json`` only (``pay_bands``), under the session lock; Excel is read,
never written, so it may stay open. Applications that already have bands are left
alone, so re-running is safe. Lists the rows whose Comp_Min / Comp_Max match none of
their bands (the app shows those with a yellow warning) so they can be checked.

Usage (repo root)::

    npm run py -- -m scripts.one_time.backfill_pay_bands
    npm run py -- -m scripts.one_time.backfill_pay_bands --apply
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from typing import Any

from backend.compensation import COMP_MAX, COMP_MIN, parse_bands
from backend.config import Settings, settings
from backend.excel.tracker import Tracker
from backend.logs import setup_logging
from backend.sessions.models import PayBand, Session
from backend.sessions.store import SessionStore


@dataclass
class Plan:
    folder: str
    bands: list[dict[str, Any]]
    mismatch: list[str]  # Comp_ columns that match no band


def _matches(value: Any, figures: list[Any]) -> bool:
    return any(f is not None and abs(float(f) - float(value)) < 0.005 for f in figures)


def mismatches(row: dict[str, Any], bands: list[dict[str, Any]]) -> list[str]:
    """Comp_Min / Comp_Max values that equal no band's min / max (the app's yellow warning)."""
    out = []
    for column, side in ((COMP_MIN, "min"), (COMP_MAX, "max")):
        value = row.get(column)
        if isinstance(value, (int, float)) and not _matches(value, [b[side] for b in bands]):
            out.append(column)
    return out


def plan(cfg: Settings) -> list[Plan]:
    rows = {str(r.get("Folder")): r for r in Tracker(cfg.tracker_abs).read_all() if r.get("Folder")}
    out = []
    for s in SessionStore(cfg.applications_abs).list_sessions():
        row = rows.get(s.folder)
        if s.pay_bands or row is None:
            continue
        bands = parse_bands(row.get("Compensation"), row.get("Location_Country"))
        if bands:
            out.append(Plan(s.folder, bands, mismatches(row, bands)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="save the bands; without it, only preview")
    args = ap.parse_args(argv)
    cfg = settings()
    setup_logging(cfg, console_level=logging.WARNING)
    store = SessionStore(cfg.applications_abs)

    todo = plan(cfg)
    for p in todo:
        shown = "; ".join(
            f"{b['label'] + ' ' if b['label'] else ''}{b['min']}-{b['max']} {b['currency'] or '?'}/{b['period'] or '?'}"
            for b in p.bands
        )
        print(f"{p.folder}: {len(p.bands)} band(s): {shown}")
    print(f"{'Saving' if args.apply else 'Would save'} bands for {len(todo)} application(s).")
    flagged = [p for p in todo if p.mismatch]
    if flagged:
        print("Comp_Min / Comp_Max match none of the bands (shown with a yellow warning in the app):")
        for p in flagged:
            print(f"  {p.folder}: {', '.join(p.mismatch)}")
    if not args.apply:
        print("Preview only. Re-run with --apply to save them.")
        return 0
    for p in todo:
        def set_bands(s: Session, bands: list[dict[str, Any]] = p.bands) -> None:
            if not s.pay_bands:  # never replace bands saved since the preview
                s.pay_bands = [PayBand.model_validate(b) for b in bands]

        store.update(p.folder, set_bands)
    print("done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
