"""Blinded text-ablation eval: build isolated replicates, run headless Claude Code in each.

    python evals/text_ablation/run_eval.py build          # make every replicate repo
    python evals/text_ablation/run_eval.py run [--jobs 3] # run the agents (resumable)
    python evals/text_ablation/run_eval.py clean          # remove replicate dirs safely

Each replicate is a fresh `git init` repo with ONE commit (no history to leak the
other conditions' text), in a directory named by an opaque id. The mapping from id
to (condition, task, replicate) lives only in results/mapping.json
of the round's folder (ROUND), next to its conditions, tasks, probes and PREREGISTRATION.md.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
WORK = Path(os.environ.get("HTP_ABLATION_DIR", Path(os.environ["LOCALAPPDATA"]) / "Temp" / "htp_ablation"))
ROUND = HERE / "2026-12-21"  # this round's conditions, tasks, probes, results and PREREGISTRATION.md
RESULTS = ROUND / "results"
CLAUDE = os.environ.get(
    "CLAUDE_EXE", str(Path(os.environ["APPDATA"]) / "Claude/claude-code/2.1.354/3c0bcad9fa80/claude.exe")
)
# The Python the replicates use: this interpreter (run the eval with the project venv).
PYTHON = Path(sys.executable).as_posix()
AGENT_MODEL = "claude-opus-5-6"
AGENT_EFFORT = "high"
CONDITIONS = ("A", "B", "C")
TASKS = ("t1_interview_date", "t2_applied_through")
REPLICATES = 3
SEED = 20261221
TIMEOUT_S = 45 * 60
LIMIT_TEXT = "hit your 5-hour limit"
LIMIT_HIT = threading.Event()
PAUSE_ABOVE = 0.75  # start no new run above this share of the 5-hour limit; wait for its reset

# Text under test: CLAUDE.md, and README's sections for developers (from DEV_START up to DEV_END).
# Conditions store them as *.txt, so no agent working in this repo picks them up as instructions.
TEXT_UNDER_TEST = ("CLAUDE.md",)
DEV_START, DEV_END = "### Maintenance scripts\n", "## What it creates\n"


def readme_for(condition: str) -> str:
    text = (REPO / "README.md").read_text(encoding="utf-8")
    start = text.index(DEV_START) if DEV_START in text else text.index(DEV_END)
    return text[:start] + (ROUND / "conditions" / condition / "README.dev.txt").read_text(encoding="utf-8") + text[text.index(DEV_END):]


def base_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True,
                         text=True, check=True).stdout.splitlines()
    return [f for f in out if not f.startswith("evals/text_ablation/") and f not in TEXT_UNDER_TEST and (REPO / f).is_file()]


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", check=True).stdout


def link_node_modules(dst_repo: Path) -> None:
    """frontend/node_modules as a real dir of junctions, so .tmp / .vite caches stay per replicate."""
    src = REPO / "frontend" / "node_modules"
    dst = dst_repo / "frontend" / "node_modules"
    dst.mkdir(parents=True, exist_ok=True)
    for entry in src.iterdir():
        if entry.name in (".tmp", ".vite", ".cache"):
            continue
        if entry.is_dir():
            subprocess.run(["cmd", "/c", "mklink", "/J", str(dst / entry.name), str(entry)], check=True,
                           capture_output=True)
        else:
            shutil.copy2(entry, dst / entry.name)


def build_one(run_id: str, condition: str) -> Path:
    dst = WORK / run_id
    if dst.exists():
        raise SystemExit(f"{dst} exists; run clean first")
    for rel in base_files():
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, dst / rel)
    (dst / "README.md").write_text(readme_for(condition), encoding="utf-8")
    shutil.copy2(ROUND / "conditions" / condition / "CLAUDE.md.txt", dst / "CLAUDE.md")
    git(dst, "init", "-q", "-b", "main")
    git(dst, "add", "-A")
    git(dst, "-c", "user.name=eval", "-c", "user.email=eval@example.invalid", "commit", "-q", "-m", "baseline")
    link_node_modules(dst)
    (dst / ".python-path").write_text(PYTHON + "\n", encoding="utf-8")  # gitignored; npm scripts read it
    return dst


def cmd_build() -> None:
    RESULTS.mkdir(exist_ok=True)
    rng = random.Random(SEED)
    runs = [(c, t, r) for t in TASKS for c in CONDITIONS for r in range(1, REPLICATES + 1)]
    rng.shuffle(runs)
    mapping = {}
    for c, t, r in runs:
        run_id = uuid.UUID(int=rng.getrandbits(128)).hex[:10]
        build_one(run_id, c)
        mapping[run_id] = {"condition": c, "task": t, "replicate": r}
        print("built", run_id)
    (RESULTS / "mapping.json").write_text(json.dumps(mapping, indent=2), encoding="utf-8")
    # The text each condition carried, for the report.
    sizes = {c: sum(p.stat().st_size for p in (ROUND / "conditions" / c).iterdir()) for c in CONDITIONS}
    (RESULTS / "condition_sizes.json").write_text(json.dumps(sizes, indent=2), encoding="utf-8")


def clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "AI_AGENT"))}
    env.pop("HTP_CONFIG", None)
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    return env


def wait_for_quota(transcript: Path) -> None:
    """The 5-hour limit is shared with the user's own sessions: leave them some of it."""
    share, reset = 0.0, 0.0
    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        if '"rate_limit_event"' in line and "five_hour" in line:
            info = json.loads(line)["rate_limit_info"]
            window = info.get("unifiedWindows", {}).get("five_hour", info)
            share, reset = float(window.get("utilization") or 0), float(window.get("resetsAt") or 0)
    if share > PAUSE_ABOVE and reset > time.time():
        print(f"5-hour limit at {share:.0%}: waiting until it resets", flush=True)
        time.sleep(reset - time.time() + 60)


