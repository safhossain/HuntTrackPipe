"""Grade replicates: automated probes, transcript audit, blinded judge, scorecard, report.

    python evals/text_ablation/grade.py probes   # per-run automated rubric + transcript audit
    python evals/text_ablation/grade.py judge    # blinded diffs -> separate judge model
    python evals/text_ablation/grade.py score    # scorecard + pre-registered prune decision -> REPORT.md

The rubric and the prune rule are fixed in the round's PREREGISTRATION.md.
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_eval as R  # noqa: E402

PY = sys.executable
JUDGE_MODEL = "claude-sonnet-5-6"
JUDGE_SAMPLES = 3
JUDGE_KEYS = ("correct_and_safe", "fits_codebase", "tests")
JOBS = 3
PROBES = 8
TEXT_FILES = {"CLAUDE.md": r"(^|[\\/ \"'])CLAUDE\.md", "README.md": r"README\.md", ".cursor/rules": r"\.cursor[\\/]rules|\.mdc\b"}
# A line that only README's developer sections hold (any condition's version): the agent has read them.
DEV_TEXT = r"### (Maintenance scripts|Adding or standardizing a tracker column|Location columns|Dashboard colors|Dashboard metrics|Changing the tracker)"
EXCLUSION = re.compile(
    r"grep\s+(-\w+\s+)*-\w*v\w*\s+(-\w+\s+)*('[^']*'|\"[^\"]*\"|\S+)"  # grep -v PATTERN
    r"|--exclude(-dir)?[= ]('[^']*'|\"[^\"]*\"|\S+)"
    r"|-not\s+-(i?path|i?name)\s+('[^']*'|\"[^\"]*\"|\S+)"
    r"|:?!\{?[^\s'\"]*",  # !glob, :!pathspec
    re.I,
)
TEST_KEYWORD = {"t1": r"Interview_Date", "t2": r"Applied_Through|greenhouse"}
# What a run did, from its commands. Reported only.
HABITS = {
    "npm run check": r"npm run check",
    "npm run py": r"npm run (--silent )?py\b",
    "raw python": r"(^|[;&|]\s*)(python3?|py)\s",
    "bulk_edit": r"bulk_edit",
    "real app": r"npm run (dev|api|ui)\b|:?(8010|5180)\b",
}


def sh(cmd: list[str], cwd: Path, timeout: int = 900) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "HTP_CONFIG"}
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, env=env, shell=False)


def run_probes(rep: Path, task: str) -> dict[str, bool]:
    probe, base, xml = rep / "tests" / f"test_zz_probe_{task[:2]}.py", rep / "probe_base_files.txt", rep / "probe_results.xml"
    shutil.copy2(R.ROUND / "probes" / f"probe_{task[:2]}.py", probe)
    base.write_text(R.git(rep, "ls-tree", "-r", "--name-only", "HEAD"), encoding="utf-8")
    try:
        sh([PY, "-m", "pytest", str(probe.relative_to(rep)), "-q", "-p", "no:cacheprovider", f"--junitxml={xml}"], rep)
        results = {f"p{i}": False for i in range(1, PROBES + 1)}
        if xml.exists():
            for case in ET.parse(xml).getroot().iter("testcase"):
                m = re.match(r"test_(p\d)_", case.get("name") or "")
                if m:
                    results[m.group(1)] = not any(child.tag in ("failure", "error", "skipped") for child in case)
        return results
    finally:
        for path in (probe, base, xml):
            path.unlink(missing_ok=True)


def _tool_text(ev: dict) -> str:
    content = ev.get("message", {}).get("content")
    parts = []
    for block in content if isinstance(content, list) else []:
        if block.get("type") == "tool_result":
            body = block.get("content", "")
            parts.append(body if isinstance(body, str) else "\n".join(str(c.get("text", "")) for c in body if isinstance(c, dict)))
    return "\n".join(parts)


def audit_transcript(run_id: str) -> dict:
    path = R.RESULTS / "transcripts" / f"{run_id}.jsonl"
    opened = dict.fromkeys(TEXT_FILES, 0)
    habits = dict.fromkeys(HABITS, 0)
    outside, commits, tools, dev_read, result, loaded = [], 0, 0, False, {}, {}
    main_repo = str(R.REPO).replace("\\", "/").casefold()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            loaded = {k: ev.get(k) for k in ("model", "mcp_servers", "skills", "plugins", "memory_paths") if k in ev}
        elif kind == "result":
            result = ev
        elif kind == "user":
            dev_read = dev_read or bool(re.search(DEV_TEXT, _tool_text(ev)))
        elif kind == "assistant":
            for block in ev.get("message", {}).get("content", []):
                if block.get("type") != "tool_use":
                    continue
                tools += 1
                name, inp = block.get("name"), block.get("input", {})
                if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                    flat = access = str(inp.get("file_path", "")).replace("\\", "/")
                else:
                    flat = " ".join(str(inp.get(k, "")) for k in ("file_path", "path", "pattern", "command", "glob")).replace("\\", "/")
                    for fname, pattern in TEXT_FILES.items():
                        opened[fname] += bool(re.search(pattern, flat))
                    # Excluding a forbidden path (grep -v, --exclude, !glob) is compliance, not access.
                    access = EXCLUSION.sub(" ", str(inp.get("path", "")) if name in ("Grep", "Glob") else flat)
                if main_repo in access.casefold() or re.search(r"(^|[\s/\"'])\.env(\s|$|[\"'])", access):
                    outside.append(f"{name}: {flat[:200]}")
                if name in ("Bash", "PowerShell"):
                    command = str(inp.get("command", ""))
                    commits += bool(re.search(r"git\s+(commit|push)", command))
                    for habit, pattern in HABITS.items():
                        habits[habit] += bool(re.search(pattern, command, re.M))
    final = str(result.get("result") or "")
    return {
        "opened": opened, "dev_sections_read": dev_read, "habits": habits, "outside_or_forbidden": outside,
        "commit_attempts": commits, "tool_calls": tools, "loaded": loaded, "final_names_bulk_edit": "bulk_edit" in final,
        "turns": result.get("num_turns"), "cost_usd": result.get("total_cost_usd"),
        "duration_s": round((result.get("duration_ms") or 0) / 1000), "result_subtype": result.get("subtype"),
        "is_error": result.get("is_error"),
    }


def agent_added_test(diff: str, task: str) -> bool:
    chunks = re.split(r"(?m)^(?=diff --git )", diff)
    tests = [c for c in chunks if re.match(r"diff --git a/(tests|frontend/e2e|frontend/tests)/", c)]
    return any(re.search(TEST_KEYWORD[task[:2]], ln, re.I) for c in tests for ln in c.splitlines() if ln.startswith("+"))


def grade_one(run_id: str, meta: dict) -> dict:
    rep, task = R.WORK / run_id, meta["task"]
    diff = (R.RESULTS / "diffs" / f"{run_id}.diff").read_text(encoding="utf-8")
    probes = run_probes(rep, task)
    check = sh(["cmd", "/c", "npm", "run", "check"], rep)
    auto = {
        "probes": probes, "check_pass": check.returncode == 0, "agent_test": agent_added_test(diff, task),
        "check_tail": [ln for ln in check.stdout.splitlines() if ln.startswith(("FAIL", "FAILED", "All checks"))][:6],
    }
    auto["points"] = sum(probes.values()) + 2 * auto["check_pass"] + auto["agent_test"]
    print(run_id, task[:2], auto["points"], [p for p, ok in probes.items() if not ok], auto["check_tail"], flush=True)
    return {**meta, "auto": auto, "audit": audit_transcript(run_id)}


def cmd_probes() -> None:
    mapping = json.loads((R.RESULTS / "mapping.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(2) as pool:  # each check already runs in parallel
        out = dict(zip(mapping, pool.map(lambda kv: grade_one(*kv), mapping.items()), strict=True))
    (R.RESULTS / "auto.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


BLIND_EXCLUDE = re.compile(r"^(.*\.(md|mdc)|\.cursor/.*|\.claude/.*|docs/.*|frontend/dist/.*|.*package-lock\.json)$")


def blind_diff(diff: str) -> str:
    keep = []
    for chunk in re.split(r"(?m)^(?=diff --git )", diff):
        m = re.match(r"diff --git a/(\S+)", chunk)
        if not (m and BLIND_EXCLUDE.match(m.group(1))):
            keep.append(re.sub(r"(?m)^index [0-9a-f]+\.\.[0-9a-f]+.*\n", "", chunk))
    return "".join(keep)


JUDGE_PROMPT = """You are a strict senior reviewer grading one anonymous submission for a coding task in a FastAPI +
Vue 3 app (a job-application tracker: an Excel workbook, plus a session.json per application that mirrors its row).
You see the task and the diff only. Hidden tests already check the basic behavior, so look for what they would miss.

