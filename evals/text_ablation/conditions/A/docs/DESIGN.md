# HuntTrackPipe - Design Spec (v1)

Status: core pipeline, CLI, webapp, files, Q&A, and hardening are implemented. This document describes the current implementation, including workflow and dashboard updates through 2026-12-05.

## 1. Goal and scope

HuntTrackPipe is a local, single-user job-application pipeline. Per application it:

1. Takes a pasted job posting.
2. Asks Jev (TypeSafe) typed pre-LLM questions about the posting.
3. Builds a JSON schema from Jev's answers and sends it to the selected extraction provider, Anthropic or OpenAI.
4. Lets the user review/edit, then creates the application folder and writes one row to `job_application_tracker.xlsx`.
5. Manages application files (rename, convert, combine into one PDF).
6. Answers application text-field questions from a user-maintained candidate context file.

Non-goals (v1): no database, no code bridge to Resumate, no browser automation of job portals, no multi-user.

## 2. Tech stack

| Layer | Choice | Why |
|---|---|---|
| Backend | Python 3.11+, FastAPI, Pydantic | Same stack as Resumate; all needed libs are Python |
| Frontend | Vue 3 + Vite + Pinia + Tailwind | Same as Resumate; drag-reorder and PDF previews are easy in a browser |
| Excel | `openpyxl` | Preserves the table, dropdowns and formula; file is never open elsewhere while the engine runs |
| Jev | `typesafe-sdk` (official), `https://api.typesafe.ai/v1/systemone`, model pinned `jev-1.13.0` | Pin a version; log the `model` field of every response |
| LLM | `anthropic` and `openai` SDKs | Claude Messages and OpenAI Responses share the structured schemas for extraction and Q&A. |
| PDF | `pypdf` (merge), `PyMuPDF` (thumbnails, pdf->png/jpg), `img2pdf` (png/jpg->pdf), `pdf2docx` (pdf->docx), LibreOffice `soffice --headless` (docx->pdf) | LibreOffice already installed for Resumate |

Run: `npm run dev` at repo root -> uvicorn on `:8010` + Vite on `:5180` (`strictPort: true`, `/api` proxied to `127.0.0.1:8010`). Ports differ from Resumate (`:8000` / `:5173`) so both apps can run at the same time. Keys live in `.env` (`TYPESAFE_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`).

## 3. Repo layout

```
HuntTrackPipe/
  backend/
    main.py                 # FastAPI app + routers + error handlers + logging start-up
    config.py               # loads htp.config.json + .env; Settings model
    naming.py               # sanitize(), folder_name(), folder_with_requisition(), final_file_name()
    columns.py              # column registry; DEFAULT_OPTIONS + resolved_options() / meta_payload()
    pipeline.py             # extract(), create_application(), duplicate_application()
    duplicates.py           # posting hash + find_duplicates(); DuplicateError (409)
    logs.py                 # console + rotating file log under Applications/.htp_logs/
    run.py                  # CLI: python -m backend.run
    jev/
      client.py             # one call: state + questions -> answers (retry/backoff)
      questions.py          # the fixed question set + Excel value mapping
      derive.py             # answers -> {schema_fields, direct_values, upload hints}
    llm/
      client.py             # Claude Messages and OpenAI Responses clients, credit status
      schema_builder.py     # Jev-derived field list -> strict JSON schema
      prompts.py            # extraction + QA system prompts
      postprocess.py        # LLM output -> Excel row values (trim, ISO dates, subrole join)
    excel/
      tracker.py            # open/locate table, find/append row, write, formula, hyperlink, backup, lock check, list DV sync/read
      lock_watch.py         # ~$ owner-file watcher (sigON/sigOFF) + exists() probe
      dropdown_sync.py      # HTP options vs Excel list DV compare + push sync
      status.py             # assemble tracker lock + dropdown_sync for the API
    sessions/
      models.py             # Pydantic models for session.json
      store.py              # create/load/save session.json per application folder
    files/
      convert.py            # docx<->pdf, pdf<->png/jpg, to_pdf(), thumbnail() (PyMuPDF first-page PNG)
      combine.py            # ordered inputs -> single PDF
      manager.py            # FileManager: manifest <-> disk, reorder, finals, thumbnail cache
    qa/
      answer.py             # pending questions -> selected provider -> answers.md
    api/
      models.py, deps.py    # request/response models; settings/store/tracker accessors
      routers/sessions.py, extract.py, files.py, qa.py, questions.py, settings.py
  frontend/                 # Vue app
    src/
      App.vue               # navbar logo, navigation, status icons; shared content shell
      applicationColors.ts  # shared row palette/priority + Outcome chart grouping
      views/DashboardView.vue
      views/QuestionsView.vue # read-only cross-application questions list
      components/PageHeader.vue     # page title + actions + SyncDock on every route
      components/SyncDock.vue       # inline expansion; yellow-only floating panel
      components/DashboardMetrics.vue
      img/hunttrackpipe-logo.png
    public/
      favicon.png           # primary browser-tab icon
      favicon.ico           # fallback browser-tab icon
    tests/applicationColors.test.mjs  # Node tests for priority and row/chart agreement
    package.json            # dev, build, typecheck, test:colors, preview
  frontend/e2e/             # Playwright browser tests (section 17)
  tests/                    # pytest suite (offline; synthetic tracker + fake Jev/Claude)
  scripts/dev/              # sandbox runner, fake providers, synthetic tracker (section 17)
  scripts/one_time/         # one-shot tracker migrations (locations, role category, employment type)
  pytest.ini
  docs/DESIGN.md
  htp.config.json           # non-secret settings (see section 13)
  JobHunting/
    candidate_context.txt   # user-maintained; add to .gitignore
    Applications/           # git-ignored data: tracker + per-application folders
```

## 4. Per-application folder and session file

```
Applications/
  job_application_tracker.xlsx
  .htp_backup/                                  # last 10 tracker copies
  1234567890_Google_Software-Engineer_2026-10-11/
    session.json                                # engine state for this application
    posting.txt                                 # raw posting text, including edits
    0_resume.pdf                                # inputs: {count}_<original-name>.<ext>
    1_transcript.pdf
    Safwan-Hossain_Resume_1234567890.pdf        # final separate file(s): {Name}_{DocType}_{X}
    Safwan-Hossain_1234567890.pdf               # combined file (if any): {Name}_{X}
    answers.md                                  # rendered Q&A
```

`session.json` (schema_version 1):

```json
{
  "schema_version": 1,
  "session_id": "uuid4",
  "created_at": "2026-10-11T08:30:00Z",
  "folder": "1234567890_Google_Software-Engineer_2026-10-11",
  "posting": { "text": "...", "url": null, "hash": "..." },
  "jev": { "model": "jev-1.13.0", "at": "...", "answers": { "...raw response answers..." },
           "derived": { "schema_fields": ["requisition_id", "..."],
                        "direct_values": { "Work_Mode": "Hybrid" },
                        "low_confidence_choices": ["Employment_Type"],
                        "upload_mode": "separate_uploads",
                        "required_docs": ["CoverLetter"] } },
  "llm": { "model": "claude-haiku-5-5", "at": "...", "schema": {}, "output": {}, "usage": {} },
  "review": { "values": { "Requisition_ID": "1234567890", "...": "..." },
              "written_at": null, "pending_write": null,
              "compensation_estimated": false },
  "upload_mode": "separate_uploads", "upload_mode_source": "jev",
  "files": { "inputs": [ { "index": 0, "file": "0_resume.pdf", "doc_type": "Resume", "original": "resume_google.pdf" } ],
             "finals": [ { "file": "Safwan-Hossain_Resume_1234567890.pdf", "doc_type": "Resume", "from": 0 } ],
             "combined": null },
  "qa": { "questions": [ { "id": "q1", "text": "Why do you want to work here?",
                           "limit": { "unit": "chars", "value": 500 },
                           "status": "answered", "answer": "...", "feedback": null,
                           "answered_at": "...", "model": "claude-haiku-5-5" } ] },
  "notes": "",
  "reapply": { "date": "2026-12-09", "previous_status": "Applied", "previous_outcome": "Ghosted", "at": "..." }
}
```

