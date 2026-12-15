"""One-time: fold every Subrole_Categories value (tracker rows and session.json
review values) into the reduced vocabulary in ``backend/subroles.py``.

Offline: no Jev / LLM calls. Synonyms become their preferred label, labels that
say nothing about the role ("Software Development") are dropped, duplicates
collapse, and labels the vocabulary does not know are kept as written.

Usage (repo root, venv active, Excel closed)::

    python -m scripts.one_time.migrate_subroles --dry-run
    python -m scripts.one_time.migrate_subroles
    python -m scripts.one_time.migrate_subroles --folder <folder>
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.config import settings  # noqa: E402
from backend.excel.tracker import Tracker  # noqa: E402
from backend.llm.schema_builder import MAX_ROLE_CATEGORIES  # noqa: E402
from backend.logs import setup_logging  # noqa: E402
from backend.sessions.store import SessionStore  # noqa: E402
from backend.subroles import SUBROLE_CATEGORIES, normalize_subroles, split_subroles  # noqa: E402

COLUMN = "Subrole_Categories"
log = logging.getLogger("htp.migrate_subroles")


def remap(cell: object) -> str | None:
    """New cell value for an old one (None when nothing meaningful is left)."""
    labels = normalize_subroles(split_subroles(cell if isinstance(cell, str) else None), MAX_ROLE_CATEGORIES)
    return ", ".join(labels) or None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dry-run", action="store_true", help="Print the changes only; no Excel / session writes")
    p.add_argument("--folder", action="append", default=[], help="Only these folder names (repeatable)")
    args = p.parse_args(argv)

    cfg = settings()
    setup_logging(cfg, console_level=logging.INFO)
    store = SessionStore(cfg.applications_abs)
    tracker = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep)

    print(f"tracker: {cfg.tracker_abs}")
    print(f"applications: {cfg.applications_abs}")
    if args.dry_run:
        print("DRY RUN — no writes")
    else:
        tracker.check_writable()

    rows = {str(r.get("Folder") or ""): r for r in tracker.read_all() if r.get("Folder")}
    sessions = {s.folder: s for s in store.list_sessions()}
    folders = sorted(set(rows) | set(sessions))
    if args.folder:
        folders = [f for f in folders if f in set(args.folder)]

    changed = unchanged = errors = 0
    unknown: set[str] = set()
    known = {label.casefold() for label in SUBROLE_CATEGORIES}
    for folder in folders:
        row, session = rows.get(folder), sessions.get(folder)
        row_old = row.get(COLUMN) if row else None
        session_old = session.review.values.get(COLUMN) if session else None
        row_new, session_new = remap(row_old), remap(session_old)
        for value in (row_new, session_new):
            unknown.update(x for x in split_subroles(value) if x.casefold() not in known)

        row_change = row is not None and (row_old or None) != row_new
        session_change = session is not None and (session_old or None) != session_new
        if not (row_change or session_change):
            unchanged += 1
            continue
        changed += 1
        print(f"{folder}: {row_old if row else session_old!r} -> {(row_new if row else session_new)!r}")
        if args.dry_run:
            continue
        try:
            if row_change:
                tracker.write_row(folder, {COLUMN: row_new}, fill_only_empty=False, force_columns={COLUMN})
            if session_change:
                if session_new is None:
                    session.review.values.pop(COLUMN, None)
                else:
                    session.review.values[COLUMN] = session_new
                store.save(session)
        except Exception as exc:
            print(f"    write ERROR: {exc}")
            log.exception("subrole migration failed for %s", folder)
            errors += 1

    if unknown:
        print(f"kept labels outside the vocabulary: {sorted(unknown)}")
    print(f"done. changed{'_would' if args.dry_run else ''}={changed} unchanged={unchanged} errors={errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
