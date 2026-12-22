"""Read-only: does real Excel open the tracker without wanting to repair it?

openpyxl reads files that Excel rejects (a table whose column list does not match its
header row, for one), so passing tests do not answer this. Opens a temporary copy in a
hidden Excel of its own, recalculates it, and looks for repairs and formula errors. The
tracker itself is never opened, so it may be open in your own Excel window. Usage::

    npm run py -- -m scripts.maint.check_excel              # the tracker
    npm run py -- -m scripts.maint.check_excel some.xlsx
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from backend.config import settings

SCRIPT = Path(__file__).with_suffix(".ps1")
TIMEOUT_S = 90


def excel_installed() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Excel.Application\CLSID"))
        return True
    except OSError:
        return False


def check(path: Path) -> list[str] | None:
    """What Excel objects to (empty: nothing), or None when Excel is not installed."""
    if not excel_installed():
        return None
    with tempfile.TemporaryDirectory(prefix="htp_excel_", ignore_cleanup_errors=True) as tmp:
        copy, pid_file = Path(tmp) / f"copy{path.suffix}", Path(tmp) / "pid.txt"
        shutil.copyfile(path, copy)
        try:
            done = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), str(copy), str(pid_file)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            if pid_file.exists():  # the hidden Excel this check started, never another one
                subprocess.run(["taskkill", "/F", "/PID", pid_file.read_text(encoding="utf-8-sig").strip()], capture_output=True)
            return [f"Excel did not finish within {TIMEOUT_S} s (it may be waiting on a hidden dialog)."]
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])["problems"]
    except (IndexError, KeyError, json.JSONDecodeError):
        return [f"The check itself failed: {(done.stderr or done.stdout).strip()[-500:]}"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("workbook", type=Path, nargs="?", help="default: the tracker")
    path = ap.parse_args(argv).workbook or settings().tracker_abs
    problems = check(path)
    if problems is None:
        print("Not checked: Excel is not installed.")
        return 2
    if problems:
        print(f"Excel has trouble with {path.name}:", *problems, sep="\n  ")
        return 1
    print(f"Excel opens {path.name} cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
