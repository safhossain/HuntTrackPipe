"""Blinded text-ablation eval: build isolated replicates, run headless Claude Code in each.

    python evals/text_ablation/run_eval.py build          # make every replicate repo
    python evals/text_ablation/run_eval.py run [--jobs 3] # run the agents (resumable)
    python evals/text_ablation/run_eval.py clean          # remove replicate dirs safely

Each replicate is a fresh `git init` repo with ONE commit (no history to leak the
other conditions' text), in a directory named by an opaque id. The mapping from id
to (condition, task, replicate) lives only in results/mapping.json.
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
RESULTS = HERE / "results"
CLAUDE = os.environ.get(
    "CLAUDE_EXE", str(Path(os.environ["APPDATA"]) / "Claude/claude-code/2.1.345/a93061786b48/claude.exe")
)
# The Python the replicates use: this interpreter (run the eval with the project venv).
PYTHON = Path(sys.executable).as_posix()
AGENT_MODEL = "claude-opus-5-5"
CONDITIONS = ("A", "B", "C")
TASKS = ("t1_bulk_status", "t2_tags")
REPLICATES = 3
SEED = 20261214
TIMEOUT_S = 45 * 60
LIMIT_TEXT = "hit your 5-hour limit"
LIMIT_HIT = threading.Event()

# Text under test: removed from the shared base, then each condition adds its own.
TEXT_UNDER_TEST = ("CLAUDE.md", "docs/DESIGN.md", "prompt.txt", ".cursor/rules/")


def _is_text_under_test(rel: str) -> bool:
    return any(rel == t or (t.endswith("/") and rel.startswith(t)) for t in TEXT_UNDER_TEST)


def base_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True,
                         text=True, check=True).stdout.splitlines()
    return [f for f in out if not f.startswith("evals/") and not _is_text_under_test(f) and (REPO / f).is_file()]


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
    cond_dir = HERE / "conditions" / condition
    for path in cond_dir.rglob("*"):
        if path.is_file():
            rel = path.relative_to(cond_dir)
            (dst / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst / rel)
            if path.name == "CLAUDE.md":  # the texts carry {{PYTHON}} so this machine's path stays out of git
                text = (dst / rel).read_text(encoding="utf-8").replace("{{PYTHON}}", PYTHON)
                (dst / rel).write_text(text, encoding="utf-8")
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
    sizes = {c: sum(p.stat().st_size for p in (HERE / "conditions" / c).rglob("*") if p.is_file()) for c in CONDITIONS}
    (RESULTS / "condition_sizes.json").write_text(json.dumps(sizes, indent=2), encoding="utf-8")


def clean_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "AI_AGENT"))}
    env.pop("HTP_CONFIG", None)
    return env


def run_one(run_id: str, task: str) -> dict:
    out = RESULTS / "transcripts" / f"{run_id}.jsonl"
    if out.exists() and '"type":"result"' in out.read_text(encoding="utf-8", errors="replace"):
        save_diff(run_id)
        return {"run_id": run_id, "skipped": True}
    if LIMIT_HIT.is_set():
        return {"run_id": run_id, "skipped": "usage limit"}
    out.parent.mkdir(parents=True, exist_ok=True)
    prompt = (HERE / "tasks" / f"{task}.md").read_text(encoding="utf-8")
    cmd = [
        CLAUDE, "-p", "--model", AGENT_MODEL, "--output-format", "stream-json", "--verbose",
        "--permission-mode", "acceptEdits",
        "--allowedTools", "Bash", "Read", "Edit", "Write", "Glob", "Grep",
        "--disallowedTools", "WebFetch", "WebSearch", "Bash(git commit:*)", "Bash(git push:*)",
        "--strict-mcp-config", "--no-session-persistence", "--max-turns", "200",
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
