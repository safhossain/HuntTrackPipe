# Agent-facing text inventory (2026-12-14)

Sizes are the working tree before pruning. Classes: **R** restates code or types (delete). **E** mechanically enforceable (convert, then delete the prose). **J** irreducible judgment (keep only if short). **S** stale: contradicts the code.

| File | Bytes | Loaded how | R | E | J | S |
|---|---:|---|---:|---:|---:|---:|
| `CLAUDE.md` | 3,800 | Claude Code: always | 9 | 9 | 10 | 0 |
| `.cursor/rules/current-context.mdc` | 14,082 | Cursor: always; Claude Code: never auto-loaded | ~70 | 3 | 6 | 2 |
| `.cursor/rules/project-goal.mdc` | 5,850 | Cursor: always | 14 | 2 | 15 | 1 |
| `.cursor/rules/backend-conventions.mdc` | 3,197 | Cursor: `backend/**/*.py` | 11 | 8 | 7 | 0 |
| `.cursor/rules/frontend-conventions.mdc` | 2,999 | Cursor: `frontend/**` | 11 | 7 | 4 | 0 |
| `docs/DESIGN.md` | 64,056 | On demand (linked from CLAUDE.md) | ~230 | ~20 | ~35 | 2 |
| `README.md` | 19,904 | On demand; human setup and usage doc | (out of scope: human-facing, kept as a constant in every condition) | | | |
| `prompt.txt` | 9,704 | Tracked by mistake (listed in `.gitignore`): the original build prompt | historical | | | |

No `AGENTS.md`, skills, `.claude/` or other agent text exist in the repo. Agent text is 93,984 bytes in total; with the README and `prompt.txt` it is 123,592.

## Claims by group

