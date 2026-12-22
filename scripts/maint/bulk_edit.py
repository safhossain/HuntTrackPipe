"""Run a script that changes many applications, safely: rehearse it on a copy, show
exactly what it changed, and fail on anything it was not expected to change.

Say what may change, then the script after ``--`` (a module or a file, with its own
arguments, ``--apply`` included). It needs no changes: it only has to find the data
through ``backend.config.settings()``, as every script here does. Usage (repo root)::

    npm run py -- -m scripts.maint.bulk_edit --allow Posted_Date -- <scratch>/fill_dates.py --apply
    npm run py -- -m scripts.maint.bulk_edit --allow Posted_Date --real -- <scratch>/fill_dates.py --apply

Without ``--real`` the real data is only read. With it, a clean rehearsal is followed by:
Excel and the app must be closed; one backup (tracker and every session.json) goes to
``.htp_backup/pre-<script>_<time>/``; the script runs on the real data; the result must
match the rehearsal. The rolling backups the run makes are removed again, so it cannot
push out the older ones.

  --allow COLUMN          tracker column (and its session.json copy) that may change, or be added
  --allow-session PATH    other session.json field, e.g. ``pay_bands`` or ``files``
  --allow-file PATTERN    file in the application folders, e.g. ``*.pdf``

Column side effects need allowing too: saving a row can set Outcome to Ghosted. The script
runs three times (rehearsal, a second rehearsal to see if repeating it is harmless, real),
so one that calls Jev or a model pays for each. The report holds personal data.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from fnmatch import fnmatch
from io import BytesIO
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter, range_boundaries

from backend.config import REPO_ROOT, Settings, settings
from backend.excel.tracker import BACKUP_DIR, FOLDER_COL, TABLE_NAME, Tracker
from backend.sessions.models import Session
from backend.sessions.store import LOCK_FILE, SESSION_FILE
from scripts.maint.check_excel import check as check_excel

API_PORT = 8010
# Every save touches these.
BOOKKEEPING = ("review.written_at", "review.pending_write")
STYLE = ("number_format", "font", "fill", "border", "alignment", "protection")


@dataclass(frozen=True)
class Change:
    kind: str  # "column" | "session" | "file" | "workbook"
    what: str  # column, session.json path, file path, or the part of the workbook
    where: str  # application folder (or cell, sheet)
    before: str
    after: str


@dataclass
class Snapshot:
    tracker: bytes
    sessions: dict[str, bytes]
    files: dict[str, tuple[int, int]]  # every other file in the application folders: size, modified


def snapshot(cfg: Settings) -> Snapshot:
    root, tracker = cfg.applications_abs, cfg.tracker_abs
    sessions, files = {}, {}
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if rel.parts[0].startswith((".", "~$")) or path == tracker or not path.is_file():
            continue  # .htp_backup, .htp_logs, Excel's own marker for an open workbook
        if len(rel.parts) == 2 and rel.name == SESSION_FILE:
            sessions[rel.parts[0]] = path.read_bytes()
        else:
            stat = path.stat()
            files[rel.as_posix()] = (stat.st_size, stat.st_mtime_ns)
    return Snapshot(tracker.read_bytes(), sessions, files)


# ------------------------------------------------------------------------ comparing


def _text(value: Any) -> str:
    return "-" if value is None else str(value)


def _flat(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _flat(item, f"{path}.{key}" if path else key)
    elif isinstance(value, list) and value:
        for i, item in enumerate(value):
            yield from _flat(item, f"{path}[{i}]")
    else:
        yield path, value


def _session_fields(raw: bytes) -> dict[str, Any]:
    """The session as the app reads it, plus keys it does not know. A save that only
    writes out a default the file did not have yet is therefore not a change."""
    data = json.loads(raw)
    known = Session.model_validate(data).model_dump(mode="json", by_alias=True)
    return {**dict(_flat(data)), **dict(_flat(known))}


def compare_sessions(before: dict[str, bytes], after: dict[str, bytes]) -> Iterator[Change]:
    for folder in sorted(set(before) | set(after)):
        old, new = before.get(folder), after.get(folder)
        if old == new:
            continue
        if old is None or new is None:
            yield Change("session", "(application)", folder, "-" if old is None else "present", "-" if new is None else "present")
            continue
        a, b = _session_fields(old), _session_fields(new)
        for path in sorted(set(a) | set(b)):
            if a.get(path) != b.get(path) and path not in BOOKKEEPING and not path.startswith("review.pending_write."):
                yield Change("session", path, folder, _text(a.get(path)), _text(b.get(path)))


def compare_files(before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]) -> Iterator[Change]:
    for path in sorted(set(before) | set(after)):
        if before.get(path) != after.get(path):
            state = "added" if path not in before else "removed" if path not in after else "rewritten"
            yield Change("file", path, path.split("/")[0], "-", state)


def _look(cell) -> dict[str, str]:
    link = cell.hyperlink
    return {
        "value": _text(cell.value),
        "link": _text(link and (link.target or link.location)),
        **{name: repr(getattr(cell, name)) for name in STYLE},
    }


def _validations(ws, first_col: int, last_col: int, row: int) -> dict[int, set[str]]:
    """Per column, the validations on a body row (their ranges may be split differently)."""
    out: dict[int, set[str]] = defaultdict(set)
    for dv in ws.data_validations.dataValidation:
        for area in dv.sqref.ranges:
            if area.min_row <= row <= area.max_row:
                for col in range(max(first_col, area.min_col), min(last_col, area.max_col) + 1):
                    out[col].add(f"{dv.type} {dv.operator} {dv.formula1} {dv.formula2}")
    return out


def _table_sheet(wb):
    return next((ws for ws in wb.worksheets if TABLE_NAME in ws.tables), None)


def compare_trackers(before: bytes, after: bytes) -> Iterator[Change]:
    a, b = load_workbook(BytesIO(before)), load_workbook(BytesIO(after))

    def part(what: str, old: Any, new: Any) -> Iterator[Change]:
        if old != new:
            yield Change("workbook", what, "", _text(old), _text(new))

    yield from part("sheets", [(s.title, s.sheet_state) for s in a.worksheets], [(s.title, s.sheet_state) for s in b.worksheets])
    yield from part("names", {k: v.attr_text for k, v in a.defined_names.items()}, {k: v.attr_text for k, v in b.defined_names.items()})
    old, new = _table_sheet(a), _table_sheet(b)
    if old is None or new is None:
        yield from part(f"table {TABLE_NAME}", old is not None, new is not None)
        return

    for ws in a.worksheets:
        if ws is old or ws.title not in b.sheetnames:
            continue
        other = b[ws.title]
        for row in range(1, max(ws.max_row, other.max_row) + 1):
            for col in range(1, max(ws.max_column, other.max_column) + 1):
                yield from part(f"{ws.title}!{get_column_letter(col)}{row}", ws.cell(row, col).value, other.cell(row, col).value)

    # The table: columns by name, so an added one does not look like a change to its neighbours.
    t0, t1 = old.tables[TABLE_NAME], new.tables[TABLE_NAME]
    c0, r0, c1, r1 = range_boundaries(t0.ref)
    d0, s0, d1, s1 = range_boundaries(t1.ref)
    cols0 = {str(old.cell(r0, c).value): c for c in range(c0, c1 + 1)}
    cols1 = {str(new.cell(s0, c).value): c for c in range(d0, d1 + 1)}
    kept = [name for name in cols0 if name in cols1]
    yield from part("table rows", f"{r0}-{r1}", f"{s0}-{s1}")
    yield from part("column order", kept, [name for name in cols1 if name in cols0])
    if t1.tableColumns:  # out of step with the header row, Excel offers to repair the file
        yield from part("table column list", list(cols1), [c.name for c in t1.tableColumns])
    yield from part("filter range", t1.ref if t0.autoFilter else None, t1.autoFilter.ref if t1.autoFilter else None)
    yield from part("frozen panes", old.freeze_panes, new.freeze_panes)
    rules = lambda ws: sorted((str(k.sqref), str([(r.type, r.formula, r.priority) for r in v])) for k, v in ws.conditional_formatting._cf_rules.items())  # noqa: E731
    yield from part("conditional formatting", rules(old), rules(new))
    formulas = lambda t: {c.name: c.calculatedColumnFormula.attr_text for c in t.tableColumns if c.calculatedColumnFormula}  # noqa: E731
    yield from part("calculated columns", formulas(t0), formulas(t1))

    checks0, checks1 = _validations(old, c0, c1, r0 + 1), _validations(new, d0, d1, s0 + 1)
    folder0, folder1 = cols0.get(FOLDER_COL), cols1.get(FOLDER_COL)
    for name in [*cols0, *(n for n in cols1 if n not in cols0)]:
        i, j = cols0.get(name), cols1.get(name)
        if i is None or j is None:
            yield Change("column", name, "(column)", "-" if i is None else "present", "-" if j is None else "present")
        elif checks0[i] != checks1[j]:
            yield Change("column", name, "(dropdown)", _text(sorted(checks0[i])), _text(sorted(checks1[j])))
        for offset in range(1, max(r1 - r0, s1 - s0) + 1):
            x = _look(old.cell(r0 + offset, i)) if i and r0 + offset <= r1 else {}
            y = _look(new.cell(s0 + offset, j)) if j and s0 + offset <= s1 else {}
            if x == y:
                continue
            label = _text((folder1 and new.cell(s0 + offset, folder1).value) or (folder0 and old.cell(r0 + offset, folder0).value))
            for key in y.keys() | x.keys():
                was, now = x.get(key, "-"), y.get(key, "-")
                if was != now and (key == "value" or (x and y)):  # a new cell's style is not news
                    yield Change("column", name, f"{label}{'' if key == 'value' else f' ({key})'}", was, now)


def compare(before: Snapshot, after: Snapshot) -> list[Change]:
    changes = list(compare_trackers(before.tracker, after.tracker)) if before.tracker != after.tracker else []
    return [*changes, *compare_sessions(before.sessions, after.sessions), *compare_files(before.files, after.files)]


# ------------------------------------------------------------------------ reporting


@dataclass
class Allowed:
    columns: set[str]
    session: set[str]
    files: set[str]

    def covers(self, c: Change) -> bool:
        if c.kind == "column":
            return c.what in self.columns
        if c.kind == "session":
            paths = {f"review.values.{name}" for name in self.columns} | self.session
            return any(c.what == p or c.what.startswith((f"{p}.", f"{p}[")) for p in paths)
        if c.kind == "file":
            return any(fnmatch(c.what, p) or fnmatch(c.what.rsplit("/", 1)[-1], p) for p in self.files)
        return False


def report(changes: list[Change], allowed: Allowed, examples: int = 5) -> list[Change]:
    """Print the changes, grouped; returns the unexpected ones."""
    groups: dict[tuple[bool, str, str], list[Change]] = defaultdict(list)
    for c in changes:
        what = "files" if c.kind == "file" else re.sub(r"\[\d+\]", "[]", c.what)
        groups[(allowed.covers(c), c.kind, what)].append(c)
    for (ok, kind, what), items in sorted(groups.items(), key=lambda g: not g[0][0]):
        print(f"  {'expected  ' if ok else 'UNEXPECTED'}  {kind} {what}: {len(items)}")
        for c in items[: 0 if ok else examples]:
            print(f"      {(c.where + ' ' + c.what) if kind == 'file' else c.where}: {c.before[:80]} -> {c.after[:80]}")
        if not ok and len(items) > examples:
            print(f"      ... and {len(items) - examples} more")
    return [c for c in changes if not allowed.covers(c)]


# ------------------------------------------------------------------------ running


def write_config(path: Path, cfg: Settings, applications: Path, tracker: Path) -> None:
    data = cfg.model_dump(mode="json")
    data.update(
        applications_dir=str(applications), tracker_path=str(tracker),
        candidate_context_path=str(cfg.candidate_context_abs),
        backups_keep=1_000_000,  # the run must not push out older backups
    )
    path.write_text(json.dumps(data), encoding="utf-8")


def run_script(command: list[str], config: Path, *, quiet: bool = False, copy: bool = True) -> int:
    env = {**os.environ, "HTP_CONFIG": str(config), "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": os.pathsep.join(filter(None, [str(REPO_ROOT), os.environ.get("PYTHONPATH")]))}
    if copy:
        env["HTP_NO_RECYCLE"] = "1"  # deleted copies do not belong in the Recycle Bin
    sys.stdout.flush()
    done = subprocess.run([sys.executable, *command], cwd=REPO_ROOT, env=env, capture_output=quiet, text=quiet, encoding="utf-8" if quiet else None)
    if quiet and done.returncode:
        print(done.stdout + done.stderr)
    return done.returncode


def app_running() -> bool:
    try:
        with socket.create_connection(("localhost", API_PORT), timeout=0.5):
            return True
    except OSError:
        return False


def rolling_backups(cfg: Settings) -> set[Path]:
    tracker = cfg.tracker_abs
    return set((tracker.parent / BACKUP_DIR).glob(f"{tracker.stem}.*{tracker.suffix}"))


def rehearse(cfg: Settings, command: list[str], before: Snapshot, work: Path) -> tuple[list[Change] | None, Path]:
    """Run the script on a copy in ``work``. Returns its changes (None: it failed) and the copied tracker."""
    root = work / "Applications"
    shutil.copytree(cfg.applications_abs, root, ignore=shutil.ignore_patterns(BACKUP_DIR, ".htp_logs", ".htp_cache", LOCK_FILE, "~$*"))
    inside = cfg.tracker_abs.is_relative_to(cfg.applications_abs)
    tracker = root / cfg.tracker_abs.relative_to(cfg.applications_abs) if inside else work / cfg.tracker_abs.name
    if not inside:
        shutil.copy2(cfg.tracker_abs, tracker)
    config = work / "htp.config.json"
    write_config(config, cfg, root, tracker)
    copied = Settings.model_validate_json(config.read_text(encoding="utf-8"))
    if code := run_script(command, config):
        print(f"\nThe script failed on the copy (exit {code}). The real data was not touched.")
        return None, tracker
    first = snapshot(copied)
    if run_script(command, config, quiet=True):
        print("\nNote: running it a second time fails (output above).")
    elif again := compare(first, snapshot(copied)):
        print(f"\nNote: running it a second time makes {len(again)} more change(s), so run it only once.")
    return compare(before, first), tracker


def back_up(cfg: Settings, before: Snapshot, name: str) -> Path:
    folder = cfg.tracker_abs.parent / BACKUP_DIR / f"pre-{name}_{datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True)
    (folder / cfg.tracker_abs.name).write_bytes(before.tracker)
    for app, raw in before.sessions.items():
        (folder / "sessions" / app).mkdir(parents=True)
        (folder / "sessions" / app / SESSION_FILE).write_bytes(raw)
    return folder


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    split = argv.index("--") if "--" in argv else len(argv)
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        usage="bulk_edit [--allow COLUMN]... [--allow-session PATH]... [--allow-file PATTERN]... [--real] -- SCRIPT [ARGS]...")
    ap.add_argument("--allow", action="append", default=[], metavar="COLUMN", help=argparse.SUPPRESS)
    ap.add_argument("--allow-session", action="append", default=[], metavar="PATH", help=argparse.SUPPRESS)
    ap.add_argument("--allow-file", action="append", default=[], metavar="PATTERN", help=argparse.SUPPRESS)
    ap.add_argument("--real", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv[:split])
    command = argv[split + 1:]
    if not command:
        ap.error("name the script after --")
    allowed = Allowed(set(args.allow), set(args.allow_session), set(args.allow_file))
    cfg = settings()

    if args.real:
        Tracker(cfg.tracker_abs).check_writable()  # raises when Excel has it open
        if app_running():
            print(f"The app is running (port {API_PORT}): its own saves would be mixed in. Stop `npm run dev` first.")
            return 1

    before = snapshot(cfg)
    print(f"Rehearsing on a copy of {len(before.sessions)} application(s):\n")
    with tempfile.TemporaryDirectory(prefix="htp_bulk_", ignore_cleanup_errors=True) as tmp:
        planned, copied_tracker = rehearse(cfg, command, before, Path(tmp))
        if snapshot(cfg) != before:
            print("\nSTOP: the real data changed during the rehearsal. Either the app or Excel saved something, or the "
                  "script does not find its data through backend.config.settings().")
            return 1
        if planned is None:
            return 1
        print(f"\nChanges ({len(planned)}):" if planned else "\nIt changed nothing. (Does the script need --apply?)")
        unexpected = report(planned, allowed)
        problems = check_excel(copied_tracker) if any(c.kind in ("column", "workbook") for c in planned) else []
        if problems:  # only what the script caused
            known = check_excel(cfg.tracker_abs) or []
            problems = [p for p in problems if p not in known]
        if problems is None:
            print("Not checked in Excel: it is not installed.")
        elif problems:
            print("Excel has trouble with the changed tracker:", *problems, sep="\n  ")
        if unexpected or problems:
            print("\nFAILED. The real data was not touched.")
            return 1
        if not planned:
            return 0
        if not args.real:
            print("\nRehearsal passed; the real data was not touched. Add --real (before --) to do it.")
            return 0

    if snapshot(cfg) != before:
        print("\nSTOP: the real data changed since the rehearsal. Run this again.")
        return 1
    script = command[1].rsplit(".", 1)[-1] if command[0] == "-m" and len(command) > 1 else Path(command[0]).stem
    rolling = rolling_backups(cfg)
    backup = back_up(cfg, before, script)
    print(f"\nBackup: {backup}\nRunning on the real data.")
    with tempfile.TemporaryDirectory(prefix="htp_bulk_") as tmp:
        config = Path(tmp) / "htp.config.json"
        write_config(config, cfg, cfg.applications_abs, cfg.tracker_abs)
        code = run_script(command, config, quiet=True, copy=False)
    done = compare(before, snapshot(cfg))
    # File times differ from run to run; what happened to each file does not.
    if code or set(done) != set(planned):
        missing, extra = set(planned) - set(done), set(done) - set(planned)
        print(f"FAILED on the real data (exit {code}): {len(missing)} rehearsed change(s) missing, {len(extra)} not rehearsed.")
        report(sorted(extra, key=str), Allowed(set(), set(), set()))
        print(f"The tracker and session.json files from before the run are in {backup}")
        return 1
    for path in rolling_backups(cfg) - rolling:
        path.unlink()
    print(f"Done: the same {len(done)} change(s) as in the rehearsal, and nothing else.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