`reapply` is `null` until **Re-applied…** is used (section 4.1).

Requests that change an existing session write through `SessionStore.update`, which reloads the file and changes only that request's own fields, so a slow model call or conversion does not undo notes or answers saved meanwhile. Model answers are merged by question id: a deleted question stays deleted, and an answer saved during the call is kept.

Source-of-truth rule: Excel owns every tracker **row value**. `review.values` is what the engine last wrote; on session open the engine re-reads the row (matched via the `Folder` column) and shows Excel's values. Session metadata (posting text, Jev/LLM raw output, file manifest, Q&A, `notes`, `review.compensation_estimated`) lives in `session.json`. The raw posting text is also saved to `posting.txt` on creation and when edited.

**Dropdown vocabulary** for `Application_Status`, `Outcome`, `Applied_Through`, and `Found_From` is owned by HTP (`htp.config.json` `options`, falling back to shipped defaults in `columns.DEFAULT_OPTIONS`). The UI can append values via **Add…** on those dropdowns (`POST /api/meta/options/{column}`). Tracker options appear alphabetically in the app and Excel, with `Other` last where present. Excel **table-body** list data-validations (not whole-column) are mirrored from those lists plus code-owned lists (`Work_Mode`, `Employment_Type`, `Role_Category`) on every tracker write / Sync. A user-added Outcome gets the default badge and white row until it is given colors; `Pending` (new-row default) and `Ghosted` must stay in the list for the Ghosted rule. Inline Excel lists often use `", "` spacing; `parse_list_formula` strips each item so drift compare is not a false positive.

The `Role_Category` list exceeds Excel's 255-character limit for inline choices. Its validation points to a named range on the hidden `_HTP_Lists` worksheet.

The stored Outcome vocabulary is `Pending`, `Early interest`, `Ghosted`, `Withdrawn`, `Rejected`, `Offer`, `Accepted`. HTP changes an Applied row from Pending to Ghosted once 21 calendar days have elapsed since its latest application date (Reapplied_Date when set, otherwise Applied_Date). It checks each row on write and checks the workbook at API startup, local midnight, and Excel unlock. The frontend recognizes legacy `Some interest` as `Early interest` for display/color compatibility. That alias does not migrate stored values. When renaming a dropdown option, update `backend/columns.py`, sync the workbook's validation list, and migrate affected Outcome cells plus `review.values.Outcome` and any queued `review.pending_write.values.Outcome`. Back up before migrating and verify the saved validation list and cells. A label-only change is not a completed data rename.

### 4.1 Re-apply

An application can be re-applied once (two application dates at most). The optional tracker column `Reapplied_Date` holds the second date; `Applied_Date` keeps the first. The column is added by `python -m scripts.one_time.migrate_reapplied_date` (`Tracker.add_reapplied_column`, Excel closed, idempotent): it appends the header at the table's right edge (refusing if that sheet column is not empty), copies the Applied_Date cell styles and width, extends the table and its column list, and switches `Days_Since_Applied` (every cell still holding the original formula, plus the table's calculated-column formula) to count from Reapplied_Date when set. Until the column exists, formulas never reference it and re-apply is refused with the migration command.

`POST /sessions/{folder}/reapply {date?}` (default today) requires a tracker row with Applied_Date, a blank Reapplied_Date, and a date not before Applied_Date. In one workbook save it forces `Reapplied_Date = date`, `Application_Status = Applied`, `Outcome = Pending`, and records `session.reapply` (date plus the previous status and outcome; history only, not in Excel). The Ghosted check runs on that write, so a re-apply dated 21+ days ago is saved as Ghosted. Reapplied_Date is also an ordinary editable date in the Session row form, so it can be corrected or cleared (the history line is shown only while `session.reapply.date` matches the cell). Duplicate… never copies it; New application and the CLI do not offer it.

**Tracker lock signal:** Excel’s sibling `~$…xlsx` owner file is `sigON` / `sigOFF`. A filesystem watcher (`backend/excel/lock_watch.py`, `watchdog`) updates in-memory lock state; status reads also `exists()`-probe as backup. While locked, the UI greys out Create / Save row / Sync and shows a header banner. Dropdown drift compare (`GET /tracker/status`) runs only when unlocked (API start, unlock transition, status poll with cache by mtime + options fingerprint)—never by opening the workbook on a timer while Excel holds it.

## 5. Pipeline per new application

```
paste posting (+ optional URL)
  -> Jev call (one request, all questions)
  -> derive: schema fields, direct values, upload hints
  -> schema builder -> selected provider extracts fields
  -> review screen: extracted values (editable) + manual fields
  -> Create: folder name -> mkdir + posting.txt + session.json -> Excel row written
```

Guard: if `is_job_posting` noul < 0.5 the UI warns before continuing (still allowed).
Posting text over ~30k tokens (chars / 3.5 estimate) is truncated for Jev with a warning; Jev's cap is 32k for state + longest question.

## 6. Jev request

`state` is sent as an object: `{ "posting": "<text>" }` (docs prefer named fields over a bare blob). Question keys are internal; they are mapped to Excel columns/values in `questions.py`.

Existence nouls (gate LLM schema fields). Each carries `criteria.true` / `criteria.false` to avoid literal misreads:

| key | instructions | true | false |
|---|---|---|---|
| `has_requisition_id` | The posting states an explicit requisition / job / reference ID. | e.g. "Req ID 12345", "R-98765", "JR0012", "Job ID: 4567" | No such ID; salaries, years of experience or phone numbers do not count |
| `has_organization` | The hiring organization's name can be identified. | Company named anywhere, e.g. "About Shopify", "X is hiring" | Anonymous / agency hides client / no name |
| `has_position_title` | A job title for this role is stated. | A title such as "Software Engineer II" | Only a department or vague description |
| `has_location_country` | A country (or identifiable national location) for the role/office is indicated. | Named country, or city/province that clearly identifies one | No country; vague region only; remote with no geography |
| `has_location_city` | A city/town/metro for the role/office is stated. | "Toronto", "New York, NY", "London office" | Country/province only; remote with no office city |
| `has_compensation` | Pay is stated in numbers. | Salary, hourly rate, range or stipend with numbers | Only "competitive" or nothing |
| `has_deadline` | An application closing date is stated. | "Apply by", "closes on", a date | "Open until filled" or nothing |
| `has_recruiter_name` | A named contact person (recruiter / hiring manager) appears. | A person's name given as contact | No person named |
| `has_recruiter_contact` | Contact details for a person appear. | Email, phone or LinkedIn of a contact | Only a generic careers address or nothing |
| `has_subrole_categories` | Fine-grained technical sub-areas can be inferred. | Stack / responsibilities make specific areas clear | Too generic |
| `has_position_level` | Seniority level is stated or clearly inferable. | "Junior", "Senior", "Intern", "3+ years" | Nothing about level |

