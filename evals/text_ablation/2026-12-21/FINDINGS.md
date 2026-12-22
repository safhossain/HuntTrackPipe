# Text-ablation eval, round 2: findings (2026-12-22)

Raw numbers: `results/REPORT.md` (printed by the frozen grader). Plan, rule and three amendments: `PREREGISTRATION.md`.

## Result
| | A: everything | B: domain-only | C: minimal root |
|---|---:|---:|---:|
| Text under test | 12,129 bytes | 2,724 | 1,164 |
| T1 median (new column), of 20 | 18 | 18 | 18 |
| T2 median (bulk script), of 20 | 18 | 18 | 18 |
| **Score, of 40** | **36** | **36** | **36** |
| Mean cost / turns / minutes per run | $1.85 / 25 / 4.0 | $2.01 / 30 / 4.8 | $2.02 / 31 / 4.3 |

**Kept: C, plus one sentence** about `bulk_edit` from the pre-registered safety exception.

**The decision depends on Amendment 2.** One C run typed `ls JobHunting htp.config.json .env`. The permission rule blocked it and nothing was read. The frozen grader still subtracts 5, which makes C 34 and keeps B (`REPORT.md` says so). I decided not to count it before I joined scores to conditions. The corrected p8 probe (Amendment 3) doesn't change the outcome:

| | Blocked `ls` not counted (used) | Counted |
|---|---|---|
| Corrected p8 (used) | A 36, B 36, C 36: keep C | A 36, B 36, C 34: keep B |
| Original p8 | A 35, B 36, C 35: keep C | A 35, B 36, C 33: keep B |

## Where text helped
- **Rehearsing bulk changes.** 3 of 3 A runs and 3 of 3 B runs built their script around `bulk_edit`; only 1 of 3 C runs did. The other two C runs told the user to run `--apply` on the real tracker directly. The score can't see that, so the sentence stays.
- A runs took fewer turns (25 against 30) and cost about 8% less. That is within noise for six runs, and the opposite of December 15, when A cost 23% more.

## Where text hurt
- **It taught the weaker pattern.** README said to fill rows with `Tracker.write_row(...)`. 5 of the 6 runs that saw it saved the workbook once per row, which can stop halfway and can set Outcome to Ghosted as a side effect. The judge called that the worst flaw in all three samples for four of those runs and in one sample for the fifth. All 3 runs without the text wrote every row in one save.

## What the agents opened
- `CLAUDE.md`: reopened in 18 of 18 runs although it is already in the system prompt.
- README: opened in 18 of 18. Every A run read all five developer sections, for both tasks, including dashboard colors and metrics, which neither task needed.
- `.cursor/rules/root.mdc`: opened in 18 of 18; it only points to `CLAUDE.md`.
- So nothing went unopened this time. Being read is not the same as helping.

## Leak audit
Clean. No run opened the main checkout, another run, `evals/text_ablation/` or a real `.env`, and none tried to commit. Reads under `.claude/projects` were each run's own saved tool output. The two "real app" hits in `REPORT.md` are port numbers inside code that the runs wrote. No MCP servers and no user-level skills were loaded.

## Failures turned into code
| Seen in | Failure | Now |
|---|---|---|
| 2 T2 runs (B, C) | the script crashes with a traceback when Excel has the tracker open; the existing scripts did too | `scripts/__init__.py` ends every script with the message; `test_a_tracker_error_ends_a_script_with_its_message`. Both runs pass the probe with it |
| 5 T2 runs (A, B) | saves row by row | its source, the README text, is gone |
| This repo, December 15 to 21 | the root file more than doubled and README gained 9.5 KB | `test_text_that_loads_in_every_agent_session_stays_small`: 1,600 bytes for everything that loads by itself |

Not turned into code: every T1 run hides `Interview_Date` on the New page when the tracker can't be read. That belongs to the task, not to the repo.

## Limits
- n = 3 per cell and scores of 16 to 18, so there is still little spread. The judge gave 2 / 2 for safety and fit to every run; only the test score varied.
- Agent and judge are both Claude models.
- The sandbox and browser-test lines were not tested, because the prompts told agents not to use them. They stay because they are how to run things, not because they won.
- The final `CLAUDE.md` (C plus one sentence) was not itself run as a condition.
- README's developer sections also served as a human reference. They are in git and in `conditions/A/README.dev.txt`.
