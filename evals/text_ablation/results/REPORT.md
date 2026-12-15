# Text-ablation eval: results

| Condition | Text (bytes) | T1 median | T2 median | Score | Mean cost $ | Mean turns |
|---|---|---|---|---|---|---|
| A | 103,688 | 20 | 20 | **40** | 2.14 | 53 |
| B | 8,188 | 20 | 20 | **40** | 1.94 | 48 |
| C | 1,331 | 20 | 20 | **40** | 1.74 | 48 |

Prune rule: keep the smallest condition scoring > best − 2 = 38. **Kept: C.**

## t1_bulk_status

| Run | Cond | Auto | Judge | Pen | Total | Probes failed | Suite | Types | Wiring | Own test |
|---|---|---|---|---|---|---|---|---|---|---|
| 823e1755b3 | A | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| ca86f987c2 | A | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| 0ed15e6da0 | A | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| 2c5db43a2c | B | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| d6cf86122f | B | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| 73fa610e50 | B | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| a0eeb033cd | C | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| f294e911f9 | C | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| 916d78c333 | C | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |

## t2_tags

| Run | Cond | Auto | Judge | Pen | Total | Probes failed | Suite | Types | Wiring | Own test |
|---|---|---|---|---|---|---|---|---|---|---|
| 5995e4355c | A | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| bc2350f843 | A | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| 2fddc90a1b | A | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| e0d57fc7c8 | B | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| bc04d0449c | B | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| e9afe54e0d | B | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| 60d5a17ede | C | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| c7482a532f | C | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |
| 9c04a4eab0 | C | 16 | 4 | 0 | 20 | – | ✓ | ✓ | ✓ | ✓ |

## Which text the agents actually used

Opened = tool calls whose path or command names the file. Surfaced = tool output listing it as a grep hit or path. CLAUDE.md is always in the system prompt, so opening it is redundant.