Choices (direct-to-Excel candidates):

- `work_mode`: `in_person`, `hybrid`, `remote`, `travel`, `tbd`, `unknown`. `tbd` = posting says it is to be determined / discussed; `unknown` = not mentioned.
- `employment_type`: `full_time` → Permanent Full-time, `part_time` → Permanent Part-time, `contract`, `contract_full_time`, `contract_part_time`, `internship` → Internship Full-time, `internship_part_time` → Internship Part-time, `co_op` → Co-op Full-time, `co_op_part_time` → Co-op Part-time, `temporary`, `freelance`, `unknown`.
- `upload_mode`: `single_document` (resume only), `separate_uploads` (several documents, separate fields), `single_combined_file` (several documents merged into one file), `not_stated`. When Jev returns `not_stated` or no usable answer, the session's upload mode is `separate_uploads`.

Document nouls (pre-fill the Files tab): `requires_cover_letter`, `requires_transcript`, `requires_portfolio`, `requires_references`.

Gate noul: `is_job_posting`.

Thresholds (config, defaults): `noul_include_threshold = 0.35` (a field with noul >= 0.35 goes into the LLM schema; bias toward inclusion since an extra field just returns `null`), `choice_direct_confidence = 0.7` (choice written straight to Excel at or above this; below it the column is added to the LLM schema as an enum), document nouls >= 0.5 pre-tick a document type.

Choices also include `role_category` (18 fixed categories, including Applied AI and Game Engines), classified in a **second** Jev call after subroles are known (state: posting + `subrole_categories`). Game Engines covers roles primarily developing game engines or their core systems. Unlike Work_Mode / Employment_Type, `Role_Category` is **never left blank**: a valid Jev choice is kept even below `choice_direct_confidence`; missing/unknown choice falls back to `Other tech`.

Not sent to Jev or the LLM (manual): `Applied_Date`, `Reapplied_Date` (section 4.1), `Posting_URL`, `Application_Status`, `Outcome`, `Applied_Through`, `Found_From` (`HiringCafe`, `LinkedIn`, `Indeed`, `GCJobs`, `CRA`, `Other`), `Days_Since_Applied` (formula), `Folder` (engine).

## 7. LLM extraction

`llm.extract_provider` selects the provider for new extractions, re-extractions, and Q&A. Existing configs default to Anthropic, which uses the Messages API with `output_config.format`, `claude-haiku-5-5`, and effort `low`. OpenAI uses the Responses API with strict `text.format` JSON Schema, `gpt-6-luna`, and reasoning effort `none`. Each provider has separate extraction and Q&A models, with shared effort, output token limit, and input token warning settings. Usage is stored in `session.json`.

Schema builder: starts from the ordered candidate list below, keeps only fields whose Jev gate passed (plus low-confidence choice columns), marks every property required and nullable, `additionalProperties: false`.

| property | type | notes |
|---|---|---|
| `requisition_id` | string / null | verbatim |
| `organization` | string / null | hiring company, not the job board |
| `position_title` | string / null | verbatim title |
| `location_country` | string / null | common English country name; may be inferred from unambiguous city/province |
| `location_city` | string / null | city / metro as written; null if remote with no office city |
| `compensation` | string / null | verbatim incl. currency and period, e.g. "CAD 80,000-95,000 / year" |
| `deadline` | string / null | `YYYY-MM-DD` if a date is given; else a short phrase like "Open until filled" |
| `recruiter_name` | string / null | |
| `recruiter_contact` | string / null | email / phone / URL |
| `subrole_categories` | array of string | 1-3 fine-grained labels → Excel `Subrole_Categories`; **cap enforced in prompt and truncated to 3 in code** |
| *(Jev choice, not LLM)* `role_category` | enum of 18 | → Excel `Role_Category` (Frontend, Backend, …, Applied AI, Game Engines, Other tech, Non-tech) |
| `position_level` | string / null | free text, one value (Intern, Junior, Senior, ...) |
| `work_mode` | enum (Excel values) / null | only when Jev confidence < 0.7 |
| `employment_type` | enum (Excel values) / null | only when Jev confidence < 0.7 |

System prompt rules: extract only what the text supports; `null` when absent; never invent compensation, deadlines or cities; country may be inferred from an unambiguous city/province; at most 3 subrole labels, one position level; plain ASCII punctuation. Post-processing: trim strings, parse `deadline` to a date when it matches ISO, join `subrole_categories` with `, ` for Excel.

