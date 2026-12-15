"""Delete the uploaded files (Files tab inputs) of every application with a given Outcome.

Kept: final files, the combined PDF, files in the folder that the app does not
list (untracked), session.json, posting.txt, answers.md. Deleted inputs go to
the Recycle Bin, one application at a time, each under the session lock, so a
running app (``npm run dev``) cannot overwrite the change or be overwritten.

Previews by default; nothing changes without ``--apply``. Reads Outcome from the
tracker (Excel may stay open: nothing is written to it).

Usage (repo root)::

    npm run py -- -m scripts.maint.purge_inputs --outcome Ghosted
    npm run py -- -m scripts.maint.purge_inputs --outcome Ghosted --outcome Rejected --apply
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass, field

from backend.config import Settings, settings
from backend.excel.tracker import Tracker
from backend.files.manager import FileManager
from backend.logs import setup_logging
from backend.sessions.models import Session
from backend.sessions.store import SessionStore


@dataclass
class Purge:
    folder: str
    inputs: list[str]
    finals: list[str]
    combined: str | None
    untracked: list[str] = field(default_factory=list)


def plan(cfg: Settings, outcomes: set[str]) -> list[Purge]:
    """Applications whose tracker Outcome is in ``outcomes`` and that still have inputs."""
    store = SessionStore(cfg.applications_abs)
    fm = FileManager(cfg)
    rows = {r.get("Folder"): r for r in Tracker(cfg.tracker_abs).read_all()}
    out: list[Purge] = []
    for s in store.list_sessions():
        if (rows.get(s.folder) or {}).get("Outcome") not in outcomes or not s.files.inputs:
            continue
        out.append(Purge(
            folder=s.folder,
            inputs=[i.file for i in s.files.inputs],
            finals=[f.file for f in s.files.finals],
            combined=s.files.combined.file if s.files.combined else None,
            untracked=fm.untracked(s),
        ))
    return out


def apply(cfg: Settings, purge: Purge) -> list[str]:
    """Remove every input of one application. Returns the files removed."""
    store = SessionStore(cfg.applications_abs)
    fm = FileManager(cfg)
    removed: list[str] = []

    def drop_inputs(s: Session) -> None:
        # Last first, so the surviving inputs are never renamed mid-loop.
        while s.files.inputs:
            removed.append(s.files.inputs[-1].file)
            fm.remove_input(s, len(s.files.inputs) - 1)

    store.update(purge.folder, drop_inputs)  # load, delete, save under the session lock
    return removed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--outcome", action="append", required=True, help="tracker Outcome, e.g. Ghosted (repeatable)")
    ap.add_argument("--apply", action="store_true", help="delete (to the Recycle Bin); without it, only preview")
    args = ap.parse_args(argv)

    cfg = settings()
    setup_logging(cfg, console_level=logging.WARNING)
    todo = plan(cfg, set(args.outcome))
    verb = "Deleting" if args.apply else "Would delete"
    total = 0
    for p in todo:
        kept = len(p.finals) + bool(p.combined) + len(p.untracked)
        print(f"{p.folder}: {verb.lower()} {len(p.inputs)} input(s), keeping {kept} file(s)")
        if args.apply:
            total += len(apply(cfg, p))
        else:
            total += len(p.inputs)
    print(f"{verb} {total} input file(s) across {len(todo)} application(s) with Outcome {', '.join(args.outcome)}.")
    if not args.apply and todo:
        print("Preview only. Re-run with --apply to delete them (to the Recycle Bin).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
