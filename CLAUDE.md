# HuntTrackPipe

Local, single-user job-application tracker: FastAPI (`backend/`) + Vue 3 (`frontend/`). An Excel tracker plus one `session.json` per application folder; no database.

## Commands

Run Python as `npm run py -- <args>` (e.g. `npm run py -- -m pytest tests/test_api.py`; `pytest.ini` already adds `-q`, and a second `-q` hides the pass/fail summary). It uses this machine's interpreter (`HTP_PYTHON`, else `.python-path`, else `python`); `CLAUDE.local.md` says which one, if present.

- `npm run check`: pytest, typecheck, color, convention and pay number-line tests. Don't run `npm --prefix frontend run build`: it rewrites the tracked `frontend/dist/`.
- `npm --prefix frontend run test:e2e`: browser tests in Edge and Firefox (~1.5 min). While working, run only what you need: `... run test:e2e -- -g <title> --project=firefox`. Each run has its own ports and data, so parallel runs are fine. Type into number fields with real keys: `fill()` appends in Firefox.
- New git worktree: `npm run setup:worktree` once.
- Bulk changes to real applications (only when asked): a `scripts/maint/` script (repeatable) or a `scripts/one_time/` one (tracker layout changes, one-off rewrites); both preview without `--apply`. Run it through `scripts.maint.bulk_edit`, which rehearses on a copy and fails on unexpected changes; `scripts.maint.check_excel` checks that real Excel opens the tracker. See README "Maintenance scripts".
- Survey real data read-only with `npm run py -- -m scripts.maint.export_rows` (Excel may stay open; output holds personal data, so write it to your scratch directory). Adding or standardizing a tracker column: follow README "Adding or standardizing a tracker column". To measure an extraction change on real postings, `evals/compensation/run_eval.py` is the pattern: the tracker is the answer key, nothing is written, and it makes real calls (confirm first).
- `npm run sandbox` (in the background), then http://localhost:5280: the app on throwaway data with fake providers. It doesn't reload backend edits. Stop it with `npm run sandbox -- --stop`.

## Never

- Touch `JobHunting/` (real applications and personal context) unless asked.
- Read or print `.env`.
- Use real Jev / Claude / OpenAI calls *by default*. Preferably, use tests and the sandbox fake them. Use real Jev / Claude / OpenAI calls when you believe it's the best option for the task, and confirm with user first.
- Use ports 8010 / 5180: that is the user's own running app.
- Commit or push unless asked. Commits go straight to `main`.

## Done means

`npm run check` passes, with a test for new behavior. A changed UI flow gets an added or updated browser test in `frontend/e2e/`. Say what you didn't verify.
