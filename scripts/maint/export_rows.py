"""Read-only: every managed application's tracker row, session values and (optionally)
posting text as JSON, for surveying a column before standardizing it.

Nothing is written; Excel may stay open. Only folders with a ``session.json`` are
included (``old/``, ``.htp_backup/`` and other folders are skipped), each matched to
its tracker row by Folder. ``--diff`` lists only the cells where Excel and
``session.json`` disagree, which is the check to run after a bulk change.

The output holds personal data: write it to a scratch directory, never into the repo.

Usage (repo root)::

    npm run py -- -m scripts.maint.export_rows --column Compensation --column Location_Country --posting --out <scratch>/rows.json
    npm run py -- -m scripts.maint.export_rows --diff
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

from backend.config import REPO_ROOT, Settings, settings
from backend.excel.tracker import Tracker
from backend.sessions.store import SessionStore


def outside_repo(value: str) -> Path:
    """argparse type for an output file that holds personal data."""
    path = Path(value).resolve()
    if path.is_relative_to(REPO_ROOT):
        raise argparse.ArgumentTypeError(f"{path} is inside the repo; this output holds personal data, so use a scratch directory")
    return path


def _plain(v: Any) -> Any:
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, str):
        return v.strip() or None
    return v


def export(cfg: Settings, columns: list[str] | None = None, posting: bool = False) -> list[dict[str, Any]]:
    rows = {str(r.get("Folder")): r for r in Tracker(cfg.tracker_abs).read_all() if r.get("Folder")}
    out: list[dict[str, Any]] = []
    for s in SessionStore(cfg.applications_abs).list_sessions():
        row = rows.get(s.folder)
        names = columns or sorted(set(row or {}) | set(s.review.values))
        item: dict[str, Any] = {
            "folder": s.folder,
            "in_tracker": row is not None,
            "tracker": {c: _plain((row or {}).get(c)) for c in names},
            # Only the columns session.json records (a cell the app never wrote, such as a
            # new row's default status, has no session value to compare).
            "session": {c: _plain(s.review.values[c]) for c in names if c in s.review.values},
        }
        if posting:
            item["posting"] = s.posting.text
        out.append(item)
    return out


def diff(items: list[dict[str, Any]], ignore: set[str]) -> list[str]:
    """One line per cell where Excel and session.json disagree (Excel is the source of truth)."""
    lines = []
    for item in items:
        if not item["in_tracker"]:
            lines.append(f"{item['folder']}: no tracker row")
            continue
        for col, value in item["tracker"].items():
            if col not in ignore and col in item["session"] and value != item["session"][col]:
                lines.append(f"{item['folder']}: {col}: tracker={value!r} session={item['session'][col]!r}")
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--column", action="append", help="only this tracker column (repeatable); default all")
    ap.add_argument("--posting", action="store_true", help="include the posting text")
    ap.add_argument("--diff", action="store_true", help="print only where Excel and session.json disagree")
    ap.add_argument("--out", type=outside_repo, help="write JSON here (outside the repo) instead of stdout")
    args = ap.parse_args(argv)

    items = export(settings(), args.column, args.posting)
    if args.diff:
        # Values the engine computes or that only Excel holds are not mirrored in session.json.
        lines = diff(items, ignore={"Days_Since_Applied", "Folder", "Outcome", "Reapplied_Date"})
        print("\n".join(lines) or "Excel and session.json agree.")
        print(f"{len(lines)} difference(s) across {len(items)} application(s).", file=sys.stderr)
        return 0
    text = json.dumps(items, ensure_ascii=False, indent=1)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {len(items)} application(s) to {args.out}", file=sys.stderr)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
