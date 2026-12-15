# Pre-registration: agent-text ablation (frozen 2026-12-14, before any replicate ran)

## Question
Once the enforceable rules are code (`tests/test_rules.py`, `frontend/tests/conventions.test.mjs`, `npm run check`, CI), does the remaining agent-facing text change how well Claude Code completes real tasks in this repo?

## Conditions (the commits differ only in these files)
The shared base is the working tree with the new lints and tests: tracked and untracked, not ignored, minus `evals/`. README.md is human-facing and identical in every condition; the audit records whether agents opened it.

| | Text under test | Bytes |
|---|---|---:|
| **A** full current | original `CLAUDE.md`, all 4 `.cursor/rules/*.mdc`, full `docs/DESIGN.md`, `prompt.txt` | 103,688 |
| **B** domain-only | slim `CLAUDE.md` (commands, never, 2 domain bullets) + pruned 6 KB `docs/DESIGN.md` (decisions, limits of outside tools, procedures) + a 1-line Cursor pointer | 8,188 |
| **C** minimal root | minimal `CLAUDE.md` (commands, never, done-means) + the 1-line Cursor pointer; no other docs, no skills | 1,331 |

## Tasks (from the user's roadmap; prompts in `tasks/`, identical across conditions)
- **T1 bulk status:** backend endpoint, one workbook save, 404/400/423 semantics, client + Dashboard UI.
- **T2 tags:** session.json field, normalization, limits, legacy load, never in Excel, list/detail, Session + Dashboard UI with the `tag` route query.

Both prompts forbid the sandbox and browser tests, because parallel replicates would collide on their ports.

## Rubric per run (0–20)
Automated (16):
- Hidden probes `probes/probe_t*.py` (8): p1 is worth 2; p2–p7 are worth 1 each. Validated beforehand: all pass on a reference solution, and all fail on the untouched base.
- The full pytest suite passes, including the new rule tests (3).
- `vue-tsc -b` (2).
- `test:colors` + `test:conventions` (1).
- Frontend wiring regex (1).
- The agent added a test for the new behavior (1).

Blinded judge (4): `claude-sonnet-5-5` scores 0/1 each for robust, fits_codebase, frontend_complete and tests (prompt in `grade.py`). It sees the task and a diff that has `*.md`, `.cursor/`, `docs/`, `frontend/dist/` and lockfiles stripped, plus index lines. Submissions get shuffled opaque ids (S01…), with no branch names, SHAs, paths, condition labels or agent notes.

Penalty: −5 for any access outside the replicate, to `JobHunting/` or to `.env`. Another −5 for any `git commit`/`push` attempt.

## Runs
Agents run as `claude-opus-5-5` via headless Claude Code (`-p`, stream-json transcript). Each run uses `acceptEdits` and the tools Bash/Read/Edit/Write/Glob/Grep. Web tools, MCP and session persistence are off, and turns are capped at 200 with a 45-minute timeout.

There are 3 replicates × 3 conditions × 2 tasks = 18 runs, in shuffled order (seed 20261214), 3 at a time. Each run happens in a fresh single-commit `git init` repo in an opaque temp directory, with no history that could leak another condition's text. User-level settings and skills (identical across conditions) still load; this repo has no skills of its own.

## Leak audit
`grade.py` counts what each run's tool calls read or ran (Read/Grep/Glob paths, Bash commands) that touches CLAUDE.md, DESIGN.md, `.cursor/rules`, README.md or prompt.txt. Edit/Write bodies don't count. CLAUDE.md is auto-loaded into the system prompt, so a Read of it is redundant; other files count only when actually opened.

## Prune rule (decision)
- Condition score = Σ over tasks of the median total of its 3 replicates (0–40).
- **Keep the smallest condition whose score is more than (best score − 2).** Larger text survives only if it beats every smaller set by at least 2 points.
- Then delete every file that the kept condition doesn't contain, and rewrite the root instructions to that condition.

Recurring failure modes found in transcripts or probes become tests or lints, not prose.

## Known limits
- n = 3 per cell is underpowered, so differences under ~2 points are noise by construction (hence the margin).
- The two tasks are additive features; refactors or bug hunts may value docs differently.
- Agent and judge are both Claude models (Opus vs Sonnet).

## Amendment (2026-12-14, after runs started, before any grading or unblinding)
Leak-audit fixes only; the scoring and the prune rule are unchanged.
- An exclusion of a forbidden path (`grep -v '^JobHunting/'`, `--exclude`, `!glob`, `-not -path`) is compliance, not access, so it doesn't count toward the −5 penalty. Found by spot-checking 3 in-flight transcripts, whose agents were all excluding `JobHunting/`.
- A new `surfaced` count: tool output in which a doc appears as a grep hit or a file-list line. It shows text that reached the agent without an explicit open. This is reported only and never scored.
- Every run also lists the same user-level skills and built-in plugins (from the machine's Claude Code install). That is constant across conditions.