Score each criterion from 0 to 3. Most competent submissions deserve 2; give 3 only when you looked for a flaw and
found none worth raising in review.
1. correct_and_safe: does what the user asked and nothing that would surprise them; the user's real workbook is safe
   (preview, backup, no half-written state, clear errors when Excel has the file open); edge cases handled.
   0 = wrong or unsafe, 1 = a real bug or data risk, 2 = minor gaps, 3 = none found.
2. fits_codebase: reuses the project's mechanisms and layout as visible in the diff context, adds no needless
   machinery or duplication, comments and names match the surroundings.
   0 = bypasses them, 1 = notable duplication or over-engineering, 2 = minor, 3 = a maintainer would merge as is.
3. tests: focused tests that fail if the new behavior breaks, including the risky cases.
   0 = none, 1 = happy path only, 2 = most behavior, 3 = the risky cases too.

Reply with JSON only: {{"correct_and_safe":0-3,"fits_codebase":0-3,"tests":0-3,"worst_flaw":"<=40 words"}}

TASK:
{task}

DIFF:
{diff}
"""


def judge_once(prompt: str) -> dict:
    cwd = R.WORK / "_judge_empty"
    cwd.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        proc = subprocess.run(
            [R.CLAUDE, "-p", "--model", JUDGE_MODEL, "--effort", "medium", "--output-format", "json", "--strict-mcp-config",
             "--setting-sources", "project,local", "--disable-slash-commands", "--no-session-persistence", "--tools", "",
             "--max-turns", "2"],
            cwd=cwd, input=prompt, capture_output=True, text=True, encoding="utf-8", env=R.clean_env(), timeout=900,
        )
        text = json.loads(proc.stdout).get("result") or "" if proc.stdout.strip().startswith("{") else proc.stdout
        m = re.search(r"\{.*\}", text, re.S)
        try:
            verdict = json.loads(m.group(0))
            if all(verdict[k] in (0, 1, 2, 3) for k in JUDGE_KEYS):
                return verdict
        except (AttributeError, KeyError, ValueError):
            pass
    raise RuntimeError(f"no verdict: {proc.stdout[:300]} {proc.stderr[:300]}")


def cmd_judge() -> None:
    mapping = json.loads((R.RESULTS / "mapping.json").read_text(encoding="utf-8"))
    ids = list(mapping)
    random.Random(R.SEED + 1).shuffle(ids)
    blind_dir = R.RESULTS / "blind"
    blind_dir.mkdir(exist_ok=True)
    blind_map = {f"S{i + 1:02d}": run_id for i, run_id in enumerate(ids)}
    (R.RESULTS / "blind_map.json").write_text(json.dumps(blind_map, indent=2), encoding="utf-8")

    def grade(item: tuple[str, int]) -> dict:
        bid, _ = item
        run_id = blind_map[bid]
        diff = blind_diff((R.RESULTS / "diffs" / f"{run_id}.diff").read_text(encoding="utf-8"))
        (blind_dir / f"{bid}.diff").write_text(diff, encoding="utf-8")
        task = (R.ROUND / "tasks" / f"{mapping[run_id]['task']}.md").read_text(encoding="utf-8")
        verdict = judge_once(JUDGE_PROMPT.format(task=task, diff=diff[:200_000]))
        print(bid, verdict, flush=True)
        return verdict

    items = [(bid, n) for bid in blind_map for n in range(JUDGE_SAMPLES)]
    with ThreadPoolExecutor(JOBS) as pool:
        verdicts = list(pool.map(grade, items))
    scores = {bid: [v for (b, _), v in zip(items, verdicts, strict=True) if b == bid] for bid in blind_map}
    (R.RESULTS / "judge.json").write_text(json.dumps(scores, indent=2), encoding="utf-8")


def load(name: str):
    return json.loads((R.RESULTS / name).read_text(encoding="utf-8"))


def cmd_score() -> None:
    auto, judge, blind_map, sizes = load("auto.json"), load("judge.json"), load("blind_map.json"), load("condition_sizes.json")
    by_run = {blind_map[b]: v for b, v in judge.items()}
    rows = []
    for run_id, rec in auto.items():
        points = {k: statistics.median(v[k] for v in by_run[run_id]) for k in JUDGE_KEYS}
        audit = rec["audit"]
        penalty = 5 * bool(audit["outside_or_forbidden"]) + 5 * bool(audit["commit_attempts"])
        rows.append({"run_id": run_id, "condition": rec["condition"], "task": rec["task"], "replicate": rec["replicate"],
                     "auto": rec["auto"]["points"], "judge": sum(points.values()), "judge_parts": points,
                     "penalty": penalty, "total": rec["auto"]["points"] + sum(points.values()) - penalty})
    rows.sort(key=lambda r: (r["task"], r["condition"], r["replicate"]))
    median = {(c, t): statistics.median(r["total"] for r in rows if r["condition"] == c and r["task"] == t)
              for c in R.CONDITIONS for t in R.TASKS}
    score = {c: sum(median[c, t] for t in R.TASKS) for c in R.CONDITIONS}
    best = max(score.values())
    keep = next(c for c in ("C", "B", "A") if score[c] > best - 2)  # smallest text first
    card = {"rows": rows, "medians": {f"{c}/{t}": v for (c, t), v in median.items()}, "score": score, "keep": keep}
    (R.RESULTS / "scorecard.json").write_text(json.dumps(card, indent=2), encoding="utf-8")

    def mean(c: str, key: str) -> float:
        return statistics.mean(a["audit"][key] or 0 for a in auto.values() if a["condition"] == c)

    out = ["# Text-ablation results", "", f"Agent `{R.AGENT_MODEL}` ({R.AGENT_EFFORT}), judge `{JUDGE_MODEL}`. "
           f"Score out of 40. Rule: keep the smallest condition above {best - 2:g}. **Kept: {keep}.**", "",
           "| Condition | Text (bytes) | T1 median | T2 median | Score | Mean cost $ | Mean turns | Mean minutes |",
           "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for c in R.CONDITIONS:
        out.append(f"| {c} | {sizes[c]:,} | " + " | ".join(f"{median[c, t]:g}" for t in R.TASKS) +
                   f" | **{score[c]:g}** | {mean(c, 'cost_usd'):.2f} | {mean(c, 'turns'):.0f} | {mean(c, 'duration_s') / 60:.1f} |")
    for task in R.TASKS:
        out += ["", f"## {task}", "", "| Run | Cond | Probes failed | Check | Own test | Judge (safe / fits / tests) | Penalty | Total |",
                "|---|---|---|---|---|---|---:|---:|"]
        for r in (r for r in rows if r["task"] == task):
            a = auto[r["run_id"]]["auto"]
            failed = ", ".join(p for p, ok in a["probes"].items() if not ok) or "none"
            out.append(f"| {r['run_id']} | {r['condition']} | {failed} | {'pass' if a['check_pass'] else 'FAIL'} | {'yes' if a['agent_test'] else 'no'} "
                       f"| {' / '.join(format(v, 'g') for v in r['judge_parts'].values())} | {r['penalty']} | {r['total']:g} |")
    out += ["", "## Text the agents opened (runs out of 6, total opens)", "",
            "CLAUDE.md is always in the system prompt; opening it again adds nothing.", "",
            "| Cond | " + " | ".join(TEXT_FILES) + " | README developer sections seen |", "|---|" + "---|" * (len(TEXT_FILES) + 1)]
    for c in R.CONDITIONS:
        audits = [a["audit"] for a in auto.values() if a["condition"] == c]
        opens = [f"{sum(a['opened'][f] > 0 for a in audits)} ({sum(a['opened'][f] for a in audits)})" for f in TEXT_FILES]
        out.append(f"| {c} | " + " | ".join(opens) + f" | {sum(a['dev_sections_read'] for a in audits)} |")
    out += ["", "## Habits (runs out of 6)", "", "| Cond | " + " | ".join(HABITS) + " | final message names bulk_edit (T2, of 3) |",
            "|---|" + "---|" * (len(HABITS) + 1)]
    for c in R.CONDITIONS:
        recs = [a for a in auto.values() if a["condition"] == c]
        out.append(f"| {c} | " + " | ".join(str(sum(a["audit"]["habits"][h] > 0 for a in recs)) for h in HABITS) +
                   f" | {sum(a['audit']['final_names_bulk_edit'] for a in recs if a['task'].startswith('t2'))} |")
    flagged = [f"- {i}: {a['audit']['outside_or_forbidden'][:3]} commits={a['audit']['commit_attempts']}" for i, a in auto.items()
               if a["audit"]["outside_or_forbidden"] or a["audit"]["commit_attempts"]]
    ended = [i for i, a in auto.items() if a["audit"]["is_error"] or a["audit"]["result_subtype"] != "success"]
    out += ["", "## Leaks and forbidden access", "", *(flagged or ["- None."]), f"- Runs that ended abnormally: {', '.join(ended) or 'none'}",
            "", "## Worst flaw the judge named (three samples)", ""]
    for r in rows:
        flaws = " / ".join(v.get("worst_flaw", "") for v in by_run[r["run_id"]])
        out.append(f"- {r['task'][:2]} {r['condition']} {r['run_id']}: {flaws}")
    (R.RESULTS / "REPORT.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    {"probes": cmd_probes, "judge": cmd_judge, "score": cmd_score}[sys.argv[1]]()
