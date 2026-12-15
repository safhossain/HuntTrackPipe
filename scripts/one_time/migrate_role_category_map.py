"""One-time: set Role_Category from a reviewed {folder: category} JSON map
(used when the 21-category list added Talent Pool, Solutions / Customer
Engineering and Enterprise Platforms / Low-code).

Offline: no Jev / LLM calls. Syncs the list DVs first so the new categories are
valid, then force-writes each mapped row and its session.json review value.
Folders missing from the map are left alone. The map is kept outside the repo
because it names real applications.

Usage (repo root, venv active, Excel closed)::

    python -m scripts.one_time.migrate_role_category_map --map role_map.json --dry-run
    python -m scripts.one_time.migrate_role_category_map --map role_map.json
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.columns import list_validation_options  # noqa: E402
from backend.config import settings  # noqa: E402
from backend.excel.tracker import Tracker  # noqa: E402
from backend.jev.questions import ROLE_CATEGORY_VALUES  # noqa: E402
from backend.logs import setup_logging  # noqa: E402
from backend.sessions.store import SessionStore  # noqa: E402

COLUMN = "Role_Category"
log = logging.getLogger("htp.migrate_role_category_map")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--map", required=True, type=Path, help="JSON file: {folder: Role_Category value}")
    p.add_argument("--dry-run", action="store_true", help="Print the changes only; no Excel / session writes")
    args = p.parse_args(argv)

    mapping: dict[str, str] = json.loads(args.map.read_text(encoding="utf-8"))
    allowed = set(ROLE_CATEGORY_VALUES.values())
    bad = {f: v for f, v in mapping.items() if v not in allowed}
    if bad:
        print(f"not a Role_Category value: {bad}")
        return 1

    cfg = settings()
    setup_logging(cfg, console_level=logging.INFO)
    store = SessionStore(cfg.applications_abs)
    tracker = Tracker(cfg.tracker_abs, backups_keep=cfg.backups_keep)
    print(f"tracker: {cfg.tracker_abs}")
    if args.dry_run:
        print("DRY RUN — no writes")
    else:
        tracker.check_writable()
        print(f"synced list DVs: {tracker.sync_list_validations(list_validation_options(cfg))}")

    rows = {str(r.get("Folder")): r for r in tracker.read_all() if r.get("Folder")}
    changed = unchanged = errors = 0
    for folder, role in sorted(mapping.items()):
        if folder not in rows:
            print(f"{folder}: no tracker row — skip")
            errors += 1
            continue
        old = rows[folder].get(COLUMN)
        session = store.load(folder) if store.folder_path(folder).is_dir() else None
        if old == role and (session is None or session.review.values.get(COLUMN) == role):
            unchanged += 1
            continue
        changed += 1
        print(f"{folder}: {old!r} -> {role!r}")
        if args.dry_run:
            continue
        try:
            tracker.write_row(folder, {COLUMN: role}, fill_only_empty=False, force_columns={COLUMN})
            if session is not None:
                session.review.values[COLUMN] = role
                store.save(session)
        except Exception as exc:
            print(f"    write ERROR: {exc}")
            log.exception("role category write failed for %s", folder)
            errors += 1

    print(f"done. changed{'_would' if args.dry_run else ''}={changed} unchanged={unchanged} errors={errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
