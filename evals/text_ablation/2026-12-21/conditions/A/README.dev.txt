### Maintenance scripts

Bulk changes to real applications run from `scripts/maint/`. Each script previews by default and changes nothing until you pass `--apply`. Each also takes the same session lock as the app, so it is safe to run while `npm run dev` is up. Deletions go to the Recycle Bin.

> npm run py -- -m scripts.maint.purge_inputs --outcome Ghosted
> npm run py -- -m scripts.maint.purge_inputs --outcome Ghosted --apply

> npm run py -- -m scripts.maint.export_rows --column Compensation --posting --out <scratch>/rows.json
> npm run py -- -m scripts.maint.export_rows --diff

`export_rows` is read-only (Excel may stay open): every application's tracker row, its `session.json` values and optionally the posting text, as JSON. Start a survey of a column with it; `--diff` lists the cells where Excel and `session.json` disagree, the check to run after a bulk change. Its output holds personal data, so write it outside the repo.

`purge_inputs` deletes the uploaded files (inputs) of every application with that tracker Outcome. It keeps final files, the combined PDF and untracked files. `npm run py` puts the repo on `PYTHONPATH`, so a one-off script saved anywhere can `import backend`. A one-off script that writes `session.json` should go through `SessionStore.update`, which holds the lock. The tests and the sandbox set `HTP_NO_RECYCLE=1`, so their deletes are permanent and never fill the Recycle Bin.

Run a script that changes many applications through `bulk_edit`, which rehearses it on a copy first:

> npm run py -- -m scripts.maint.bulk_edit --allow Posted_Date -- <scratch>/fill_dates.py --apply
> npm run py -- -m scripts.maint.bulk_edit --allow Posted_Date --real -- <scratch>/fill_dates.py --apply

It compares everything before and after (cell values, links, styles, dropdowns, the table itself, `session.json`, files), opens the changed copy in Excel, and fails on any change not named with `--allow`, `--allow-session` or `--allow-file`. The first command never writes the real data. With `--real` (Excel and the app closed) a clean rehearsal is followed by one backup in `.htp_backup/pre-<script>_<time>/`, the real run, and a check that it did exactly what the rehearsal did.

`npm run py -- -m scripts.maint.check_excel [file]` answers one question: does real Excel open the tracker without offering to repair it? openpyxl, and so the tests, accept files Excel rejects. It opens a temporary copy in a hidden Excel of its own. Its test starts Excel, so it only runs with `HTP_TEST_EXCEL=1`.

### Adding or standardizing a tracker column

`scripts/one_time/` holds migrations that change the tracker's layout or rewrite a column once; `scripts/maint/` holds tasks you may run again. Both preview by default and write only with `--apply` (the oldest one-time scripts predate this and use `--dry-run`). `migrate_compensation.py` is the worked example of the whole path:

1. Survey: `export_rows` with `--posting` for the column and the posting text.
2. Code: the column goes in `backend/columns.py` and `HEADERS` in `scripts/dev/fixtures.py` together (`tests/test_rules.py` fails until both match); dropdown values go in `DEFAULT_OPTIONS` and `LIST_SYNC_COLUMNS`; number columns in `NUMBER_COLUMNS` (`backend/compensation.py`) get the number format and validation; map the column to its migration command in `MIGRATIONS` (`backend/excel/tracker.py`) so a write to an unmigrated tracker names it.
3. Migration: `Tracker.add_columns([ColumnSpec(...)])` appends the columns (style copied from a `like` column, refuses if the cells to the right are in use). Fill rows with `Tracker.write_row(..., session_update=store.update_with_workbook(...))`, so Excel and `session.json` change in one save under the session lock. Every write keeps a rolling backup (`backups_keep`), so a bulk script also copies the tracker once to `.htp_backup/pre-<script>_<time>.xlsx` first. Corrections that name real applications go in a JSON file passed to the script (`--fixes`), not in the repo; keep the file next to that backup.
4. Run it through `bulk_edit` (above), allowing only the columns it is meant to change.
5. Verify: `export_rows --diff`, then re-run the script and check it plans no writes.

### Location columns