### CLAUDE.md
| Claim | Class | Disposition |
|---|---|---|
| One-line product summary | J | keep (orientation, 1 line) |
| "Don't read the whole codebase; use the map" | J | dropped in B/C (the eval decides) |
| Commands table (pytest, typecheck, colors, smoke, e2e, sandbox, stop) | E | `npm run check` runs pytest + typecheck + colors + conventions; the table shrinks to 3 lines |
| "Never: JobHunting/, .env, real calls, ports 8010/5180, commit" | J | keep (safety; can't be fully enforced, because Bash can still `cat .env`) |
| Map table (area → path → DESIGN section) | R | dropped in B/C (paths are discoverable; the eval decides) |
| Excel owns row values; session.json owns the rest | J | keep in B (architecture) |
| Columns by header; fill-empty-only; force_columns; forced blank clears | E | already tested: `test_fill_only_empty_then_force`, `test_ensure_columns_appends_headers`, `test_clear_and_rename_requires_exact_confirmation` |
| Check the lock before disk; keep 423 / pending_write | E | already tested: `test_locked_tracker_leaves_no_folder`, `test_locked_tracker_sets_pending_write_and_retry` |
| Never log posting / context / answers | E | **new** `test_logs_never_contain_posting_context_or_answers` |
| session.json only through `SessionStore.update` | E | **new** `test_routers_change_sessions_only_through_store_update` + existing `test_slow_requests_keep_what_was_saved_meanwhile` |
| New column touches columns.py, tracker.py, fixtures, client.ts, views, migration | E/J | **new** `test_tracker_column_registry_matches_synthetic_tracker` (columns.py ↔ fixtures); the rest is kept as a procedure in B's DESIGN |
| "More conventions: .cursor/rules/…" | R | pointer, dropped |
| Done means: tests + typecheck | E | `npm run check` + CI workflow `.github/workflows/check.yml` |
| Done means: e2e for UI changes; DESIGN in sync; say what wasn't verified | J | keep |

### backend-conventions.mdc
| Claim | Class | Disposition |
|---|---|---|
| Text I/O uses `encoding="utf-8"` | E | **new** `test_text_io_declares_utf8_encoding` (AST; `backend/` + `scripts/` are already clean) |
| Atomic temp file + `os.replace` | R | restates `tracker._save` / `SessionStore.save` |
| Import heavy SDKs lazily | E | **new** `test_provider_sdks_are_imported_lazily` |
| Never read `.env`; keys via `config.api_key` | E/J | **new** `test_only_config_loads_dotenv`; "never print .env" stays in Never |
| Jev endpoint, pinned model, state shape, truncation | R | restates `jev/client.py`, `config.py` |
| Nouls carry criteria.true/false | E | **new** `test_jev_nouls_carry_true_and_false_criteria` |
| High means yes; no negated duplicates; Jev bad at math | J | kept in B's DESIGN ("Limits of the outside tools") |
| New question → QUESTIONS + EXISTENCE/CHOICE_COLUMNS + derive | E/J | **new** `test_jev_question_mappings_point_at_real_questions_and_columns`; the procedure stays in B |
| Haiku model id, Messages API, output_config, effort | R | restates `llm/client.py` |
| No temperature/top_p/top_k | E | **new** `test_claude_requests_send_no_sampling_parameters` |
| No maxItems; minItems 0/1; required + nullable; additionalProperties false | E | existing `test_schema_is_strict_and_ordered` + **new** `test_extraction_and_qa_schemas_are_structured_output_safe` (recursive, covers the QA schema too) |
| Pricing 5x above 100k; token_warn | J | kept in B (external fact) |
| Provider selection, OpenAI Responses details | R | restates `selected_client` |
| Excel: by header, fill-only, dates, formula, hyperlink, check_writable | R/E | covered by `test_tracker.py` / `test_pipeline.py` |
| openpyxl drops charts | J | kept in B |
| DV table-body only, parse strips items, multi-col spans | R/E | covered by `test_sync_list_validations_by_header`, `test_parse_list_formula_strips_excel_spaces` |
| Lock via `~$`; don't poll load_workbook while locked | J | kept in B |
| Don't rewrite columns.py from the API | J | covered by the "dropdown vocabulary" decision in B |

### frontend-conventions.mdc
| Claim | Class | Disposition |
|---|---|---|
| Stack list | R | `package.json` |
| No chart library | E | **new** conventions test "no chart library" |
| cleanPostingText display-only | E | **new** conventions test "cleaned posting text is display and Copy all only" |
| Icons in `src/img/`; SyncDock vs Refresh distinction | R | restates components |
| `.page-shell`, 20×20 controls, pin row, toolbar-control 32px, inset ring, float rules | R | restates CSS/components (visual; e2e screenshots would be the enforcement) |
| Add… only for `editable_option_columns`; don't hard-code | E | **new** conventions test |
| Non-dashboard pages pass `back`; PageHeader on every route | E | **new** conventions test |
| Only PageHeader hosts SyncDock; no side column in App.vue | E | **new** conventions test |
| Filters in the route query; scroll via `scrollBehavior`; no per-view caches | J/R | e2e `dashboard filters` covers the query; the rest is judgment, dropped |
| Run vue-tsc then exercise in the browser; Cursor browser can't pick files | E/S | `npm run check`; the Cursor note is tool-specific and stale for Claude Code |
| Port 5180, strictPort, no second dev server | E | **new** conventions test "dev UI keeps port 5180" |

### current-context.mdc (always applied in Cursor)
A dated changelog of what was built. About 95% restates code or `git log`. Judgment worth keeping (it moved to B's DESIGN "Decisions"): one re-apply only; previous status is history only; the Questions page is read-only with no grouping; keep Pending and Ghosted. Stale: its "Testing conventions" tell agents to hand-build `%TEMP%\htp_ui` and to run `cd frontend && npx vue-tsc --noEmit`. The sandbox and `npm run check` replace both. "Next (ideas)" is the user's roadmap: it isn't agent instruction, and README's Roadmap covers it.

### project-goal.mdc (always applied in Cursor)
The overview and repo layout restate README and the file tree; the layout's `api/` list is out of date. "Key decisions (do not change without asking)" is the one irreducible block, and it moved, deduplicated, to B's DESIGN "Decisions".

### docs/DESIGN.md
Sections 2 (stack), 3 (repo layout), 4 (session.json example), 5, 6 (the Jev question table, copied from `questions.py`), 7, 8, 9, 10, 11, 12 (UI walkthrough), 12.1 (color table, mirrored by `applicationColors.ts` + `test:colors`), 12.2, 12.3 (metrics rules), 13 (config example), 14 (API table, served by FastAPI at `/docs`), 16 (history) and 17 restate code, config, tests or git history. Stale: section 2 says Jev uses `typesafe-sdk`, but `backend/jev/client.py` is plain `httpx`. Section 3 lists `img/hunttrackpipe-logo.png` under "assets" while describing a partial tree. What remains (decisions, limits of the outside tools, procedures) is B's 7 KB `docs/DESIGN.md`. Metric counting rules (12.3) restate `DashboardMetrics.vue`, which has no unit tests. They are the one large block where the prose is the only check, so a follow-up should be tests, not more prose.