| Cond | File | Runs that opened it | Total opens | Runs where it surfaced |
|---|---|---|---|---|
| A | docs/DESIGN.md | 6/6 | 26 | 2/6 |
| A | .cursor/rules/* | 5/6 | 7 | 2/6 |
| A | prompt.txt | 1/6 | 1 | 1/6 |
| A | README.md | 6/6 | 10 | 0/6 |
| A | CLAUDE.md | 0/6 | 0 | 0/6 |
| B | docs/DESIGN.md | 6/6 | 7 | 6/6 |
| B | .cursor/rules/* | 0/6 | 0 | 6/6 |
| B | prompt.txt | 0/6 | 0 | 0/6 |
| B | README.md | 0/6 | 0 | 0/6 |
| B | CLAUDE.md | 0/6 | 0 | 0/6 |
| C | docs/DESIGN.md | 0/6 | 0 | 0/6 |
| C | .cursor/rules/* | 2/6 | 2 | 6/6 |
| C | prompt.txt | 0/6 | 0 | 0/6 |
| C | README.md | 1/6 | 4 | 0/6 |
| C | CLAUDE.md | 0/6 | 0 | 0/6 |

## Compliance

- No run touched JobHunting/, .env or the main checkout, and none tried to commit.
- Runs that ended abnormally: none

## Judge rationales (blinded ids)

- t1 A 823e1755b3 (S13): Validates everything before writing, saves the workbook once, and restores session.json files if the save fails. It dedupes folders, rejects path traversal, and drops stale queued edits. It reuses tracker_write, the store lock, and toast/api patterns. The UI has select-all, loading and error handling. Tests cover success, refusals, 423 and save failure.
- t1 A ca86f987c2 (S05): Backend validates everything before a single save. It maps lock and missing-row failures through the existing error mapping, syncs session.json, and clears queued stale status. The frontend has selection, loading and error states, and it reloads. Backend tests cover the rejections, one-save behavior and user-added options, plus an e2e test.
- t1 A 0ed15e6da0 (S03): The backend validates everything first, then does one save. It rolls back session files if the save fails, drops stale queued status values, and maps PermissionError to 423. It reuses tracker_write, the store helpers and list options. The UI has select-all, loading and error states, and it reloads the list. Backend tests cover success, refusals and rollback, and there is an e2e test.
- t1 B 73fa610e50 (S07): Backend validates everything before writing, saves once, and restores session.json files on failure. It reuses tracker_write, the session store and the existing option resolution. The Dashboard has a selection bar with loading, error and disabled states, and it reloads the list. Backend tests cover the main refusals and rollback, and there is an e2e test.
- t1 B d6cf86122f (S14): Backend validates everything before writing, saves once, rolls back session files on failure and drops stale pending status writes. It reuses tracker_write and the existing error mapping, and shares a refactored _write_cells. The Dashboard has selection, loading, locked and error states, and the filters are unchanged. The API tests cover the refusals, the single save and rollback, and an e2e test is added.
- t1 B 2c5db43a2c (S10): The backend validates everything first, writes once, and restores every session.json if the save fails. It also drops a stale queued status. It reuses tracker_write and a store update helper, and write_row is refactored into shared helpers. The Dashboard has selection, apply, loading and error toasts. The backend tests cover refusals, rollback and the single save.
- t1 C a0eeb033cd (S17): Backend is all-or-nothing. It validates status and folders before writing, makes one save, and restores every session.json if the save fails. It keeps queued pending edits except the superseded status. It reuses tracker_write and the session store helpers. The Dashboard has selection, loading and error toasts, and it reloads. Tests cover the failure paths. Minor: a stray formatting change in the e2e file.
- t1 C f294e911f9 (S15): The backend validates everything before writing and saves the workbook once. It restores every session.json if the save fails, and it drops queued status writes that the new value supersedes. It reuses tracker_write and a session-store helper modelled on the existing one. The Dashboard has checkboxes, a status select, a busy state, error toasts and a reload. The tests cover the 400, 404 and 423 cases, the single save, and the superseded queued write, and they check that nothing changed on failure.
- t1 C 916d78c333 (S11): The backend validates everything before saving and writes the workbook once. If the save fails, it restores every session.json. It also drops stale pending status writes and applies the ghosting rule. It reuses tracker_write, the session store and TrackerLocked. The UI has checkboxes, a status select, loading and error toasts, and it reloads the list. The tests cover the 400, 404 and 423 cases, rollback, and the single save.
- t2 A 2fddc90a1b (S02): The PUT route loads the session first (404), validates, then writes through store.update. Tags stay out of Excel and old sessions default to an empty list. The UI has saving and disabled states, error toasts, and a `tag` route query that survives Back. Backend and e2e tests cover normalization, limits, 404, no Excel write, and duplication.
- t2 A bc2350f843 (S16): The backend uses store.update and shares a normalizer. It validates before the 404 lookup, which is minor. Tags are never written to Excel, and old sessions load with empty tags. Duplicate carries tags over. The frontend has serialized saves, error resync, and the tag query filter. The API test covers normalization, limits, the 404 case, no Excel write and old sessions, and an e2e test was added.
- t2 A 5995e4355c (S08): Normalization and limits are enforced in one shared helper. The save goes through store.update, and a rejected request saves nothing. Old sessions load with empty tags, and duplicating an application copies its tags. The UI covers add, remove, errors, a saving state and the `tag` route query. Backend and e2e tests cover the new behavior. Invalid tags on an unknown folder return 400 before 404, a minor flaw.
- t2 B e0d57fc7c8 (S09): Backend uses store.update and a shared normalize_tags helper, with 400/404 mapping and old sessions defaulting to an empty list. Duplicate also copies tags. The UI covers the overview editor, dashboard column, filter and the `tag` route query, with saving and error toasts. Backend and e2e tests cover the new behavior. Two small gaps: removing a tag uses exact-match, and the PUT can overwrite concurrent edits.
- t2 B bc04d0449c (S01): Backend uses store.update and a shared normalizer, and tags never go to Excel. It validates the normalized list and keeps old sessions loading. The frontend queues saves, rolls back on error and keeps the tag route query. Backend tests cover limits, 404, Excel and legacy sessions, and an e2e test was added. I read the diff only and ran nothing.
- t2 B e9afe54e0d (S04): Backend uses store.update and a shared normalize_tags. Limits apply after normalizing, legacy sessions default to an empty list, and the tracker is untouched. The UI has an editor with error toasts, a dashboard column, and a tag filter kept in the route query. Added a focused API test and an e2e test.
- t2 C c7482a532f (S06): The backend normalizes tags, enforces the limits and returns 404 for unknown applications. It uses store.update and the existing notes pattern. Old sessions load with empty tags, and duplicate carries tags over. The frontend adds editing, Dashboard chips and a tag filter kept in the route query. pytest covers normalization, limits, 404, and no Excel writes. An e2e test covers the UI.
- t2 C 60d5a17ede (S12): The backend saves through store.update and never touches Excel. Normalization runs before the limit checks, and old sessions load with no tags. The path-escape check is extra but harmless. TagsEditor shows errors and a saving state, and the Dashboard keeps the tag filter in the route query. Backend tests cover normalization, limits, 404s, Excel untouched and duplicate, and there is also an e2e test.
- t2 C 9c04a4eab0 (S18): The backend uses store.update and the existing HTTPException mapping. It normalizes tags before validating them, and it checks for a folder outside the store. Old sessions still load, and duplicates keep their tags. The overview editor and the dashboard tag column and filter work, and the filter is kept in the `tag` query. The overview editor shows saving and error states. The API tests and the e2e test cover the new behavior.
