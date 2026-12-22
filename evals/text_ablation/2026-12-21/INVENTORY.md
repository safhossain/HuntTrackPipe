# Agent-facing text inventory, round 2 (2026-12-21)

Sizes are the working tree before this audit. **R** restates code, types, docstrings or tests: delete. **E** can be enforced: convert, then delete the prose. **J** needs judgment: keep only if short and it earns its place. **S** no longer true.

| File | Bytes | Who loads it | Verdict |
|---|---:|---|---|
| `CLAUDE.md` | 2,637 (1,154 after the December 15 round) | Claude Code: every session | now 1,315 |
| `CLAUDE.local.md` (not in git) | 289 | Claude Code: every session on this machine | drop the Python line, keep the `JobHunting/` rule |
| `.cursor/rules/root.mdc` | 98 | Cursor: always | keep: one-line pointer |
| `README.md`, developer sections | 9,492 (0 on December 15) | on demand; `CLAUDE.md` pointed to it | deleted after the eval |
| `README.md`, the rest | 23,856 | on demand; the user's own guide | kept as a constant; three facts fixed |
| `evals/text_ablation/` condition files from December 15 | 103,266 | Claude Code loads a nested `CLAUDE.md` when it works in that folder; every search hits `DESIGN.md` | renamed to `*.txt` |

There is no `AGENTS.md`, skill, command, hook or spec document in the repo, and no project memory. Your user-level folder holds about 32 firecrawl skills whose descriptions load in every session of every project; they are outside this repo and were not touched.

**Use in practice** (17 of your sessions since December 15): README opened in 15, always by search or in part and never whole; `CLAUDE.md` re-opened in 9 although it is already loaded; 6 ran `pytest -q`, the trap the text warned about; 11 called Python directly although the text says not to.

## CLAUDE.md
| Claim | Class | What happened |
|---|---|---|
| What the app is, two folders, no database | J | keep, 2 lines |
| Run Python with `npm run py` | J | keep, 1 line |
| Which interpreter it uses, and where that is written | R | `scripts/py.mjs`; dropped |
| A second `-q` hides the summary | E | `pytest.ini` no longer sets `-q`; `scripts/check.mjs` passes it |
| What `npm run check` covers | R | `scripts/check.mjs`; now one line |
| Don't run the frontend build, it rewrites `dist/` | E | `build` writes to a cache folder; `build:dist` is the explicit one |
| How to run one browser test | J | keep, 1 line |
| Each run has its own ports and data | R | `frontend/e2e/run.mjs`; dropped |
| `fill()` appends in Firefox number fields | E | `e2e/fixtures.ts` makes `fill()` type real keys |
| `setup:worktree` once per worktree | J | dropped after the eval; README still has it for you |
| Bulk scripts: which folder, preview without `--apply` | E | `test_scripts_that_write_preview_unless_apply` |
| Run them through `bulk_edit` | J | kept as one sentence: only 1 of 3 runs without it used `bulk_edit` |
| `check_excel`, `export_rows` and what they do | R | their docstrings; dropped after the eval |
| Write exports to your scratch directory | E | `--out` refuses a path in the repo; `test_personal_data_is_not_exported_into_the_repo` |
| Follow README to add a column | E/J | four new tests name each place a column has to be added; the rest was dropped after the eval |
| The compensation eval makes real calls, confirm first | E | it only counts the calls unless you pass `--call` |
| Sandbox: port, no reload, how to stop | J | keep, 1 line |
| Never read `.env` | E/J | `.claude/settings.json` denies it (also `cat`); the line stays for other tools |
| No real provider calls by default | E/J | tests fail on any connection off this machine; the policy for everything else stays |
| Never use ports 8010 / 5180 | E/J | `dev`, `api` and `ui` refuse to start in an agent's shell; the line stays for requests to a running app |
| Commit or push only when asked | J | keep |
| Done means | J | keep |

## CLAUDE.local.md
| Claim | Class | What happened |
|---|---|---|
| Path of the Python environment | R | `.python-path`, read by `npm run py`; dropped |
| Never touch `JobHunting/` unless asked | J | keep |

## README developer sections (all deleted after the eval)
| Section | Bytes | Class | Where the content already is |
|---|---:|---|---|
| Maintenance scripts | 2,528 | R, one J | docstrings of `scripts/maint/*.py`; J: rehearse bulk changes |
| Adding or standardizing a tracker column | 1,686 | E/J | `tests/test_rules.py` (columns, kinds, forms, migration), `migrate_compensation.py` as the example |
| Location columns | 973 | R | docstring of `backend/locations.py` |
| Dashboard colors and Outcome chart | 1,677 | R | `applicationColors.ts` and its tests, which the section itself calls the complete table |
| Dashboard metrics cards | 2,628 | R | `DashboardMetrics.vue`, which the section names as the source |

## README, the rest
| Claim | Class | What happened |
|---|---|---|
| Tracker header list | S | lacked `Location_Region` and `Location_Raw`; fixed, and `test_documented_commands_exist` now compares it with the code |
| `npm run build` rebuilds the committed bundle | S | now `build:dist` |
| npm scripts and modules named in the docs | E | the same test checks that each one exists |