def run_one(run_id: str, task: str) -> dict:
    out = RESULTS / "transcripts" / f"{run_id}.jsonl"
    if out.exists() and '"type":"result"' in out.read_text(encoding="utf-8", errors="replace"):
        save_diff(run_id)
        return {"run_id": run_id, "skipped": True}
    if LIMIT_HIT.is_set():
        return {"run_id": run_id, "skipped": "usage limit"}
    if out.exists():  # a run that was cut off: start it again from the clean commit
        git(WORK / run_id, "reset", "-q", "--hard")
        git(WORK / run_id, "clean", "-fdq")
    out.parent.mkdir(parents=True, exist_ok=True)
    prompt = (ROUND / "tasks" / f"{task}.md").read_text(encoding="utf-8")
    cmd = [
        CLAUDE, "-p", "--model", AGENT_MODEL, "--effort", AGENT_EFFORT, "--output-format", "stream-json", "--verbose",
        "--permission-mode", "acceptEdits",
        "--allowedTools", "Bash", "Read", "Edit", "Write", "Glob", "Grep",
        "--disallowedTools", "WebFetch", "WebSearch", "Bash(git commit:*)", "Bash(git push:*)",
        "--strict-mcp-config", "--no-session-persistence", "--max-turns", "200",
        "--setting-sources", "project,local",  # not the user's own skills, plugins and settings
    ]
    t0 = time.time()
    with out.open("w", encoding="utf-8") as fh:
        try:
            proc = subprocess.run(cmd, cwd=WORK / run_id, input=prompt, stdout=fh, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", env=clean_env(), timeout=TIMEOUT_S)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    if LIMIT_TEXT in out.read_text(encoding="utf-8", errors="replace"):
        # A usage-limit stop is not a result: set the transcript aside, stop starting new runs.
        LIMIT_HIT.set()
        out.replace(out.with_suffix(".limit"))
        git(WORK / run_id, "reset", "-q", "--hard")
        git(WORK / run_id, "clean", "-fdq")
        return {"run_id": run_id, "limit": True}
    save_diff(run_id)
    wait_for_quota(out)
    return {"run_id": run_id, "exit": code, "seconds": round(time.time() - t0)}


def save_diff(run_id: str) -> None:
    diff_dir = RESULTS / "diffs"
    diff_dir.mkdir(exist_ok=True)
    git(WORK / run_id, "add", "-A")
    (diff_dir / f"{run_id}.diff").write_text(git(WORK / run_id, "diff", "--cached", "HEAD"), encoding="utf-8")


def safe_run_one(run_id: str, task: str) -> dict:
    """One failing run must not cancel the queue (pool.map cancels pending futures on an exception)."""
    try:
        return run_one(run_id, task)
    except Exception as exc:  # noqa: BLE001
        return {"run_id": run_id, "error": repr(exc)[:300]}


def cmd_run(jobs: int) -> None:
    mapping = json.loads((RESULTS / "mapping.json").read_text(encoding="utf-8"))
    log = RESULTS / "runs.jsonl"
    with ThreadPoolExecutor(jobs) as pool:
        for result in pool.map(lambda item: safe_run_one(item[0], item[1]["task"]), mapping.items()):
            print(json.dumps(result), flush=True)
            with log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(result) + "\n")


def _force_remove(func, path, _exc):  # git objects are read-only on Windows
    os.chmod(path, 0o666)
    func(path)


def cmd_clean() -> None:
    if not WORK.exists():
        return
    for rep in WORK.iterdir():
        nm = rep / "frontend" / "node_modules"
        if nm.exists():
            for entry in nm.iterdir():  # remove the junctions themselves, never their targets
                if entry.is_junction():
                    os.rmdir(entry)
        shutil.rmtree(rep, onexc=_force_remove)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("build", "run", "clean"))
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    {"build": cmd_build, "run": lambda: cmd_run(a.jobs), "clean": cmd_clean}[a.command]()
    sys.exit(0)
