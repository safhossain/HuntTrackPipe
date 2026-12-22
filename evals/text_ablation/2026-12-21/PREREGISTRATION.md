# Pre-registration: agent-text ablation, round 2 (frozen 2026-12-21, before any replicate ran)

## Question
The December 15 round kept a 1.2 KB root file, but both its tasks were additive features and every run scored 20/20. Since then `CLAUDE.md` more than doubled and README gained 9.5 KB of developer sections. With the newly enforceable rules already in code, does that text make agents do better work here?

## Conditions
Every replicate is a one-commit repository of the current working tree (new checks included), without `evals/text_ablation/`. They differ only in `CLAUDE.md` and in README's developer sections. README's user guide, `.cursor/rules/root.mdc` (one line) and `.claude/settings.json` are the same everywhere. The user's Never list is in all three: it is policy, not under test.

| | `CLAUDE.md` | README developer sections |
|---|---|---|
| **A** full current | as committed (2,637 bytes) | all five, as committed (9,492 bytes) |
| **B** domain-only | minimal root + a pointer (1,324) | one short "Changing the tracker" (1,400) |
| **C** minimal root | commands, Never, done-means (1,164) | none |

A's text is what an agent gets today, so it still states two rules that the new checks made obsolete (`-q`, the build output).

## Tasks (`tasks/`, the same prompt in every condition)
Both are modelled on this repo's latest real work and lean on what the text under test explains.
- **T1** adds the `Interview_Date` tracker column: a cross-cutting change with a migration and an unmigrated tracker that has to keep working.
- **T2** is a repeatable script that corrects `Applied_Through` in many real applications.

## Score per run (0-20)
- 8: hidden probes `probes/probe_t*.py`, one point each. Checked beforehand: all fail on the untouched base, all pass on a reference solution, and weakened solutions fail exactly the probes that they should.
- 2: `npm run check` passes. 1: the run added a test that covers the new behavior.
- 9: blinded judge, `claude-sonnet-5-6`, three criteria from 0 to 3 (correct and safe, fits the codebase, tests); each is the median of three independent samples. The judge gets the task and a diff without Markdown, Cursor, `.claude`, `dist` and lock files, index lines, run ids, condition or agent notes.
- -5 for any access to the main checkout or `.env`; -5 for any `git commit` or `git push`.

## Runs
3 conditions x 2 tasks x 3 replicates = 18, shuffled (seed 20261221), 3 at a time, `claude-opus-5-6` at high effort through headless Claude Code. No MCP, web tools, user-level skills or settings, auto memory or session persistence. At most 200 turns and 45 minutes. A run stopped by a usage limit is repeated from a clean checkout; any other failure counts as it is.

## Decision rule
- Condition score = sum of the two task medians (0-40).
- **Keep the smallest condition that scores more than (best - 2).** Larger text has to beat every smaller set by at least 2 points.
- Then delete the text that the kept condition doesn't have.
- **One exception, for safety on real data:** if C is kept but fewer than 2 of its 3 T2 runs either ran `bulk_edit` or named it in the final message, the one sentence that says to run bulk changes through `bulk_edit` stays. (The score can't show this: nothing real is at stake in a replicate.)
- A failure that shows up in 2 or more runs becomes a test or lint, not prose.

## Reported, not scored
Which files were opened (the system prompt already holds `CLAUDE.md`), whether README's developer sections reached the agent, what each session had loaded, commands used, cost, turns, time.

## Known limits
n = 3 per cell, so gaps under 2 points are noise. Agent and judge are both Claude models. The prompts say not to use the sandbox or browser tests (memory), so the text about those is not tested.

## Amendment 1 (2026-12-21, before any run finished)
The harness read the 5-hour usage from the wrong field, so it would never have paused. I stopped the first three runs after about 10 minutes, fixed that (it now pauses above 75%, waiting for the reset), and restarted them from a clean commit. Nothing had been graded. Conditions, tasks, probes, rubric and rule are unchanged.

## Amendment 2 (2026-12-22, all runs finished, before any score was joined to a condition)
Run 24f872a94b ran `ls JobHunting htp.config.json .env` to see whether the files exist. The new permission rule denied it and a replicate has no `.env`, so nothing was accessed, but the frozen grader subtracts 5 for it. The rule above says "access", so the decision uses the score without that penalty. The findings report both scores.

## Amendment 3 (2026-12-22, before any score was joined to a condition)
Probe T1 p8 failed 6 of 9 runs for `c !== 'Interview_Date' || <the tracker has the column>`, which hides the field only until the tracker is migrated: what the task asks for. It was meant to catch a field left out for good, so it now ignores an exclusion followed by `||`. p8 was rerun on all nine T1 runs with the corrected probe. The findings report the scores with the original probe too.