`Location_Country`, `Location_Region`, `Location_City` and `Location_Raw` say where a role can be done from; [`backend/locations.py`](backend/locations.py) defines them. Countries are English names (`Worldwide` for remote-from-anywhere), regions are two-letter province / state codes (blank: no restriction within the country), cities are every city you could be based in (blank for remote roles unless you must live near one). Several values are joined with `; `, primary first, e.g. `Toronto; Montreal; Ottawa`. `Location_Raw` is the posting's location line, word for word, where exclusions such as "except Saskatchewan" live.

Typing in Excel is lenient: the app reads `USA / Canada`, `Ontario` or `Montréal, Québec` and writes them back in the canonical form the next time it saves that cell; a value it does not know is kept as typed. `scripts/one_time/standardize_locations.py` added Location_Region / Location_Raw and rewrote the old cells.

### Dashboard colors and Outcome chart

[`frontend/src/applicationColors.ts`](frontend/src/applicationColors.ts) is the shared source for row colors and priority rules. Withdrawn, Role Closed (same dark slate as Withdrawn; a user-added outcome), Ghosted (stone grey), Rejected, Offer, and Accepted override status. AI Interview or Video Upload Request with Pending, blank, or Early interest is yellow; Early interest + Applied (or blank status) is blue-grey. Not Applied never sets the row color. Badge warnings (independent of row color): Not Applied on the Status chip; Not Applied with an Outcome other than Pending, Withdrawn, Role Closed, or blank gets two yellow warnings on the Outcome chip; blank Status with a set Outcome gets one yellow warning on each chip. Otherwise Pending/blank/Early interest outcomes follow status. Unrecognized outcomes retain the default white background.

The Outcome pie groups applications by **outcome and resolved row background**. If one outcome has several colors, its slices include status labels, such as `Early interest — Applied` and `Early interest — Technical Interview`. Rejected always gets one slice per status: `Rejected` for Applied, `Rejected — <status>` for others, and `Rejected — No status` when Status is blank. Every application is counted once; Offer and Accepted remain separate categories even though they share a color. Updating the shared resolver updates the table, pie, and legend together. Badges and other metrics keep their independent palettes.

The resolver and its tests (`frontend/tests/applicationColors.test.mjs`) are the complete priority table; change both together and run `npm run check`.

### Dashboard metrics cards

The compact navbar starts pinned and stays fixed across pages. Use its top-right pin to toggle it. Unpinning while scrolled slides it upward until you return to the top. Reloading restores the pinned default. A top-right arrow (below the pinned navbar) appears when scrolled and smoothly returns to the top (hover: “Scroll to top”); a bottom-right arrow appears when there is more page below and scrolls to the bottom (hover: “Scroll to bottom”). Reduced-motion preferences disable these animations.

The dashboard has 11 cards, computed from managed sessions and their Excel rows. On large screens:

| Row | Cards |
|---|---|
| 1 | Total applications · Outcome · Work mode |
| 2 | Location country · Location city · Role category |
| 3 | Subrole categories · Applied through · Employment type + Position level (two pies stacked, one card) |
| 4 | Status (full width) |
| 5 | Application submission count by … (week / month radios; week default; full width) |

Narrower windows use two columns, then one; Status and Application submission count by … always fill the row.

Outcome, Work mode, both locations, Role category, Subrole categories, Employment type, and Position level use pies. The Location country card switches to provinces / states (Location_Region) and the Location city card to metro areas (Greater Toronto Area and so on, from the city table in `backend/locations.py`). Applied through, Status, and Application submission count by … (month) use horizontal bars; week mode uses vertical bars. Location and role cards also show distinct-label counts, excluding `Not set`.

Location cells hold several values joined with `; ` (see below); subroles split on commas. Duplicate labels within an application count once, so a multi-location/subrole application can contribute to several slices. Excel values are unchanged. Other missing values appear as `Not set`.

Status includes average applications per day, the busiest apply date and count, and the top three organizations. These statistics use rows with an Applied_Date, regardless of status; a Reapplied_Date counts as a second submission on its own date. The average covers the inclusive first-to-last apply-date span, including days with zero applications. Application submission count by … instead uses session creation timestamps (plus one entry per Reapplied_Date), with radio buttons to group by week-within-month (`26-Oct` / `(W1)`, …; default, leftmost) or calendar month (`YYYY-MM`). Refresh reloads the data for all cards.

The counting rules are in `frontend/src/components/DashboardMetrics.vue`.

