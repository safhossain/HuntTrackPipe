# HuntTrackPipe design

The code is the spec for shapes and behavior: `session.json` is `backend/sessions/models.py`, the API is `backend/api/routers/` (FastAPI serves it at `/docs`), the Jev questions are `backend/jev/questions.py`, row colors are `frontend/src/applicationColors.ts`, and dashboard metrics are `frontend/src/components/DashboardMetrics.vue`. This file keeps only what the code can't tell you: decisions the user made, and limits of the outside tools.

## Scope

A local, single-user pipeline. A pasted posting goes to Jev, which answers typed questions; those decide the JSON schema sent to the selected LLM provider. The user reviews the result, then HTP creates the application folder and one tracker row. HTP also manages the application's files and answers application questions from the user's own candidate context. Non-goals: a database, code shared with Resumate, automating job portals, and multiple users.

## Decisions (agreed with the user; ask before changing)

- **Source of truth.** Excel owns every tracker row value; opening a session re-reads its row, matched by the `Folder` column. `review.values` is only what HTP last wrote. Posting text, provider output, files, Q&A, notes and UI flags live in `session.json`.
- **Writes never surprise.** HTP fills empty cells only. A column the user edited is sent in `force_columns`, and a forced blank clears the cell. Re-extract never writes: it shows a diff, and the user applies the chosen columns. A duplicate posting is refused (409) until the user confirms; it is not blocked.
- **Excel may be open.** HTP checks the lock before creating anything on disk, so a locked tracker leaves no orphan folder. A refused write is kept in `review.pending_write` (`{values, force_columns}`) and retried later. HTP never opens the workbook on a timer while Excel holds it.
- **Dropdown vocabulary.** HTP owns `Application_Status`, `Outcome`, `Applied_Through` and `Found_From` (config `options`, else `columns.DEFAULT_OPTIONS`) and mirrors them into Excel's table-body list validations. Keep `Pending` (the new-row default) and `Ghosted`: the Ghosted rule needs both.
- **Ghosted rule.** An `Applied` row with Outcome `Pending` becomes `Ghosted` 21 calendar days after its latest application date. It runs on every row write, at API start, at local midnight and when Excel releases the workbook. Nothing else changes Outcome automatically.
- **Manual columns are never sent to Jev or the LLM:** Applied_Date, Reapplied_Date, Posting_URL, Application_Status, Outcome, Applied_Through, Found_From.
- **One re-apply per application** (two dates at most). The previous status and outcome are history in `session.json` only.
- **Jev is a pre-LLM filter.** A field enters the LLM schema at noul ≥ 0.35, biased toward inclusion because an extra field only returns `null`. Work_Mode / Employment_Type are written directly at confidence ≥ 0.7. Role_Category is never blank: keep Jev's choice even below 0.7, else `Other tech`. A posting whose upload mode is not stated uses `separate_uploads`.
- **Names.** Folder: `{Requisition_ID}_{Organization}_{Position_Title}_{Date_Created}`, with `null` for missing parts. Changing the Requisition_ID renames only that prefix, after the user confirms. The folder move, the Excel `Folder` link and `session.json` roll back together on failure.
- **Posting text** is saved and hashed raw. The cleaned version is for display and Copy all only.
- **Privacy.** Logs never contain posting text, candidate context or answers. The candidate context is one user-written file, read fresh on every call.
- **The Questions page is read-only** and doesn't group identical questions (user decision).
- **Ports.** API 8010 and UI 5180, so the app runs beside Resumate (8000 / 5173). `npm run api` must use the venv's `python.exe -m uvicorn`; a bare `uvicorn` fails without the venv on PATH.
- **Decoupled from Resumate:** the two apps share files, never code.

## Limits of the outside tools

- **Jev** is weak at dates, counting and arithmetic. Ask it existence and category questions, and keep the math in code. Its state plus the longest question is capped at 32k tokens, so long postings are truncated. Phrase every noul so that high means yes, with `criteria.true` / `criteria.false`. Never ask a negated duplicate.
- **Claude structured outputs** reject `maxItems` (put caps in the description and enforce them in code). They also reject sampling parameters on this model. Haiku's price jumps 5x above 100k input tokens, which `token_warn` guards.
- **openpyxl** drops charts and images when it saves. The tracker has neither; check again if that changes.
- **Excel list validations** hold at most 255 characters inline, so `Role_Category` points at a named range on the hidden `_HTP_Lists` sheet. Excel often stores lists as `", "`; strip the items before comparing.
- **The Excel lock** is the `~$<name>.xlsx` owner file. After an Excel crash an orphan owner file keeps HTP locked until it is deleted.
- **LibreOffice** converts one file at a time, with a persistent profile in `%TEMP%/htp_lo_profile`. The first call takes about 15 s.

## Procedures

- **New or renamed tracker column:** `backend/columns.py`, `backend/excel/tracker.py`, `scripts/dev/fixtures.py`, `frontend/src/api/client.ts` and the views. The real workbook usually needs a one-time migration in `scripts/one_time/`, run with Excel closed. A test checks that `columns.py` and the fixtures agree.
- **Renaming a dropdown option:** change `backend/columns.py` and sync the validation list. Then migrate the affected cells, `review.values` and any queued `review.pending_write`, after a backup. A display alias alone is not a rename.
- **New Jev question:** add it to `QUESTIONS`. If it maps to Excel, also add it to `EXISTENCE` / `CHOICE_COLUMNS` and update `derive.py`.

## Testing

`tests/` runs offline against a synthetic tracker. `scripts/dev/fake_providers.py` answers the real clients' HTTP calls, and its docstring lists the markers that force failures, slow answers and credit errors. Browser tests share one sandbox. A test that changes data creates its own application (the `newApplication` fixture). A known bug that isn't fixed yet goes in as `test.fail`.
