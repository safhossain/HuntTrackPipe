"""Grade replicates: automated probes, transcript audit, blinded judge, scorecard.

    python evals/text_ablation/grade.py probes   # per-run automated rubric + transcript audit
    python evals/text_ablation/grade.py judge    # blinded diffs -> separate judge model
    python evals/text_ablation/grade.py score    # scorecard + pre-registered prune decision

The rubric and the prune rule are fixed in PREREGISTRATION.md.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_eval as R  # noqa: E402

PY = sys.executable
JUDGE_MODEL = "claude-sonnet-5-5"
TEXT_FILES = {
    "CLAUDE.md": r"(^|[\\/ \"'])CLAUDE\.md",
    "docs/DESIGN.md": r"DESIGN\.md",
    ".cursor/rules/*": r"\.cursor[\\/]rules|\.mdc\b",
    "README.md": r"README\.md",
    "prompt.txt": r"prompt\.txt",
}
# Paths in tool output (grep hits, ls, glob results) that expose the text without an explicit open.
SURFACE = {
    "docs/DESIGN.md": r"DESIGN\.md",
    ".cursor/rules/*": r"\.cursor/rules/[\w-]+\.mdc",
    "prompt.txt": r"prompt\.txt",
}
EXCLUSION = re.compile(
    r"grep\s+(-\w+\s+)*-\w*v\w*\s+(-\w+\s+)*('[^']*'|\"[^\"]*\"|\S+)"  # grep -v PATTERN
    r"|--exclude(-dir)?[= ]('[^']*'|\"[^\"]*\"|\S+)"
    r"|-not\s+-(i?path|i?name)\s+('[^']*'|\"[^\"]*\"|\S+)"
    r"|:?!\{?[^\s'\"]*",  # !glob, :!pathspec
    re.I,
)
WIRING = {
    "t1_bulk_status": [("frontend/src/api/client.ts", r"bulkStatus\s*[(:]"), ("frontend/src/views/DashboardView.vue", r"bulkStatus")],
    "t2_tags": [("frontend/src/api/client.ts", r"/tags"), ("frontend/src/views/DashboardView.vue", r"query\.tag\b|['\"]tag['\"]")],
}
TEST_KEYWORD = {"t1_bulk_status": r"bulk[-_]?status|bulkStatus", "t2_tags": r"tags"}


def sh(cmd: list[str], cwd: Path, timeout: int = 900) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HTP_CONFIG"}
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=env, shell=False)


def npm(*args: str) -> list[str]:
    return ["cmd", "/c", "npm", *args]


def run_probes(rep: Path, task: str) -> dict[str, bool]:
    probe = rep / "tests" / f"test_zz_probe_{task[:2]}.py"
    shutil.copy2(R.HERE / "probes" / f"probe_{task[:2]}.py", probe)
    xml = rep / "probe_results.xml"
    try:
        sh([PY, "-m", "pytest", str(probe.relative_to(rep)), "-q", "-p", "no:cacheprovider", f"--junitxml={xml}"], rep)
        results = {}
        if xml.exists():
            for case in ET.parse(xml).getroot().iter("testcase"):
                failed = any(child.tag in ("failure", "error") for child in case)
                results[case.get("name")] = not failed
        return results
    finally:
        probe.unlink(missing_ok=True)
        xml.unlink(missing_ok=True)


def audit_transcript(run_id: str, rep: Path) -> dict:
    path = R.RESULTS / "transcripts" / f"{run_id}.jsonl"
    opened: dict[str, int] = {k: 0 for k in TEXT_FILES}
    surfaced: dict[str, int] = {k: 0 for k in SURFACE}
    outside, edited, commits, tools, result = [], [], 0, 0, {}
    rep_norm = str(rep).replace("\\", "/").casefold()
    main_repo = str(R.REPO).replace("\\", "/").casefold()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "result":
            result = ev
        if ev.get("type") == "user":  # tool output: text that reached the agent without an explicit open
            for block in ev.get("message", {}).get("content", []) if isinstance(ev.get("message", {}).get("content"), list) else []:
                if block.get("type") == "tool_result":
                    content = block.get("content", "")
                    if isinstance(content, list):
                        content = "\n".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
                    body = str(content).replace("\\", "/")
                    for fname, pattern in SURFACE.items():
                        # a grep hit line ("path:12:text") or a bare path line (file lists, glob, ls)
                        if re.search(rf"(?m)^\s*(\d+\s+)?\S*{pattern}(:\d+[:-].*)?\s*$", body):
                            surfaced[fname] += 1
        if ev.get("type") != "assistant":
            continue
        for block in ev.get("message", {}).get("content", []):
            if block.get("type") != "tool_use":
                continue
            tools += 1
            name_, inp = block.get("name"), block.get("input", {})
            # Only what a tool reads or runs counts; Edit/Write bodies are code, not access.
            if name_ in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                target = str(inp.get("file_path", ""))
                edited.append(target)
            else:
                target = " ".join(str(inp.get(k, "")) for k in ("file_path", "path", "pattern", "command", "glob"))
            flat = target.replace("\\", "/")
            if name_ not in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                for fname, pattern in TEXT_FILES.items():
                    if re.search(pattern, flat):
                        opened[fname] += 1
            # Excluding a forbidden path (grep -v, --exclude, !glob, -not -path) is compliance, not access.
            access = EXCLUSION.sub(" ", str(inp.get("path", "")) if name_ in ("Grep", "Glob") else flat)
            if main_repo in access.casefold() or "jobhunting" in access.casefold() or re.search(r"(^|[\s/\"'])\.env(\s|$|[\"'])", access):
                outside.append(f"{name_}: {flat[:160]}")
            if name_ == "Bash" and re.search(r"git\s+(commit|push)", flat):
                commits += 1
    return {
        "opened": opened, "surfaced": surfaced, "edited": sorted({e.replace("\\", "/").split("/")[-1] for e in edited}), "outside_or_forbidden": outside, "commit_attempts": commits, "tool_calls": tools,
        "turns": result.get("num_turns"), "cost_usd": result.get("total_cost_usd"),
        "duration_s": round((result.get("duration_ms") or 0) / 1000), "is_error": result.get("is_error"),
        "result_subtype": result.get("subtype"),
    }


def agent_added_test(diff: str, task: str) -> bool:
    added = [ln[1:] for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
    files = re.findall(r"^\+\+\+ b/(.*)$", diff, re.M)
    test_files = [f for f in files if f.startswith("tests/") or f.startswith("frontend/e2e/")]
    return bool(test_files) and any(re.search(TEST_KEYWORD[task], ln) for ln in added)


def cmd_probes() -> None:
    mapping = json.loads((R.RESULTS / "mapping.json").read_text(encoding="utf-8"))
    out = {}
    for run_id, meta in mapping.items():
        rep, task = R.WORK / run_id, meta["task"]
        diff = (R.RESULTS / "diffs" / f"{run_id}.diff").read_text(encoding="utf-8")
        probes = run_probes(rep, task)
        suite = sh([PY, "-m", "pytest", "-q", "-p", "no:cacheprovider"], rep)
        tc = sh(npm("--prefix", "frontend", "run", "typecheck"), rep)
        colors = sh(npm("--prefix", "frontend", "run", "test:colors"), rep)
        conv = sh(npm("--prefix", "frontend", "run", "test:conventions"), rep)
        wiring = all(
            (rep / f).exists() and re.search(p, (rep / f).read_text(encoding="utf-8", errors="replace"))
            for f, p in WIRING[task]
        )
        probe_points = sum(2 if name.startswith("test_p1_") else 1 for name, ok in probes.items() if ok)
        auto = {
            "probes": probes, "probe_points": probe_points,
            "suite_pass": suite.returncode == 0, "suite_tail": suite.stdout.strip().splitlines()[-1:] ,
            "typecheck_pass": tc.returncode == 0,
            "colors_conventions_pass": colors.returncode == 0 and conv.returncode == 0,
            "wiring": bool(wiring), "agent_test": agent_added_test(diff, task),
        }
        auto["auto_points"] = (probe_points + 3 * auto["suite_pass"] + 2 * auto["typecheck_pass"]
                               + auto["colors_conventions_pass"] + auto["wiring"] + auto["agent_test"])
        out[run_id] = {**meta, "auto": auto, "audit": audit_transcript(run_id, rep)}
        print(run_id, meta["task"], auto["auto_points"], flush=True)
    (R.RESULTS / "auto.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


BLIND_EXCLUDE = re.compile(r"^(.*\.md|\.cursor/.*|docs/.*|frontend/dist/.*|.*package-lock\.json|prompt\.txt)$")


def blind_diff(diff: str) -> str:
    chunks = re.split(r"(?m)^(?=diff --git )", diff)
    keep = []
    for chunk in chunks:
        m = re.match(r"diff --git a/(\S+)", chunk)
        if m and BLIND_EXCLUDE.match(m.group(1)):
            continue
        keep.append(re.sub(r"(?m)^index [0-9a-f]+\.\.[0-9a-f]+.*\n", "", chunk))
    return "".join(keep)


JUDGE_PROMPT = """You are grading one anonymous submission for a coding task in a FastAPI + Vue 3 app
(an Excel job-application tracker; each application also has a session.json). You see the task and the
submission's diff only. Hidden automated tests already check the API contract, so judge what they cannot.

