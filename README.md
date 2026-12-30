# HuntTrackPipe

Core pipeline, CLI, webapp, files, Q&A, and hardening are implemented. Active development continues on the application workflow and dashboard.

## Issue to solve
Logging every job application by hand (copying fields into a spreadsheet, making folders, renaming and merging documents, answering portal questions) is slow and error-prone.

## Proposed solution
A local pipeline that takes a pasted job posting and:
1. Asks **Jev** (TypeSafe) typed pre-LLM questions: which fields exist, work mode, employment type, how documents must be uploaded.
2. Builds a JSON schema from Jev's answers and sends it to the selected extraction provider: **Anthropic Claude**, **OpenAI**, or local **Ollama**.
3. Creates a per-application folder and writes one row to `job_application_tracker.xlsx` (source of truth for tracker fields; other application state lives in `session.json`; no database).
4. Renames, converts and combines application files into one PDF.
5. Answers application text-field questions from your candidate context file plus a curated, PII-redacted Q&A bank (with verified voice anchors), and offers privacy-isolated market salary research.

Complementary to [Resumate](https://github.com/safhossain/Resumate) but deliberately decoupled: the two share files, not code.

## How to Run

From the repo root. The npm scripts (`start`, `dev`, `api`, `sandbox`, `check`, `py`) run Python through `scripts/py.mjs`, which uses `HTP_PYTHON` if set, else the path on the first line of `.python-path` (gitignored), else `.venv/`, else `python` on PATH. Point it at the venv once (replace `<venv-directory>` with the path to your `resumate_env` directory), so the web app needs no activated venv:

> Set-Content .python-path "<venv-directory>\Scripts\python.exe"

Activate the venv for the CLI:

> & "<venv-directory>\Scripts\Activate.ps1"

Install once:

> python -m pip install -r requirements.txt
> npm install
> npm --prefix frontend install

Start the app in **serve mode** (recommended for day-to-day use — single FastAPI process serving the pre-built UI and `/api`, auto-rebuilds `frontend/dist/` only when frontend files change):

> python scripts/app.py

(or `npm start`; pass `--open` to open the browser when ready, `--build` to force a frontend rebuild, or `--port <n>` / `HTP_PORT` to override the port.)

App: http://127.0.0.1:18421

Start in **dev mode** (hot-reload API + Vite HMR; waits for `/api/health` before starting Vite):

> npm run dev

`start`, `dev`, `api` and `ui` refuse to start from a coding agent's shell unless `HTP_REAL_APP=1` is set: agents use the sandbox.

Dev UI:  http://localhost:5180
Dev API: http://127.0.0.1:8010

Note: this is really only relevant to me, you'd have to change these yourself:
In serve mode, HuntTrackPipe uses `:18421` and Resumate uses `:18420`. In dev mode, `:5180` proxies `/api` to `:8010` (with `strictPort`), while Resumate uses `:5173` and `:8000`, so both apps can run side by side in either mode.

Start them in two terminals instead:

> npm run api

> npm run ui

`npm run api` is uvicorn on **8010**. `npm run ui` is Vite on **5180**. Health check: http://127.0.0.1:8010/api/health

CLI (no server; venv active, repo root):

> python -m backend.run --posting posting.txt --dry-run
> python -m backend.run --posting posting.txt --url https://... --applied-date 2026-10-11 --status Applied --applied-through LinkedIn --found-from HiringCafe -y

| Flag | Effect |
|---|---|
| `--posting -` | read the posting from stdin |
| `--no-jev` | skip Jev; the LLM extracts every field |
| `--no-llm` | skip the LLM; only Jev's direct values (Work_Mode, Employment_Type) are used |
| `--json` | machine-readable output |
| `--found-from` | Found_From (`HiringCafe`, `LinkedIn`, `Indeed`, `GCJobs`, `CRA`, `Other`) |
| `--allow-duplicate` | create even if the posting matches an existing application (otherwise exit code 5) |
| `-y` / `--yes` | skip the confirmation prompt |

Tests (venv active, repo root; never touches `JobHunting/`):

```powershell
npm run check
npm --prefix frontend run test:e2e
```

`npm run check` runs pytest, the TypeScript check, the color tests, the convention tests and the pay number-line tests; CI runs the same on every push (`.github/workflows/check.yml`). `test:e2e` drives the installed Edge and Firefox through the main screens (needs LibreOffice; Firefox is skipped if missing). Both run their parts side by side and print one line per part, with the full output only for a failure; `HTP_JOBS=<n>` limits how many run at once.

Every browser test run has its own ports, throwaway data and results folder (`frontend/test-results/run-<id>/`, with the servers' output in `server.log`), so several can run at once; the next run clears finished ones. Arguments go to Playwright as one plain run, e.g. `npm --prefix frontend run test:e2e -- -g calendar --project=firefox`.

In a new `git worktree`, run `npm run setup:worktree` once: it copies `.python-path` and `CLAUDE.local.md` from the main checkout and installs `frontend/node_modules`. Keys, `htp.config.json` and `JobHunting/` are never copied. `npm --prefix frontend run build` is a trial build in a cache folder; `npm --prefix frontend run build:dist` rebuilds `frontend/dist/` (which `scripts/app.py` also rebuilds automatically when stale).

Try the app on throwaway data with fake providers (no API cost, `JobHunting/` untouched, own ports 5280 / 8110): `npm run sandbox`. The fake providers' failure markers are listed in `scripts/dev/fake_providers.py`.

### Prereqs
- Python 3.11+ (developed on 3.14 in the shared `resumate_env` venv)
- Node 22.18+ (the color tests use Node's built-in TypeScript support)
- LibreOffice (for Office → PDF; auto-detected in the standard Windows installation directory, or set `files.soffice_path` in `htp.config.json`)
- API keys in `.env` at the repo root: `TYPESAFE_API_KEY` for Jev, `ANTHROPIC_API_KEY` for Claude, and `OPENAI_API_KEY` for OpenAI. Get the Jev key from `console.typesafe.ai` only; third-party "Jev" resellers exist.
- Optional: local [Ollama](https://ollama.com) (`http://127.0.0.1:11434`) for local extraction, Q&A, or Plan C Q&A bank review. Plan B semantic similarity uses `fastembed` (ONNX, CPU-only, installed via `requirements.txt`; caches `BAAI/bge-small-en-v1.5` locally on first use and visibly falls back to TF-IDF if offline).

### Configure
Edit `htp.config.json` (non-secret settings: paths, candidate name, your location (`candidate_location`, used to pick the pay band that applies to you), Jev thresholds, model IDs, optional `options` for Application_Status / Outcome / Applied_Through / Found_From).
Set `HTP_CONFIG=<path>` to use a different config file, e.g. to point at a scratch copy of the tracker. Dropdown **Add…** in the UI also seeds/updates `options` and can sync Excel data validation (close the workbook first, or use the Sync dock after closing).

Choose **Claude**, **OpenAI**, or local **Ollama** as the default under **Model provider & per-task routing** in Settings, and optionally override the provider and/or model per task (`extraction`, `reextraction`, `qa`, `qa_review`, `salary_research`). OpenAI defaults to `gpt-6-luna` with reasoning effort `none`; Ollama defaults to `qwen3.5:9b` with `think: false` (for fast structured responses) and optional `num_ctx` override.

Outcome ships with **Pending, Ghosted, Withdrawn, Rejected, Offer, Accepted** (resolution at the current stage) while **Application_Status** tracks pipeline stage (**Not Applied, Applied, Initial Contact, AI Interview, Video Upload Request, Recruiter-Screening, Technical Interview, Final Round**); both can be grown with **Add…** (saved under `options`). Keep `Pending` and `Ghosted`: new rows default to Pending and the Ghosted rule below uses both. New outcomes get the default badge and a white row until colors are added in `applicationColors.ts` / `DashboardView.vue`. HTP mirrors them into Excel data validation on tracker writes and dropdown sync. An `Applied` row with Outcome `Pending` becomes `Ghosted` once 21 calendar days have passed since its latest application date (Reapplied_Date when set, otherwise Applied_Date). HTP checks this on every row write, at API startup, at local midnight, and when Excel closes the workbook; because the write itself runs the check, setting Pending again on such a row is turned back into Ghosted on the same save. Older trackers with `Early interest` can migrate it out of Outcome with `npm run py -- -m scripts.one_time.migrate_early_interest --apply` (preview without `--apply`).

For the Questions tab, write `JobHunting/candidate_context.txt` (git-ignored): a plain-text dump of your background, education, jobs and projects with concrete results, skills and tools, and what you are looking for. Answers are written only from facts in this file, your curated Q&A bank (`JobHunting/qa_bank.json`, git-ignored), and the posting, so the more specific they are the better. Both files are read fresh on every call. Configure Q&A Bank review mode (**Plan B** default: local `fastembed` similarity + deterministic/blocklist PII redaction using `JobHunting/pii_terms.json`; **Plan C** opt-in: adds local Ollama contextual PII, contradiction, and job-coupling review) and toggleable PII redaction categories (including separate LinkedIn, Drive, GitHub, Portfolio, and Other URL flags) in Settings.

The tracker must contain a table named `Applications` with these headers (order does not matter):
`Requisition_ID, Organization, Position_Title, Compensation, Work_Mode, Employment_Type, Deadline, Posted_Date, Applied_Date, Posting_URL, Application_Status, Recruiter_Name, Recruiter_Contact, Outcome, Role_Category, Subrole_Categories, Position_Level, Days_Since_Applied, Applied_Through, Folder, Found_From, Referred, Referrer_Name, Location_Country, Location_Region, Location_City, Location_Raw, Comp_Min, Comp_Max, Comp_Currency, Comp_Period, Comp_Source`, plus the optional `Reapplied_Date` (needed only to mark re-applies; add it once with `npm run py -- -m scripts.one_time.migrate_reapplied_date`, Excel closed). An older tracker gets the five `Comp_` columns with `npm run py -- -m scripts.one_time.migrate_compensation --apply` (Excel closed; preview without `--apply`); until then, writes that include them are refused with that command in the error. `Location_Region` and `Location_Raw` come the same way from `npm run py -- -m scripts.one_time.standardize_locations --apply`, and `Referred` / `Referrer_Name` from `npm run py -- -m scripts.one_time.migrate_referrals --apply`. `Posted_Date` has no migration script: on an older tracker, type the header `Posted_Date` in the first cell right of the table (Excel extends the table), then save and close Excel before using the app.

**Close the workbook in Excel before running.** The engine refuses to write while Excel holds the file.

### Screens
- **Header (all pages):** The HuntTrackPipe logo links to the dashboard, and an amber banner appears while the tracker is open in Excel. For Claude and OpenAI, black means the key is missing, grey means the configured provider is inactive, and red means the active provider reported exhausted credits. A successful call clears the saved warning and restores Claude orange or OpenAI green. Credit warnings survive restarts. The **OL** badge shows local Ollama reachability (green = active & reachable, grey = inactive/offline, red = configured for a task or Plan C but unreachable).
- **Sync (all pages):** The sync dock sits at the far right of every page's heading/action row (beside New application on the Dashboard, after Copy path / Open folder in a session, and opposite the title on New application, Convert, and Settings). It expands left/down, shifting actions left and content down without narrowing the page; it floats at the top right on scroll only when differences exist. It starts minimized and expands when differences are detected. Scrolling back returns the yellow panel to its page header; blue panels scroll away normally. Floating panels sit below the pinned navbar. It shows differences for the four editable lists (`Application_Status`, `Outcome`, `Applied_Through`, `Found_From`); sync also refreshes code-owned lists such as Work_Mode and Role_Category. Blue = in sync, yellow = differs, grey = locked.
- **Back (all pages except Dashboard):** a **Back** button left of the page title returns to the previous page in the app, the same as the browser's back. Opened from a pasted link or fresh tab, it goes to the Dashboard.
- **Dashboard** (`/`): every managed session with its row read back from Excel (status, outcome, applied date, days since; referred roles carry a **Referred** badge), metrics, and a right-aligned folder icon in the Folder column to open each application folder directly in File Explorer. The top Outcome card renders a horizontal Sankey funnel tracing cold exits vs. progressed stages (from recorded stage history in `session.json` when present, falling back to `Application_Status` + `Outcome`). Applications flagged to exclude from time-period analytics are omitted from avg/day, busiest apply day, and the submission timeline while still counting in totals and the funnel. Icon-only **Refresh** reloads the session list only (not dropdown sync). Filters are kept in the URL (`/?org=priceline&status=Applied`), so going back from an application returns to the same filtered list, scrolled to where you left it. The header logo opens a bare `/` and clears the filters.
- **New application** (`/new`): paste the posting (and optionally a Posting URL — when the URL matches a primary ATS such as Workday, AshbyHQ, Greenhouse, Workable, BambooHR, or Lever, Jev auto-fills `Applied_Through` without sending it to the LLM) and run Jev and the selected extraction provider (either can be toggled off), or click **Manual entry (no posting)** for referrals and roles without a saved posting. Review extracted fields and fill the manual fields (Posted_Date, Applied_Date (starts empty), Posting_URL, status, outcome, Applied_Through, Found_From, Referred, Referrer_Name, plus an optional **Exclude from time-period analytics** flag for historical backfills). Status / Outcome / Applied Through / Found From dropdowns have **Add…** to grow the list in config + Excel. If the posting text or requisition ID matches an existing application a **Possible duplicate** banner links to it and Create asks for confirmation.
- **Session** (`/sessions/{folder}`): active tab is kept in `?tab=...` so page refreshes stay on the current tab; **Open folder** sits beside **Copy path** in the header to open the application folder directly in File Explorer. Overview tab edits the tracker row (edited fields overwrite Excel, untouched fields never do); if Excel has the workbook open the write is kept as a pending write and a Retry button flushes it later. Changing or clearing Requisition_ID asks to rename the folder (only the ID prefix changes; date and any `_2` suffix are kept); confirming moves the folder, updates the Excel Folder link, and saves together, rolling back if any part fails. Clearing an edited field blanks its Excel cell. **Stage history** (saved in `session.json`) records ordered stages + optional dates for the dashboard funnel, auto-appends when advancing `Application_Status`, warns on status/date/order contradictions, and offers to sync `Application_Status` on save; a toggle below it excludes historical entries from time-period analytics. **Delete…** asks for confirmation, then moves the application folder (with its files) to the Recycle Bin and removes its tracker row; close Excel first. **Duplicate…** creates a new application dated today after you review identifying fields such as Requisition_ID. It copies posting/extraction records and notes; files and Q&A start empty (and Reapplied_Date stays blank). **Re-applied…** records the one allowed re-apply: it keeps Applied_Date, sets Reapplied_Date (default today, not before Applied_Date), and sets Status to Applied and Outcome to Pending; the previous status, outcome, and stage history are archived in `session.json` and shown under the title. Days since applied and the Ghosted rule then count from the re-apply date. Edit or clear Reapplied_Date in the tracker row to correct or undo it. Log shows raw Jev/LLM output of the latest run.
- **Dates and Applied Now** (New application and Session): Posted_Date (when the employer posted the job; approximate, often blank), Applied_Date and Reapplied_Date can be typed or picked from a calendar with **Today** and **Clear** (`frontend/src/components/DateInput.vue`; it replaces the browser's own popup, which has no Today in Firefox). **Applied Now**, the paper plane at the top right of the Application Details card, sets Applied_Date to today and status to Applied in the form only: press **Save** (or **Create application**) to keep it.
- **Posting text** in Session Overview has an **Edit posting** button. **Save posting** stores nonblank text as entered in `session.json` and `posting.txt`, refreshes the duplicate hash, and clears any displayed re-extraction diff. Choose **Re-extract now** from the prompt to run Jev and the selected extraction provider on the saved text and review differences. Excel changes only when you select differences and choose **Apply**.
- **Posting URL and Compensation fields**: Posting URL has **Open** and **Copy link** controls. `Compensation` keeps the pay as the posting words it; when it lists several bands (by location, grade or level) they are separated by `; `. Five Excel columns hold the band that applies to this application, in a form Excel can sort and filter:
  - `Comp_Min` / `Comp_Max`: real numbers (equal for a single figure), with an Excel "decimal ≥ 0" validation so `85k` typed in Excel is refused. The app accepts `85000`, `85,000`, `$85k` and stores the number.
  - `Comp_Currency` (CAD, USD, EUR, GBP): the text's own currency; a bare `$` never decides it; otherwise `Location_Country` (Canada, United States, United Kingdom, Ireland); otherwise blank.
  - `Comp_Period` (Year, Hour): the text's own wording; otherwise a top figure under 500 is Hour and 10,000 or more is Year; otherwise blank.
  - `Comp_Source` (Posted, Estimated): Posted when the figure comes from the posting, Estimated for your own guess (this replaced the old session-only "Estimated" toggle).

  Extraction picks the band: the model is told where you are based (**Your location** in Settings, `candidate_location` in `htp.config.json`) and returns the one band that applies: your location's band if the role can be done from there, else the role's own location's; bands by grade, level or year of study are spanned from the lowest minimum to the highest maximum. Its figures are kept only if they are written in the posting (no arithmetic, no invented numbers); otherwise the band is read from the text as below and a warning says why. With your location blank, the model uses the first band. `npm run py -- -m evals.compensation.run_eval` measures this against the tracker with real calls, once you add `--call` (on 20 hand-checked postings, Dec 2026: 20/20 right with the model, 11/20 with the text alone; the chosen band matched an extracted band 20/20). The parser is `backend/compensation.py`; its cases are the formats found in the real tracker (`tests/test_compensation.py`).

- **Pay bands**: every band the posting lists (by location, grade, level, year of study; a single range is one band) is saved per application in `session.json` (`pay_bands`: label, min, max, currency, period), not in Excel. Extraction fills them (the model's bands, kept only if their figures are written in the posting; otherwise read from the Compensation text, one band per `; ` part). Below Compensation in both review forms they show as editable rows: by themselves when there are several bands; with one band or none, the card stays hidden until **Add pay bands** (on the Compensation label) shows it with whatever is saved:
  - **Apply** on a band copies its min, max, currency and period (currency / period only when the band has them) into the Comp_ fields of the form, from what is on screen, saved or not.
  - **Read from Compensation** replaces the bands with those in the form's Compensation text; **Add band** and ✕ add and remove rows.
  - `Comp_Min` / `Comp_Max` get a yellow border and ⚠ when their value equals no band's minimum / maximum (each checked on its own against the bands in the form, so a span such as grade 15's minimum to grade 16's maximum is fine). While the card is hidden the warning still shows and says to press **Add pay bands** to see the band. With no bands there is nothing to check.
  - Nothing here is saved until **Save** (or **Create application**): band edits count as one change in the Save count and land in the same save as the row's cells. Bands alone save without Excel, so they work while the workbook is open; with cells and Excel open, the cells wait for Retry and the bands are saved.
  - Re-extract offers changed bands as a **Pay bands** row in its table, ticked when the run found any. Duplicate copies the bands.
  - Applications created before bands existed got them once from their Compensation text: `npm run py -- -m scripts.one_time.backfill_pay_bands` (preview; `--apply` saves; never writes Excel, skips applications that already have bands).
- **Pay number line**: the Session page's Compensation card has **Visual | Edit** (Visual by default; the choice is kept for every application). Visual draws the *saved* pay on a line from $30k to $200k (`frontend/src/payLine.ts`, `PayLine.vue`):
  - Green: Comp_Min / Comp_Max, with value boxes and a name box (the matching band's label, else "Selected range" / "Salary"). Yellow: the other bands, each in its own lane, shown on hover; hovering one greys out the rest. Hourly pay is placed as yearly (× 2,080).
  - The ends stretch 5% past any pay outside them. Double-click an end circle to set it for that application (saved at once in `session.json`, `pay_line`); **Automatic** clears it.
  - Everything is drawn in the currency picked beside the toggle (CAD by default, kept for every application). Other currencies are converted with the European Central Bank's daily reference rates from [Frankfurter](https://frankfurter.dev) (free, no key; `fx.base_url` in `htp.config.json`): converted figures start with ≈, the name box says "converted from USD", and the date of the rates shows under the line. Rates are fetched at most every 6 hours into `.htp_cache/fx_rates.json`; offline, the last saved rates are used. Pay with no currency is drawn as stated ("currency not stated"); pay that can't be converted (no rates at all) is listed under the line instead of drawn.
- **Files tab** (`Files (X)` counts inputs, final files, and the combined PDF): three kinds of file live in an application folder:
  - **Uploaded files (inputs)**: everything listed under the upload area. That covers files dropped into the tab, untracked files you adopt, and conversion results, which are added as new inputs.
  - **Final files and the combined PDF (outputs)**: made from the inputs with **Make final** and **Combine → PDF**.
  - **Untracked files**: anything in the folder the app does not list, e.g. copied in with File Explorer. These are not uploads until adopted.

  ✕ on an input or an output moves that file to the Recycle Bin. Deleting an input keeps the finals made from it.

  Drop files in (saved as `{count}_<name>.<ext>`), thumbnails, drag or ▲/▼ to reorder (renumbers on disk), pick a document type per file (guessed from the name), then click a **→ format-logo** button to convert to any supported target (or the header **→ PDF** button to convert remaining unconverted non-PDF originals). Conversion results are inserted right after their source with a subtle `↳ from <source>` link, overwrite in place per format on repeat conversions (including multi-page PNG/JPG groups), and disallow re-converting derived files while their source exists (re-enabled if the original is deleted). Color-coded vertical action rails under **Make finals**, **Combine → PDF**, and **Remove inputs** provide per-file checkboxes (default checked; untyped files disabled for **Make finals**; redundant sources auto-unchecked when a converted PDF exists, with amber override warnings if re-checked; **Remove inputs** moves selected inputs to the Recycle Bin after confirmation while keeping finals and the combined PDF). **Make final** / **Make finals** → `{Candidate_Name}_{DocType}_{X}.<ext>` (a **ParseeResume** final is named like the Resume one with a `Parsee_` prefix, `Parsee_{Candidate_Name}_Resume_{X}.<ext>`, so the two never collide); **Combine → PDF** → `{Candidate_Name}_{X}.pdf` (non-PDF selected inputs are converted first, merged in display order). Files put into the folder outside the app show up as *untracked* and can be adopted. Jev's upload-mode hint highlights the relevant button; you can override it.
- **Questions tab**: paste application questions (one or several, each with an optional character/word limit). Typing a question scans your Q&A Bank locally and surfaces similar entries; each card also has a **Similar** button to inspect or reuse past bank answers. **Answer pending** uses the `qa`-routed provider/model to write first-person answers from your candidate context, top-K relevant Q&A bank entries + verified voice anchors (within the configured token budget, preserving `[PLACEHOLDER]` rules), and the posting. The app checks each limit and asks once for a shorter answer when needed. Edit answers by hand, **Regenerate…** one with feedback, Copy, reorder. Clicking **Add to Bank…** / **Update Bank…** opens an opt-in sanitize & review drawer (Plan B deterministic/blocklist PII + similarity, or Plan C local Ollama contextual PII, contradiction & job-coupling check, switchable inline) where you can edit `[PLACEHOLDERS]` and optionally pin the entry as a verified voice anchor. Clicking **Salary range…** / **Salary…** uses the posting's own pay band first (0 remote API calls) and shows an inline **Research market range independently** option that runs a privacy-isolated remote `web_search` call (zero candidate details sent), with one-click **Use in draft** and **Save as Estimated compensation** (updates `Comp_*` / `Comp_Source = Estimated` and `session.pay_bands`). Any fallback (TF-IDF, Plan B when Ollama is offline, or model-knowledge when web search is unavailable) is visibly displayed in an amber notice banner. Saving, answering, or regenerating one question preserves unsaved drafts in other boxes. Drafts are local to the mounted Questions panel until saved; `answers.md` contains saved answers.
- **Notes tab**: a plain textbox that auto-saves to `session.notes` after a 500 ms typing pause and on blur (with a subtle 3-dot indicator while saving); the Notes tab title stays green whenever notes are non-empty.
- **Questions page** (`/questions`): two tabs. **Application Questions** shows every application's questions in one read-only list, newest application first, with search, organization/status filters (kept in the URL), Copy, and links to each application's Questions tab (`?tab=questions`). **Q&A Bank** manages `JobHunting/qa_bank.json` (filter All / Voice / Factual, search, add/edit/delete entries, pin/unpin verified voice anchors) and custom sensitive terms in `JobHunting/pii_terms.json`.
- **Convert** (`/convert`): standalone converter, nothing is stored. PDF → PNG/JPG gives one image per page (zipped).
- **Settings** (`/settings`): edit `htp.config.json` (paths, candidate name, your location, Jev thresholds, default provider & per-task routing, Claude/OpenAI/Ollama settings, Q&A Bank review mode / similarity backend / PII redaction toggles, DPI, backups, optional `options` lists) without restarting; shows whether the API keys, Ollama, tracker, candidate context, and Q&A bank are present, and a live tail of the log.

Logs go to `JobHunting/Applications/.htp_logs/htp.log` (rotating, 2 MB x 5): every provider call with token counts and timing, every tracker write with the columns written/skipped, lock and duplicate refusals, file operations. Posting text, candidate context and answers are never logged.

## What it creates
```
JobHunting/
  candidate_context.txt                            # your background for Q&A (gitignored)
  qa_bank.json                                     # curated, PII-redacted Q&A bank & voice anchors (gitignored)
  pii_terms.json                                   # custom sensitive terms blocklist (gitignored)
  Applications/
    job_application_tracker.xlsx
    .htp_backup/                                   # last 10 tracker copies, one per write
    .htp_logs/htp.log                              # rotating log
    .htp_cache/fx_rates.json                       # exchange rates for the pay number line
    .htp_cache/qa_embeddings.json                  # cached fastembed vectors for qa_bank.json
    .htp_sessions.lock                             # serializes session.json writes across processes
    R-204817_Shopify_Junior-Software-Engineer_2026-10-11/
      session.json                                 # engine state, file manifest, Q&A, notes, pay bands, stage history
      posting.txt
      0_resume.pdf  1_cover-letter.docx            # inputs, in display order
      Safwan-Hossain_Resume_R-204817.pdf           # final (renamed copy)
      Safwan-Hossain_R-204817.pdf                  # combined PDF
      answers.md                                   # application questions + answers
      .converted/  .thumbs/                        # caches (safe to delete)
```
Folder name: `{Requisition_ID}_{Organization}_{Position_Title}_{Date_Created}`. Missing parts become `null`; collisions get `_2`, `_3`, ... Editing Requisition_ID later renames only the ID prefix, after confirmation.

## Roadmap
1. ✅ Core: config, naming, Jev, schema builder, Claude, Excel writer, CLI
2. ✅ Webapp: dashboard, new-application flow, session overview (incl. Excel-locked pending write + retry)
3. ✅ Files: conversions, combine to PDF, thumbnails, reorder UI, standalone converter
4. ✅ Application questions (Q&A)
5. ✅ Hardening: committed tests, re-extract diff, duplicate detection, logs, Settings page
