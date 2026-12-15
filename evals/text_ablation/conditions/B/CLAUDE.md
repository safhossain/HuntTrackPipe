# HuntTrackPipe

Local, single-user job-application tracker: paste a posting → Jev classifies → Claude or OpenAI extracts → application folder + one Excel row. FastAPI (`backend/`) + Vue 3 (`frontend/`). No database.

## Commands

Python is the shared venv `C:/Users/saf/Documents/coding/Python/Virtual_Environments/resumate_env/Scripts/python.exe`.

- `npm run check`: pytest, typecheck, color and convention tests. Don't run `npm --prefix frontend run build`: it rewrites the tracked `frontend/dist/`.
- `npm --prefix frontend run test:e2e`: browser tests (start their own sandbox, ~1 min).
- `npm run sandbox` (in the background), then http://localhost:5280: the app on throwaway data with fake providers. It doesn't reload backend edits. Stop it with `npm run sandbox -- --stop`.

## Never

- Touch `JobHunting/` (real applications and personal context) unless asked.
- Read or print `.env`.
- Make real Jev / Claude / OpenAI calls. Tests and the sandbox fake them.
- Use ports 8010 / 5180: that is the user's own running app.
- Commit or push unless asked. Commits go straight to `main`.

## Domain

- Excel owns tracker row values. Everything else about an application lives in its folder's `session.json`. Write rows through `Tracker.write_row`: it fills empty cells only unless a column is in `force_columns`, applies the Ghosted rule, and keeps the 423 / `review.pending_write` flow when Excel holds the workbook.
- Product decisions, and the external limits behind some odd-looking code, are in `docs/DESIGN.md`. Read the relevant part before changing behavior. Ask before changing a decision listed there.

## Done means

`npm run check` passes, with a test for new behavior. A changed UI flow gets an added or updated browser test in `frontend/e2e/`. `docs/DESIGN.md` still matches any decision you changed. Say what you didn't verify.
