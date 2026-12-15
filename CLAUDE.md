# HuntTrackPipe

Local, single-user job-application tracker: FastAPI (`backend/`) + Vue 3 (`frontend/`). An Excel tracker plus one `session.json` per application folder; no database.

## Commands

Python is the shared venv `C:/Users/saf/Documents/coding/Python/Virtual_Environments/resumate_env/Scripts/python.exe`.

- `npm run check`: pytest, typecheck, color and convention tests. Don't run `npm --prefix frontend run build`: it rewrites the tracked `frontend/dist/`.
- `npm --prefix frontend run test:e2e`: browser tests (start their own sandbox, ~1 min).
- `npm run sandbox` (in the background), then http://localhost:5280: the app on throwaway data with fake providers. It doesn't reload backend edits. Stop it with `npm run sandbox -- --stop`.

## Never

- Touch `JobHunting/` (real applications and personal context) unless asked.
- Read or print `.env`.
- Use real Jev / Claude / OpenAI calls *by default*. Preferably, use tests and the sandbox fake them. Use real Jev / Claude / OpenAI calls when you believe it's the best option for the task, and confirm with user first.
- Use ports 8010 / 5180: that is the user's own running app.
- Commit or push unless asked. Commits go straight to `main`.

## Done means

`npm run check` passes, with a test for new behavior. A changed UI flow gets an added or updated browser test in `frontend/e2e/`. Say what you didn't verify.
