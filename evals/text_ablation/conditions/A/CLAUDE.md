# HuntTrackPipe

Local, single-user job-application tracker: paste a posting → Jev classifies → Claude or OpenAI extracts → application folder + one Excel row. FastAPI + Vue 3. No database.

This file is the starting point. Don't read the whole codebase for a task: use the map, then search. `docs/DESIGN.md` is the full spec; read the section for the area you change.

## Commands

Python is the shared venv: `C:/Users/saf/Documents/coding/Python/Virtual_Environments/resumate_env/Scripts/python.exe` (`$PY` below).

| Task | Command |
|---|---|
| Backend tests | `$PY -m pytest` |
| Frontend types (not `build`: it rewrites the tracked `frontend/dist/`) | `npm --prefix frontend run typecheck` |
| Row color rules | `npm --prefix frontend run test:colors` |
| Run main flows end to end | `npm run sandbox -- --smoke` |
| Browser tests (starts its own sandbox, ~1 min) | `npm --prefix frontend run test:e2e` |
| App to click through | `npm run sandbox` (in the background), open http://localhost:5280 |
| Stop that sandbox | `npm run sandbox -- --stop` |

The sandbox uses throwaway data and fake providers (DESIGN section 17). Stopping the background task alone leaves its servers running; use `--stop`. It doesn't reload backend edits, so restart it.

## Never

- Touch `JobHunting/` (real applications, tracker and personal context) unless the user asks. Test in the sandbox.
- Read or print `.env`.
- Make real Jev / Claude / OpenAI calls to test something. The sandbox and tests fake them.
- Use ports 8010 / 5180 for testing; that is the user's own running app.
- Commit or push unless asked. Commits go straight to `main`.

## Map

| Area | Where | DESIGN |
|---|---|---|
| Extract → create pipeline, CLI | `backend/pipeline.py`, `backend/run.py` | 5 |
| Jev questions and decisions | `backend/jev/` | 6 |
| LLM clients, schema, prompts | `backend/llm/` | 7 |
| Folder and file names | `backend/naming.py` | 8 |
| Excel writing, lock, dropdowns | `backend/excel/` (`tracker.py`) | 9 |
| `session.json` | `backend/sessions/` | 4 |
| Files: convert, combine, finals | `backend/files/` | 10 |
| Application questions | `backend/qa/answer.py` | 11 |
| API routes and models | `backend/api/` (`main.py` maps errors to HTTP codes) | 14 |
| Screens | `frontend/src/views/`, `frontend/src/components/` | 12 |
| API types and calls | `frontend/src/api/client.ts` (mirrors `backend/api/models.py`) | |
| Row colors and Outcome chart | `frontend/src/applicationColors.ts` | 12.1 |
| Dashboard metrics | `frontend/src/components/DashboardMetrics.vue` | 12.3 |

## Rules the code depends on

- Excel owns tracker row values; everything else is in the folder's `session.json`.
- Find tracker columns by header name. Writes fill empty cells only; overwriting needs `force_columns`, and a forced blank clears the cell.
- Excel may have the workbook open: check before creating anything on disk, and keep HTTP 423 / `pending_write` working.
- Never log posting text, candidate context or answers.
- Change an existing `session.json` through `SessionStore.update`, touching only your own fields (a slow request must not undo other saves).
- A new or changed tracker column touches `columns.py`, `tracker.py`, `scripts/dev/fixtures.py`, `client.ts`, the views, and usually a migration in `scripts/one_time/`.

More conventions: `.cursor/rules/backend-conventions.mdc` and `frontend-conventions.mdc`.

## Done means

1. Tests and typecheck pass, with a test for new backend behavior.
2. The browser tests pass, with one added or updated for a changed UI flow (`frontend/e2e/`). Look at the page in the sandbox too when layout or styling changed.
3. `docs/DESIGN.md` matches the change. Put detail there only; `README.md` changes when setup or a user-visible workflow does.
4. Say what you didn't verify.