Cost note: ~3k input + ~300 output tokens per posting is well under a cent. The engine warns if any request exceeds ~80k tokens (Haiku's price rises 5x above 100k).

## 8. Naming rules

`sanitize(s)`: Unicode NFKC, trim, spaces -> `-`, drop `<>:"/\|?*` and control chars, collapse repeated `-`, strip trailing `.`/`-`, cap at 60 chars per component. Full path is kept under 200 chars by trimming the title component first.

Folder: `{Requisition_ID}_{Organization}_{Position_Title}_{Date_Created}` (creation date in `YYYY-MM-DD`). Missing components become `null`. If all three leading components are missing: `null_null_null_{Date_Created}_{unix_ts}`. A collision at creation gets `_2`, `_3`, ... Editing or clearing the requisition ID can rename its folder after confirmation. The existing date, suffix, files and Excel row travel with the session. A rename to an occupied name is refused. Explicitly cleared editable cells are saved as Excel blanks.

`{X}` for final files, first available: Requisition_ID; `{Organization}_{Position_Title}`; Organization; Position_Title; Date_Created.

Files:
- Inputs: `{count}_<original-name>.<ext>`, count from 0 in display order; renumbered on reorder.
- Separate finals: `{Candidate_Name}_{DocType}_{X}.<ext>`, DocType in `Resume | ParseeResume | CoverLetter | Transcript | Portfolio | References | Other`. A ParseeResume final is the Resume name with a `Parsee_` prefix (`Parsee_{Candidate_Name}_Resume_{X}.<ext>`, `naming.PREFIXED_FINALS`), so it never collides with the Resume final and neither gets a `-2` suffix. File names containing `parsee` are pre-guessed as ParseeResume.
- Combined: `{Candidate_Name}_{X}.pdf`.
- `Candidate_Name` from config, spaces -> `-` (e.g. `Safwan-Hossain`).

## 9. Excel writer (`excel/tracker.py`)

- Opens the workbook with `openpyxl`, finds table `Applications`, maps columns **by header name** (tolerates reordering).
- Row lookup: match `Folder` column to the session folder; else first empty data row inside the table (row 2 at the start); else append and extend `table.ref`.
- Writes: strings as-is; `Applied_Date` / `Reapplied_Date` / parsed `Deadline` as real dates with `yyyy-mm-dd` format; `Days_Since_Applied` formula `=IF(Applications[[#This Row],[Applied_Date]]="","",TODAY()-IF(Applications[[#This Row],[Reapplied_Date]]="",Applications[[#This Row],[Applied_Date]],Applications[[#This Row],[Reapplied_Date]]))` when the table has Reapplied_Date, else the original `TODAY()-Applications[[#This Row],[Applied_Date]]` form (`tracker.formulas_for`); a write upgrades a row still holding the original formula once the column exists; `Folder` as a relative hyperlink to the subfolder with the folder name as text.
- New-row defaults: `Application_Status = Not Applied`, `Outcome = Pending`.
- Fill-only-empty: a non-empty cell whose value differs is skipped and reported, unless its column is in `force_columns`. A forced column with a blank value clears the cell (formula columns are never cleared). "Re-extract" shows a per-cell diff and writes only approved cells.
- Every row write also runs the Ghosted check (section 4) on that row after the payload is applied, so a Pending outcome on an Applied row whose latest application date is 21+ days old is saved as Ghosted.
- `write_row(new_folder=, session_update=)` renames the row's `Folder` value and hyperlink and runs the session-folder move inside the same save; if either fails, both are rolled back (section 8).
- Save: write to a temp file in the same directory, then `os.replace`. Before every save, copy the current file to `.htp_backup/` (keep last 10).
- Lock: before saving, open the file for `r+b`; on `PermissionError` return HTTP 423, keep the payload in `session.review.pending_write` as `{values, force_columns}` (so the retry overwrites the same columns the user meant to overwrite), UI shows "Close Excel and retry" with a Retry button. Also refuses to run while `~$job_application_tracker.xlsx` exists.
- Read-back: opening a session reads the row and shows Excel's current values (Excel wins).

## 10. Files, conversions, CombinationEngine

Conversions (also exposed as a standalone tool in the UI):
- docx -> pdf: `soffice --headless --convert-to pdf --outdir <tmp>`.
- pdf -> docx: `pdf2docx` (lossy; UI says so).
- pdf -> png/jpg: PyMuPDF, one image per page `{stem}_p{n}.png` at configurable DPI (default 150).
- png/jpg -> pdf: `img2pdf`.

Combine (output is always PDF): every input is converted to PDF into `.converted/` inside the folder if needed (cache reused while newer than the source), merged with `pypdf` in display order, saved as `{Candidate_Name}_{X}.pdf` (re-combining overwrites it). Inputs stay in place. The Files tab shows first-page thumbnails (PyMuPDF, cached in `.thumbs/`; Office files go through the PDF cache), drag-reorder or ▲/▼ (files are renumbered on disk with a two-phase rename; finals' `from` and the combined file's `from_indices` are remapped), doc-type dropdown per file (pre-guessed from the file name: resume/cv, cover, transcript, portfolio, reference), per-file convert buttons `→` + format logo (`pdf` / `docx` / `png` / `jpg` from `frontend/src/img/`; result appended as a new input with the same doc type), **Convert all → PDF** (arrow + `pdf_logo.png`; every non-PDF input → PDF appended as new inputs; `POST .../files/convert-all-pdf`), "Make final" (copy + rename per section 8; re-making replaces the earlier final from the same input), "Make finals" for every typed input, and "Combine → PDF". Files the user drops into the folder by hand are listed as *untracked* and can be adopted as inputs; manifest entries whose file disappeared are flagged as *missing*.

Implementation: `backend/files/convert.py` (conversions, `to_pdf`, `thumbnail`, tool detection), `combine.py` (pypdf merge), `manager.py` (`FileManager`: manifest + disk in sync, `x_for()` = {X} from Excel's row when readable). LibreOffice runs headless with a persistent private profile in `%TEMP%/htp_lo_profile` (first call ~15 s, then ~3 s per document); one process converts one file at a time (previews and Combine can ask together). File names from the API are validated to be plain names inside the folder.

Upload mode (from Jev, user can override; override is remembered as `upload_mode_source = user`): `single_document` / `separate_uploads` -> "Make finals" highlighted; `single_combined_file` -> Combine button highlighted.

## 11. Application questions (Q&A)

Inputs per call: `candidate_context.txt` (read fresh every time; path in config), `posting.txt`, organization + title, previously answered questions (read-only, for consistency), pending questions each with optional `{unit: chars|words, value}` limit.

The selected provider's `qa_model` answers the pending questions in one structured call. It defaults to `claude-haiku-5-5` for Claude and `gpt-6-luna` for OpenAI. The response is `{ answers: [{ id, answer }] }`, with each `id` constrained to the pending question IDs. The system prompt (`QA_SYSTEM`) asks for first-person answers grounded in the candidate context and posting. The engine (`backend/qa/answer.py`) normalizes punctuation and checks character and word limits. It asks once for shorter answers where needed, keeps the shorter result, and sets `question.note` if the answer is still over the limit. Usage accumulates in `qa.usage`.

Operations: add one or several questions (one per line) with optional limit; edit text/limit (editing an answered question keeps the answer and adds a note); type or edit an answer by hand (`model = "manual"`); reorder; delete; Answer pending (all in one call) or Answer one; Regenerate one with optional feedback (previous answer + feedback go into the prompt; previously answered questions are included read-only for consistency); Copy. `answers.md` is regenerated after every change and is downloadable through the files endpoint. Missing or empty `candidate_context.txt` -> HTTP 412 with the expected path; the UI shows a banner with the path and disables the Answer buttons. Token guard as in section 7.

## 12. UI screens

**Chrome (all pages):** the HuntTrackPipe PNG wordmark links to `/`, and browser tabs prefer the PNG favicon with an ICO fallback (asset locations in section 12.2). Excel green/red shows whether the tracker exists, and Jev green/red shows whether the TypeSafe key is configured. Each model provider shows black for a missing key, grey when configured but inactive, and red for an observed credit error while active. An active provider with a configured key and no recorded credit error shows orange for Claude or green for OpenAI. A locked tracker dims the Excel icon and shows an amber banner.

**Back and scroll restoration:** `PageHeader.vue`'s `back` prop shows a **Back** button before the title on New application, Session (including loading/error states), Questions, Convert, and Settings. It calls `router.back()` when vue-router's `history.state.back` records an in-app previous page, else pushes `/`. `router.ts` `scrollBehavior`: back/forward (in-app or browser) waits until the page is tall enough for the saved offset (polling on a timer, not `requestAnimationFrame`, which pauses in background tabs; gives up after 5 s or on user wheel/touch/key/mouse input) and then restores it; same-route navigations (dashboard query changes, folder rename) keep the position; other navigations go to the top. Creating an application replaces `/new` in history, so Back from the new session returns to the page before New application.

The clients record low-credit responses using separate provider markers under `<applications_dir>/.htp_state/` keyed by the credential's SHA-256 fingerprint. OpenAI's `credit_balance_exhausted` error sets its marker. A successful response clears the corresponding marker. The status survives restarts, and the header reads it through its existing two-second local status poll.

Navbar and content share `.page-shell` (80rem maximum width, 1rem side padding). The right-aligned control group is Excel / Jev / Claude / OpenAI / pin, all 20×20px and vertically centered. The pin's right edge aligns with the dashboard table frame as the viewport changes, including when the navbar is pinned.

**Sync dock** (`SyncDock.vue`): hosted by shared `PageHeader.vue` on Dashboard, New application, Session, Convert, and Settings (also Session loading/error states). It is the final control in each page's heading/action row: after New application on Dashboard, after Copy path in Session, at the right edge opposite the title elsewhere. App.vue no longer reserves a side column. Convert keeps its narrower centered form beneath the full-width header. Comparison covers the editable dropdown columns only (`/meta` `editable_option_columns`: Application_Status, Outcome, Applied_Through, Found_From). Minimized = colored chrome only (refresh arrows + green Excel logo | min/max); maximized grows left and down, shifting page actions left and content down without reducing its width with a 300ms transition. It shows per-column diffs (only-in-HTP / only-in-Excel / order / missing DV). Button tone: blue = in sync (still clickable), yellow = differs, grey = locked. Sync pushes all mirrored lists, editable and code-owned, from HTP to Excel (`POST /meta/options/sync`). Distinct from the Dashboard list-refresh control (refresh icon only, no Excel logo).

On each page, sync starts minimized and expands on detected differences. While yellow, it floats at the top right after the action row scrolls out of view, returning inline when that row reappears; expansion state is retained across position changes. Blue panels scroll away normally. A placeholder preserves document height during floating transitions. Floating placement and the visibility threshold account for the pinned navbar height; right alignment uses the viewport content width, excluding the scrollbar.

`PageHeader.vue` accepts a title or custom heading slot plus an `actions` slot. It appends one `SyncDock` after those actions, including on Session loading/error screens. Page actions and the sync controls share the 32px `.toolbar-control` height and aligned top edges; sync/minimize remain separate hit targets within one colored bar. The expanded panel uses an inset outline so its frame does not shift the controls. Page content stays below the header, with no reserved sync sidebar.

1. **Dashboard** - list of application folders with status/outcome read from Excel; icon-only **Refresh** reloads `GET /sessions` (does not sync dropdowns); "New application". A filter row sits between the Applications heading and the table (funnel icon + Organization contains search, case-insensitive; Status / Outcome / Work mode / Role category selects defaulting to All; Clear + “Showing N of M” when any filter is set). Filters are mirrored into the route query (`org`, `status`, `outcome`, `mode`, `role`) with `router.replace`, so Back restores them; a bare `/` (header logo) clears them. Filters affect the table only; metrics still use the full managed session list. Deadline is not a column here. The Applied cell adds `↻ <Reapplied_Date>` beneath the first date, and Days counts from the re-apply date when set. Status, Outcome, Applied, and Days headers/cells are centered; Status/Outcome badges are centered within their cells and their text is centered inside the badges, including wrapped labels. Row colors and the Outcome pie/legend share one resolver; see section 12.1. Metrics at the bottom (`DashboardMetrics.vue`).
2. **New application** - paste posting + URL -> Run -> three panels: Jev results (chips with probability/confidence), extracted fields (editable form; Compensation has a compact **Estimated.** toggle stored only in `session.json`), manual fields (Applied_Date, Posting_URL, Application_Status, Outcome, Applied_Through, Found_From). Dropdowns for Status / Outcome / Applied Through / Found From include **Add…** to permanently grow the list (config + Excel DV). A "Possible duplicate" banner lists matching sessions (section 15); "Create" makes the folder and writes the row, asking for confirmation when a duplicate was flagged (disabled while tracker locked).
3. **Session** - tabs: Overview (Excel read-back, edit row fields, write; edited fields are sent as `force_columns`, so a cleared field blanks its cell; a Requisition_ID change that would rename the folder shows a confirm dialog with the old and new names, then resends with `confirmed_folder` and navigates to the new folder; Posting URL **Open** and **Copy link** controls; Compensation **Estimated.** flag via `PUT /flags`; **Duplicate…** edits identifying fields before creating a new folder dated today, copying posting/Jev/LLM, notes, upload preferences, and the estimate flag, with empty files/Q&A; **Re-extract** shows a per-column diff and applies selected columns using `force_columns`; changes start ticked, except proposals to blank a filled cell), Files (section 10), Questions (section 11; saving/answering/regenerating one question preserves unsaved drafts in other boxes while the panel is mounted), Notes (plain textarea; auto-saves to `session.notes` after a 500 ms typing pause and on blur), Log (raw Jev/LLM payloads of the latest run, usage). **Delete…** (header action) confirms, then calls `DELETE /sessions/{folder}` and returns to the dashboard. **Re-applied…** (header action) opens a panel with a date (default today) and calls `POST /reapply` (section 4.1); it is disabled while the tracker is locked, without a row, Applied_Date or the Reapplied_Date column, after a re-apply, or with unsaved row edits. A re-applied session shows `↻ Re-applied <date> (first applied <date>) · before: <status> / <outcome>` under its title. Save / Retry / Apply / Duplicate / Delete disabled while tracker locked.
4. **Questions** (`/questions`) - read-only compilation of every managed session's `qa.questions` from `GET /questions`, newest application first, each application's questions in saved order (pending included). Card: application link (Organization · Position_Title from the Excel row, else `review.values`; folder) to `/sessions/{folder}?tab=questions` (SessionView opens the tab named by `?tab=`), question, status chip, limit, answered date, note, answer with length vs limit, and **Copy**. Search (question/answer/organization/title, case-insensitive), Organization contains, Status All/Answered/Pending; filters mirror to the route query (`q`, `org`, `status`). No editing; changes appear on reload or the refresh icon. A tracker read error shows a banner and falls back to session values.
5. **Convert** - standalone converter (section 10); nothing is stored. Multi-file drop + **→ PDF** (`POST /files/convert-all-pdf`) downloads one PDF or a zip; already-PDF uploads are passed through.
6. **Settings** - edits `htp.config.json` through `PUT /settings` (partial, deep-merged, validated; `settings()` cache cleared; retargets lock watch); shows key / tracker / candidate-context presence with paths on their own wrapping lines, and a tail of the log file. Dropdown sync uses the shared page-header dock, without a separate Settings sync card.

In Session Overview, **Edit posting** opens the raw posting text in an editor. **Save posting** preserves nonblank input as entered, refreshes `posting.hash` for duplicate detection, and discards any displayed re-extraction diff. The save prompt offers **Re-extract now** to run the enabled providers on the saved text. **Apply** writes the selected differences to Excel.

### 12.1 Dashboard row colors and Outcome chart

[`frontend/src/applicationColors.ts`](../frontend/src/applicationColors.ts) owns both the palette and the priority rules. It imports Tailwind's actual color values; custom Early interest colors live alongside them. `resolveRowColors(row)` returns the normal background, hover background, foreground, and link color. `rowColorStyle(row)` exposes these through CSS custom properties consumed by `DashboardView.vue`.

Apply these rules to the normalized Outcome (`Some interest` is treated as `Early interest`):

| Outcome condition | Status condition | Normal row background | Hover background |
|---|---|---|---|
| Withdrawn or Role Closed | Any | `slate-600` | `slate-700` |
| Ghosted | Any | `stone-300` | `stone-400` |
| Rejected | Any | `red-100` | `red-200` |
| Offer or Accepted | Any | `emerald-100` | `emerald-200` |
| Pending, blank, or Early interest | AI Interview or Video Upload Request | `yellow-100` | `yellow-200` |
| Early interest | Applied or blank | `#E8EEF6` | `#D8E2EF` |
| Pending, blank, or Early interest | Recruiter-Screening | `sky-100` | `sky-200` |
| Pending, blank, or Early interest | Technical Interview | `orange-100` | `orange-200` |
| Pending, blank, or Early interest | Final Round | `violet-100` | `violet-200` |
| Any combination not matched above | Any | White | `slate-50` |

`Not Applied` never sets the row background. Badge warnings (yellow triangles; do not affect row color):

- Status `Not Applied` still shows one warning inside the Status badge.
- Status `Not Applied` + Outcome other than `Pending`, `Withdrawn`, `Role Closed`, or blank: two yellow warnings on the Outcome badge (before and after the text).
- Blank Status + non-blank Outcome: one yellow warning on the Status badge (shown as `—`) and one on the Outcome badge.

Unrecognized outcomes use white even if the status is recognized. Missing rows and blank/unrecognized statuses also fall back to white unless an outcome rule applies. Early interest foreground is `#52647A` on the blue-grey rows; Withdrawn and Role Closed use `slate-50` text and `indigo-100` links (Role Closed is a user-added Outcome; its badge matches Withdrawn's `slate-700`). In the Outcome pie they stay separate slices that share the color, like Offer and Accepted. Other rows use `slate-900` text and `indigo-600` links. Status/outcome badges are styled independently and do not determine the row background.

**Chart grouping:** `outcomeColorBuckets(rows)` calls the same resolver for each application and groups by `(normalized outcome, resolved normal background)`. `DashboardMetrics.vue` uses each bucket's color for both its SVG slice and legend swatch. There is no separate Outcome chart color map. Hover colors affect table rows only.

- Every managed application contributes to exactly one bucket; missing rows are included under `Not set`.
- When an outcome has multiple background colors, labels include the contributing statuses, such as `Early interest — Applied` and `Early interest — Technical Interview`. If several statuses share one bucket, their names are joined with ` / `.
- Rejected has one slice per application status. Applied is labeled `Rejected`, other statuses use `Rejected — <status>`, and a blank status uses `Rejected — No status`. Other single-color outcomes keep their plain label.
- Offer and Accepted remain distinct categories despite sharing the same green.
- Buckets sort by count descending, then label. Slice tooltips show the label and count; subtle outlines keep white slices and legend swatches visible.

**Maintenance:** change the shared palette or `resolveRowColors` once. Do not add separate row priority logic to `DashboardView.vue` or an Outcome palette to `DashboardMetrics.vue`. Update this table when rules change, then run the frontend checks in section 17. Other charts and badges retain independent palettes.

### 12.2 Branding assets

The compact global navbar in `App.vue` is pinned by default. Its top-right icon toggles a fixed header across routes, preserving layout space and scroll position. Unpinning while scrolled animates it upward over 260 ms and hides it until the user returns to the top. At the top, unpinning simply restores normal document flow. Reloading restores the pinned default. Fixed corner icon buttons: top-right (below the pinned navbar) scrolls to the top when the page is scrolled (`Scroll to top`); bottom-right scrolls to the bottom when more content remains below (`Scroll to bottom`). Both animations respect reduced-motion preferences. Header height is observed so the fixed header's placeholder and Sync dock offsets include any Excel-lock banner.

| Asset | Location | Consumer |
|---|---|---|
| Logo PNG | `frontend/src/img/hunttrackpipe-logo.png` | `App.vue` imports it inside the existing dashboard link (`to="/"`) |
| Icon PNG | `frontend/public/favicon.png` | Preferred favicon in `frontend/index.html` |
| ICO | `frontend/public/favicon.ico` | Favicon fallback, with 16–256 px frames |

Vite bundles the imported header logo and copies the public favicon files into the production build. The HTML declares ICO first and PNG last to prefer PNG among supported icons.

### 12.3 Dashboard metrics cards

`DashboardMetrics.vue` computes all 11 cards client-side from the managed sessions returned by `GET /api/sessions`, using their Excel row values and session `created_at`. Unmanaged folders are excluded. Dashboard Refresh reloads this data; there is no separate metrics endpoint or chart library (pies use SVG, bars use CSS). Scrollable pie legends use `ScrollHintPane` + `.scroll-pane`: end padding keeps overlay/classic scrollbars off labels and counts; when content overflows, a bottom fade + chevron (and top fade + chevron when scrolled) signals that the list scrolls — chevrons jump to the top/bottom of the list. Fades stop short of the scrollbar strip so classic track arrows stay solid. Counts are `shrink-0`.

On large screens the grid has three columns, ordered as follows:

| Row | Cards, left to right | Display |
|---|---|---|
| 1 | Total applications · Outcome · Work mode | Session count · pie · pie |
| 2 | Location country · Location city · Role category | Three pies |
| 3 | Subrole categories · Applied through · Employment type + Position level | Pie · horizontal bars · two pies stacked in one card |
| 4 | Status | Two-column-wide card with three calculated statistics above status bars |
| 5 | Application submission count by … (week / month radios; week default) | Full-width: vertical bars (week), horizontal bars (month) |

The grid reduces to two columns at the small breakpoint and one on narrower screens. Status spans two columns wherever available; Application submission count by … spans all three only on large screens.

**Counting and labels:**

- Total applications counts managed sessions, including those without a matching Excel row. Ordinary missing/blank field values appear as `Not set`; Outcome follows section 12.1's shared color grouping.
- Work mode, Role category, Applied through, Employment type, Position level, and Status group by their corresponding Excel field. Role category counts the single `Role_Category` value; Subrole categories uses `Subrole_Categories`. Employment type and Position level share one card (Employment type on top, Position level below).
- Location country/city split free text on semicolons, pipes, slashes, and whitespace-separated `and`, `or`, or `&` (case-insensitive separators). Bare commas are preserved, so `Toronto, ON` remains one label. Subroles split on commas. Parts are trimmed and exact duplicates within each application are removed; label casing and aliases are not normalized.
- Each distinct location/subrole contributes once per application. These pies therefore represent label occurrences, and their summed counts can exceed Total applications. Splitting is for metrics only; it does not rewrite Excel values.
- Location country and Location city show the number of distinct labels identified, excluding `Not set`. Role category and Subrole categories use “N categories defined” for the same distinct-label count (still excluding `Not set`). Blank values still contribute to the pie's `Not set` slice.
- Buckets sort by count descending, then label; Application submission count by … sorts chronologically (`YYYY-MM` for month; month-week buckets for week). Pie proportions use the sum of bucket counts. Bar widths/heights are relative to the largest bucket in that card, not a percentage of all applications.
- Application submission count by … uses session `created_at`, with missing timestamps grouped as `Unknown`, plus one entry on each Reapplied_Date (counted only when Applied_Date is also set); it does not use Applied_Date. A local radio pair switches the grain between **week** (default, leftmost, vertical bars; scrolls horizontally when many weeks) and **month** (horizontal bars). Week buckets are week-within-calendar-month (days 1–7 → W1, 8–14 → W2, …). Week x-axis labels sit below the bars as two horizontal lines (`26-Oct` over `(W1)`), same `text-xs` / slate styling as other metric labels. Hovering a week bar shows a UI tooltip with the period label, application count, day span in that week-of-month bucket, and average applications per day (`count / days`). The chart body keeps a min-height matching the week column layout so switching to month does not shrink the card. The choice is UI-only and is not persisted. Empty datasets show `No applications yet.` and Total applications shows zero.

**Status statistics:** rows participate when `Applied_Date` is present and its first ten characters match `YYYY-MM-DD`, regardless of Application_Status or Outcome. In this card, “sent” means having that date; a defaulted date also qualifies. A valid Reapplied_Date on such a row is a second submission on its own date (in the count, span, busiest day, and organization counts); the caption shows `N sent (M re-applied)`. Total applications adds `· M re-applied` when any exist.

1. **Avg applications / day:** qualifying application count divided by the inclusive calendar span from earliest to latest Applied_Date, including intervening days with no applications. Displayed to two decimal places, with the count and day span beneath it. The span does not extend to today.
2. **Busiest apply day:** date with the largest qualifying count, plus that count; ties choose the earliest date.
3. **Top organizations:** up to three organizations among qualifying rows, with counts; missing organizations are excluded and ties sort alphabetically.

If no dates qualify, the card shows an explanatory message in place of these statistics. Status bars still include all managed sessions.

## 13. Config (`htp.config.json`)

```json
{
  "applications_dir": "JobHunting/Applications",
  "tracker_path": "JobHunting/Applications/job_application_tracker.xlsx",
  "candidate_name": "Safwan Hossain",
  "candidate_context_path": "JobHunting/candidate_context.txt",
  "jev": { "model": "jev-1.13.0", "noul_include_threshold": 0.35, "choice_direct_confidence": 0.7, "doc_noul_threshold": 0.5 },
  "llm": { "extract_provider": "anthropic", "extract_model": "claude-haiku-5-5", "qa_model": "claude-haiku-5-5", "effort": "low", "max_tokens": 2048, "token_warn": 80000 },
  "openai": { "extract_model": "gpt-6-luna", "qa_model": "gpt-6-luna", "effort": "none", "max_tokens": 2048, "token_warn": 80000 },
  "files": { "image_dpi": 150, "soffice_path": null },
  "backups_keep": 10,
  "options": {
    "Application_Status": ["Not Applied", "Applied", "AI Interview", "Video Upload Request", "Recruiter-Screening", "Technical Interview", "Final Round"],
    "Applied_Through": ["Org-Portal", "Indeed", "LinkedIn", "Email", "Workday", "Greenhouse", "AshbyHQ", "UltiPro", "Other"],
    "Found_From": ["HiringCafe", "LinkedIn", "Indeed", "GCJobs", "CRA", "Other"]
  }
}
```

`options` is optional; absent keys use the shipped defaults. The first successful `POST /meta/options/{column}` seeds all four editable lists into the config file.

## 14. API (FastAPI, prefix `/api`)

| Method + path | Purpose |
|---|---|
| `GET /health` | cold-start poll |
| `GET /meta` / `GET /settings` | column lists + resolved dropdown options (+ `editable_option_columns`); key presence, paths; settings also includes `tracker_status` |
| `POST /meta/options/{column}` `{value}` | append to an editable dropdown list (`Application_Status` / `Outcome` / `Applied_Through` / `Found_From`); persists to config; syncs Excel list DV (options still saved if Excel is locked — `excel_synced: false`) |
| `POST /meta/options/sync` | push all mirrored HTP lists (editable + code-owned) into Excel table-body list DVs; 423 if locked |
| `GET /tracker/status?force=` | lock state (`~$` watch + probe), dropdown DV compare vs HTP (`in_sync` / `mismatched` / `locked` / …), and stored `claude_credit_low` and `openai_credit_low` flags. `suggest_sync` indicates unlocked dropdown drift. |
| `GET /sessions` / `GET /sessions/{folder}` | list / load (includes Excel read-back and unmanaged folders) |
| `DELETE /sessions/{folder}` | Session **Delete…** asks for confirmation, then removes the managed application folder and its matching tracker row (folder staged, row deleted, folder restored if the row delete fails). 404 for unknown/unmanaged folders; 423 if the tracker is locked; 409 if files are held open. Returns `{warning}` when the staged folder could not be fully removed. |
| `POST /extract` | posting -> Jev answers + derived + LLM values in one call (`use_jev` / `use_llm` toggles); also returns `duplicates: [{folder, reason}]` |
| `POST /sessions` | create folder + session.json + Excel row (extraction + manual values + row overrides); 409 `DuplicateError` (with `duplicates`) unless `allow_duplicate: true` |
| `POST /sessions/{folder}/duplicate` | clone into a new folder dated today (`{values}` overrides applied before naming); copies posting, Jev/LLM, notes, estimate flag, upload preferences; files/Q&A empty; always allows same posting hash |
| `PUT /sessions/{folder}/flags` | UI-only session flags (not Excel), currently `{compensation_estimated}` |
| `PUT /sessions/{folder}/notes` | free-text Notes tab body (`{notes}`); session.json only |
| `PUT /sessions/{folder}/posting` `{text}` | save nonblank raw text to `session.json` and `posting.txt` and recompute the duplicate hash |
| `PUT /sessions/{folder}/row` | write edited fields; body `{values, force_columns, confirmed_folder?}` — `force_columns` overwrite (blank clears), others fill-only-empty. A forced Requisition_ID change, or filling an empty one, that changes the folder name returns 409 `{detail: {rename_to}}` until `confirmed_folder` equals that name; then the folder move, Excel Folder link, and session.json update happen together. Returns `{folder, report, row}` (`folder` is the new name after a rename) |
| `POST /sessions/{folder}/reapply` `{date?}` | mark the one re-apply (section 4.1): forces Reapplied_Date (default today), Status Applied, Outcome Pending; stores `session.reapply`. 400 without the column / row / Applied_Date or for a date before Applied_Date; 409 if already re-applied; 423 if locked. Returns `{folder, report, row}` |
| `POST /sessions/{folder}/row/retry?confirmed_folder=` | flush `review.pending_write` (`{values, force_columns}`) after Excel is closed; same 409 `rename_to` flow and response as `PUT /row` |
| `POST /sessions/{folder}/reextract` `{use_jev, use_llm}` | run extraction again on the stored posting; returns `{extraction, row, diff:[{column, current, proposed, changed}]}` over the extracted columns; writes nothing to Excel, replaces `jev`/`llm` in session.json |
| `GET|POST /sessions/{folder}/files` | manifest view (`FilesView`: files, upload mode, required docs, untracked, missing, `x`, tools) / multipart upload (`files[]`) |
| `PUT .../files/order` `{order}` · `PUT .../files/{idx}` `{doc_type}` · `DELETE .../files/{idx}` | reorder (renumbers on disk), set doc type, delete input |
| `POST .../files/{idx}/convert` `{target}` | convert one input; result appended as new input(s) |
| `POST .../files/convert-all-pdf` | convert every non-PDF input to PDF; results appended as new inputs |
| `POST .../files/final` `{indices?}` · `POST .../files/combine` `{indices?}` · `DELETE .../files/output/{name}` | make finals (default: all typed) / combine (default: all) / delete a final or the combined PDF |
| `POST .../files/adopt` `{name}` · `PUT .../files/upload-mode` `{upload_mode}` | adopt an untracked file / override upload mode |
| `GET .../files/thumb/{name}?width=` · `GET .../files/download/{name}?inline=` | first-page PNG / file download or inline open |
| `GET /files/tools` · `POST /files/convert` (multipart `file` + `target`) · `POST /files/convert-all-pdf` (multipart `files`) | tool availability / standalone converter / multi-file → PDF (zip when >1; PDFs passed through) |
| `GET /questions` | read-only index across sessions: `{items: [{folder, created_at, organization, title, question}], tracker_error}`; newest session first; organization/title from Excel, else `review.values` |
| `GET /sessions/{folder}/qa` | `QAView`: questions, usage, context-file presence + path, `answers.md` presence, org/title |
| `POST .../qa/questions` `{questions:[{text, limit?}]}` · `PUT .../qa/questions/order` `{order}` · `PUT .../qa/questions/{qid}` `{text?, limit?, clear_limit?, answer?}` · `DELETE .../qa/questions/{qid}` | manage questions; `answer` = manual answer |
| `POST .../qa/answer` `{ids?}` · `POST .../qa/regenerate/{qid}` `{feedback?}` | answer pending (or given ids) in one call / redo one with feedback |
| `GET/PUT /settings` | config view / partial update `{config}` written to `htp.config.json` (400 with field names on validation error) |
| `GET /logs?lines=` | tail of `Applications/.htp_logs/htp.log` (1-2000 lines) |

LLM/Jev failures return HTTP 502 with the provider message (as in Resumate); Excel lock returns 423; duplicate posting 409 (`type: "DuplicateError"`); folder rename awaiting confirmation 409 (`detail.rename_to`); rename to an existing folder 409; conversion failures and invalid file operations 400; missing files 404; uploads over 50 MB 413; missing candidate context 412.

### Logging

`logs.setup_logging(cfg)` attaches a console handler and a `RotatingFileHandler` (2 MB x 5) at `<applications_dir>/.htp_logs/htp.log` to the `htp` logger; modules log under `htp.jev`, `htp.llm`, `htp.tracker`, `htp.pipeline`, `htp.files`, `htp.qa`, `htp.api`. Provider calls log the model, tokens, duration, and attempts. Tracker writes log the row and the columns written, skipped, or forced. Lock refusals, duplicate refusals, file operations, and Q&A runs are logged at INFO. Provider failures use WARNING or ERROR. The CLI logs to the same file with a quiet console. The API never logs posting text, candidate context or answers.

## 15. Edge cases

- Posting pasted twice: `duplicates.find_duplicates()` compares the normalised posting hash (`posting.hash` in session.json; computed on the fly for older sessions) and the extracted Requisition_ID (+ Organization when both have one) against every session. `POST /extract` reports hits; `POST /sessions` refuses with 409 unless `allow_duplicate`; the UI shows a banner and asks for confirmation. The CLI has `--allow-duplicate`.
- Same role, different requisition (intentional second application): use Session **Duplicate…**, change `Requisition_ID` (and any other fields) in the panel, then Create. Folder name uses the new values + today's date; the original session is untouched. `POST /sessions/{folder}/duplicate` always sets `allow_duplicate`.
- Re-extraction: `POST /sessions/{f}/reextract` never writes; the diff is computed against the Excel row (falls back to `review.values` when the workbook is unreadable) and applied by the user through `PUT /row` with `force_columns`.
- Jev 429/529: SDK backoff; surface after 3 attempts.
- LLM returns a value for a field Jev gated out: impossible by construction (field not in schema).
- Role categories > 3 or empty: truncate / `null`.
- Deadline not ISO: stored as text; `Days_Since_Applied` unaffected.
- Folder exists but no `session.json` (manual folder): listed as "unmanaged", can be adopted.
- Tracker headers changed: writer fails fast with the missing header name.
- Tracker without `Reapplied_Date`: everything else works; the field is hidden in the Session form and **Re-applied…** explains the migration command.
- Excel list DV uses spaces after commas: stripped on read so HTP vs Excel compare is not a false mismatch.
- Orphan `~$…xlsx` after an Excel crash keeps the UI in locked state until the lock file is removed.

## 16. Implementation order

1. ✅ **Core, no UI**: config, naming, session store, Jev client + questions, schema builder, Claude client, Excel writer; a small CLI (`python -m backend.run --posting file.txt`) to validate end to end.
2. ✅ **Webapp**: Dashboard, New application, Session Overview (tracker-row editor, pending-write banner + retry, posting text, Jev/LLM log). Files and Questions were completed in steps 3 and 4; Notes and application duplication are also available.
3. ✅ **Files**: conversions, combine, thumbnails, reorder UI, standalone `/convert` page.
4. ✅ **Q&A**.
5. ✅ **Hardening**: committed `tests/` (pytest, offline), re-extract diff, duplicate detection, logs, Settings page. Backups and the lock flow were already in place from step 1-2.

## 17. Tests

### Backend

```powershell
python -m pytest
```

Run from the repo root with the venv active. `tests/conftest.py` points `HTP_CONFIG` at a scratch config before `backend` is imported and gives every test a fresh Applications dir, a synthetic tracker (22 headers, table `Applications`, seed row with the formula) and a candidate-context file under `tmp_path`. Jev and Claude are never called: `test_jev_schema.py` feeds synthetic answers to `derive()`, `test_qa.py` uses a scripted fake client, and `test_api.py` monkeypatches `extract` / `selected_client` in the routers (or the `anthropic` / `openai` SDK constructors) and drives the API through `TestClient`. LibreOffice is not required (PDF/PNG only).

### Sandbox (running app, no real data or paid calls)

```powershell
npm run sandbox               # UI http://localhost:5280, API :8110, fake providers :8111
npm run sandbox -- --smoke    # start, run the main flows through the API, stop
npm run sandbox -- --stop     # stop one left running in the background
```

`scripts/dev/sandbox.py` builds a synthetic tracker and sample applications in `%TEMP%\htp_sandbox` (rebuilt on each start unless `--keep`), then runs uvicorn and Vite against them with `HTP_CONFIG`, `HTP_API_PORT`, `HTP_UI_PORT` and `HTP_VITE_CACHE` set. `--provider openai` selects the other provider. The API runs without reload, so restart after backend edits; Vite reloads frontend edits itself. Killing only an outer shell (npm) can leave it running on Windows: use `--stop`.

`scripts/dev/fake_providers.py` answers the Jev, Claude and OpenAI HTTP calls, so the real clients run unchanged (`jev.base_url` in the sandbox config, `ANTHROPIC_BASE_URL` / `OPENAI_BASE_URL` and dummy keys in the environment). Answers come from pattern matching on the posting: they check plumbing, not model quality. Markers in a posting or question force `[[fail:jev]]`, `[[fail:llm]]`, `[[credit]]`, `[[slow:8]]` and `[[long]]` (answers over their limit). A locked tracker is simulated by creating `~$job_application_tracker.xlsx` next to the sandbox tracker.

### Browser tests

```powershell
npm --prefix frontend run test:e2e
```

Playwright tests in `frontend/e2e/` cover the main screens: extract and create, duplicates, dashboard filters, row edits, folder rename, re-apply, delete, the locked tracker, provider errors, files, questions, notes, the converter and settings. They start their own sandbox (UI :5290, API :8120, fakes :8121, data in `%TEMP%\htp_e2e`), so `npm run dev` and `npm run sandbox` can stay running. They drive the installed Edge (`HTP_E2E_CHANNEL=chrome` for Chrome), so no browser is downloaded, and need LibreOffice. Failure screenshots and traces go to `frontend/test-results/`.

The tests share one sandbox and run one at a time; a test that changes data makes its own application with the `newApplication` fixture. A page error, console error or unexpected 5xx response fails a test. A test for a bug that is known but not yet fixed goes in as `test.fail`, so the suite stays green until the fix.

### Frontend

Run from the repo root with Node 22.18+ and frontend dependencies installed:

```powershell
npm --prefix frontend run test:colors
npm --prefix frontend run build
```

`test:colors` runs `frontend/tests/applicationColors.test.mjs` using Node's built-in test runner and TypeScript support. It checks Early interest/status precedence, final-outcome overrides, mixed-color outcome splitting, count preservation, legacy label merging, empty/unknown inputs, and row/chart agreement after a status change. These tests require neither the API nor a live tracker.

`build` runs `vue-tsc -b` followed by `vite build`; `npm --prefix frontend run typecheck` runs only the TypeScript check. The bundle is written to `frontend/dist/`.
