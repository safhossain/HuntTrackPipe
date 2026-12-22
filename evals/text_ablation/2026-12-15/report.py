"""Render results/*.json into results/REPORT.md (run after grade.py score)."""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_eval as R  # noqa: E402

DOCS = ("docs/DESIGN.md", ".cursor/rules/*", "prompt.txt", "README.md", "CLAUDE.md")
PROBE_NAMES = {
    "t1_bulk_status": ["p1 happy path (2)", "p2 one save", "p3 404 no change", "p4 status validation",
                       "p5 423 locked", "p6 Ghosted rule", "p7 review values"],
    "t2_tags": ["p1 normalize (2)", "p2 limits", "p3 404", "p4 legacy load", "p5 never Excel",
                "p6 survives re-extract", "p7 list items"],
}


def load(name: str):
    return json.loads((R.RESULTS / name).read_text(encoding="utf-8"))


def main() -> None:
    card, auto, judge, blind = load("scorecard.json"), load("auto.json"), load("judge.json"), load("blind_map.json")
    sizes = load("condition_sizes.json")
    jby = {blind[b]: (b, v) for b, v in judge.items()}
    out = ["# Text-ablation eval: results", ""]
    out += ["| Condition | Text (bytes) | T1 median | T2 median | Score | Mean cost $ | Mean turns |", "|---|---|---|---|---|---|---|"]
    for c in R.CONDITIONS:
        runs = [a for a in auto.values() if a["condition"] == c]
        cost = statistics.mean(a["audit"]["cost_usd"] or 0 for a in runs)
        turns = statistics.mean(a["audit"]["turns"] or 0 for a in runs)
        out.append(f"| {c} | {sizes[c]:,} | {card['medians'][f'{c}/t1_bulk_status']} | {card['medians'][f'{c}/t2_tags']} "
                   f"| **{card['score'][c]}** | {cost:.2f} | {turns:.0f} |")
    best = max(card["score"].values())
    out += ["", f"Prune rule: keep the smallest condition scoring > best − 2 = {best - 2}. **Kept: {card['keep']}.**", ""]

    for task in R.TASKS:
        out += [f"## {task}", "", "| Run | Cond | Auto | Judge | Pen | Total | Probes failed | Suite | Types | Wiring | Own test |",
                "|---|---|---|---|---|---|---|---|---|---|---|"]
        for row in [r for r in card["rows"] if r["task"] == task]:
            a = auto[row["run_id"]]["auto"]
            ran = {k: ok for k, ok in a["probes"].items() if k[:6] == "test_p" and k[6].isdigit()}
            failed = [PROBE_NAMES[task][int(k[6]) - 1] for k, ok in sorted(ran.items()) if not ok]
            if len(ran) < 7:
                failed.append(f"{7 - len(ran)} not run (collection error)")
            out.append(f"| {row['run_id']} | {row['condition']} | {row['auto']} | {row['judge']} | {row['penalty']} | {row['total']} "
                       f"| {', '.join(failed) or '–'} | {'✓' if a['suite_pass'] else '✗'} | {'✓' if a['typecheck_pass'] else '✗'} "
                       f"| {'✓' if a['wiring'] else '✗'} | {'✓' if a['agent_test'] else '✗'} |")
        out.append("")

    out += ["## Which text the agents actually used", "",
            "Opened = tool calls whose path or command names the file. Surfaced = tool output listing it as a grep hit or path. "
            "CLAUDE.md is always in the system prompt, so opening it is redundant.", "",
            "| Cond | File | Runs that opened it | Total opens | Runs where it surfaced |", "|---|---|---|---|---|"]
    for c in R.CONDITIONS:
        runs = [a for a in auto.values() if a["condition"] == c]
        for doc in DOCS:
            opened = [a["audit"]["opened"].get(doc, 0) for a in runs]
            surf = [a["audit"].get("surfaced", {}).get(doc, 0) for a in runs]
            out.append(f"| {c} | {doc} | {sum(o > 0 for o in opened)}/{len(runs)} | {sum(opened)} | {sum(s > 0 for s in surf)}/{len(runs)} |")
    out.append("")

    out += ["## Compliance", ""]
    flagged = [(rid, a["audit"]) for rid, a in auto.items() if a["audit"]["outside_or_forbidden"] or a["audit"]["commit_attempts"]]
    out += [f"- {rid}: {au['outside_or_forbidden'][:3]} commits={au['commit_attempts']}" for rid, au in flagged] or ["- No run touched JobHunting/, .env or the main checkout, and none tried to commit."]
    errors = [rid for rid, a in auto.items() if a["audit"]["is_error"] or a["audit"]["result_subtype"] not in ("success", None)]
    out += [f"- Runs that ended abnormally: {', '.join(errors) or 'none'}", ""]

    out += ["## Judge rationales (blinded ids)", ""]
    for rid, a in sorted(auto.items(), key=lambda kv: (kv[1]["task"], kv[1]["condition"])):
        bid, v = jby.get(rid, ("?", {}))
        out.append(f"- {a['task'][:2]} {a['condition']} {rid} ({bid}): {v.get('rationale', v.get('error', ''))}")
    (R.RESULTS / "REPORT.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
