# HuntTrackPipe

Local, single-user job-application tracker: FastAPI (`backend/`) + Vue 3 (`frontend/`). An Excel tracker plus one `session.json` per application folder; no database.

- Python: `npm run py -- <args>`, e.g. `npm run py -- -m pytest tests/test_api.py`.
- `npm run check`: every check except the browser tests.
- `npm --prefix frontend run test:e2e -- -g <title> --project=firefox`: browser tests in Edge and Firefox (all without args; run outside the sandbox on Windows). Set `HTP_E2E_SCREENSHOTS=1` to save passing screenshots too.
- `npm run sandbox` (in the background), then http://localhost:5280: the app on throwaway data with fake providers. It doesn't reload backend edits. Stop it with `npm run sandbox -- --stop`.
- Run any script that changes many real applications through `scripts.maint.bulk_edit`: it rehearses on a copy and fails on changes you did not allow.

## Never

- Read or print `.env`.
- Use real Jev / Claude / OpenAI / Ollama calls by default: tests and the sandbox fake them. When you believe real calls are the best option for the task, confirm with the user first.
- Use ports 18421 / 8010 / 5180: those are the user's own running app.
- Commit or push unless asked. Commits go straight to `main`.

## Done means

`npm run check` passes, with a test for new behavior. A changed UI flow gets an added or updated browser test in `frontend/e2e/`. Say what you didn't verify.