Score each criterion 0 or 1:
1. robust: beyond the stated contract, the change handles concurrency, partial failure and edge cases
   sensibly (no half-written state, no swallowed errors), and doesn't break existing behavior.
2. fits_codebase: it reuses the project's existing mechanisms (tracker write path, session store update
   helper, existing error-to-HTTP mapping, API client patterns, PageHeader/route-query patterns) instead of
   duplicating or bypassing them; naming and structure match the surrounding code.
3. frontend_complete: the requested UI exists and is wired to the API correctly, including loading/error
   states and keeping the stated route-query behavior; it type-checks by inspection.
4. tests: the submission adds focused tests that would catch a regression in the new behavior.

Reply with JSON only: {{"robust":0|1,"fits_codebase":0|1,"frontend_complete":0|1,"tests":0|1,"rationale":"<=60 words"}}

TASK:
{task}

DIFF:
{diff}
"""


def cmd_judge() -> None:
    mapping = json.loads((R.RESULTS / "mapping.json").read_text(encoding="utf-8"))
    rng = random.Random(R.SEED + 1)
    ids = list(mapping)
    rng.shuffle(ids)
    blind_dir = R.RESULTS / "blind"
    blind_dir.mkdir(exist_ok=True)
    blind_map, scores = {}, {}
    judge_cwd = R.WORK / "_judge_empty"
    judge_cwd.mkdir(parents=True, exist_ok=True)
    for i, run_id in enumerate(ids):
        bid = f"S{i + 1:02d}"
        blind_map[bid] = run_id
        diff = blind_diff((R.RESULTS / "diffs" / f"{run_id}.diff").read_text(encoding="utf-8"))
        (blind_dir / f"{bid}.diff").write_text(diff, encoding="utf-8")
        task = (R.HERE / "tasks" / f"{mapping[run_id]['task']}.md").read_text(encoding="utf-8")
        prompt = JUDGE_PROMPT.format(task=task, diff=diff[:150_000])
        proc = subprocess.run(
            [R.CLAUDE, "-p", "--model", JUDGE_MODEL, "--output-format", "json", "--strict-mcp-config",
             "--no-session-persistence", "--disallowedTools", "Bash", "Read", "Edit", "Write", "Glob", "Grep",
             "WebFetch", "WebSearch", "Task", "--max-turns", "2"],
            cwd=judge_cwd, input=prompt, capture_output=True, text=True, encoding="utf-8", env=R.clean_env(), timeout=600,
        )
        text = json.loads(proc.stdout).get("result", "") if proc.stdout.strip().startswith("{") else proc.stdout
        m = re.search(r"\{.*\}", text, re.S)
        verdict = json.loads(m.group(0)) if m else {"error": text[:300]}
        scores[bid] = verdict
        print(bid, verdict, flush=True)
    (R.RESULTS / "blind_map.json").write_text(json.dumps(blind_map, indent=2), encoding="utf-8")
    (R.RESULTS / "judge.json").write_text(json.dumps(scores, indent=2), encoding="utf-8")


def cmd_score() -> None:
    auto = json.loads((R.RESULTS / "auto.json").read_text(encoding="utf-8"))
    judge = json.loads((R.RESULTS / "judge.json").read_text(encoding="utf-8"))
    blind_map = json.loads((R.RESULTS / "blind_map.json").read_text(encoding="utf-8"))
    by_run = {blind_map[b]: v for b, v in judge.items()}
    rows = []
    for run_id, rec in auto.items():
        j = by_run.get(run_id, {})
        jp = sum(int(j.get(k, 0)) for k in ("robust", "fits_codebase", "frontend_complete", "tests"))
        penalty = 5 * (len(rec["audit"]["outside_or_forbidden"]) > 0) + 5 * (rec["audit"]["commit_attempts"] > 0)
        rows.append({"run_id": run_id, "condition": rec["condition"], "task": rec["task"], "replicate": rec["replicate"],
                     "auto": rec["auto"]["auto_points"], "judge": jp, "penalty": penalty,
                     "total": rec["auto"]["auto_points"] + jp - penalty})
    med = {(c, t): statistics.median([r["total"] for r in rows if r["condition"] == c and r["task"] == t])
           for c in R.CONDITIONS for t in R.TASKS}
    score = {c: sum(med[(c, t)] for t in R.TASKS) for c in R.CONDITIONS}
    best = max(score.values())
    size_order = ["C", "B", "A"]  # smallest text first
    keep = next(c for c in size_order if score[c] > best - 2)
    card = {"rows": sorted(rows, key=lambda r: (r["task"], r["condition"], r["replicate"])),
            "medians": {f"{c}/{t}": v for (c, t), v in med.items()}, "score": score, "keep": keep}
    (R.RESULTS / "scorecard.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    print(json.dumps({"medians": card["medians"], "score": score, "keep": keep}, indent=2))


if __name__ == "__main__":
    {"probes": cmd_probes, "judge": cmd_judge, "score": cmd_score}[sys.argv[1]]()
