### Changing the tracker

- `scripts/one_time/` holds changes to the tracker's layout and one-off rewrites, `scripts/maint/` tasks you may run again. Both preview by default and write only with `--apply`. `scripts/one_time/migrate_compensation.py` is the worked example.
- Change real applications only when asked, and run any script that changes many of them through `scripts.maint.bulk_edit`: it rehearses on a copy and fails on changes you did not allow. Saving a row can also set its Outcome to Ghosted.
- Write rows with `Tracker.write_row(..., session_update=store.update_with_workbook(...))`, so Excel and `session.json` change in one save under the session lock. A bulk script first copies the tracker once to `.htp_backup/pre-<script>_<time>.xlsx`, because the rolling backups are pruned.
- A new column: add it with `Tracker.add_columns([ColumnSpec(...)])` in a one-time script and name that command in `MIGRATIONS`. The app has to keep working on a tracker that does not have it yet.
- Survey a column first with `scripts.maint.export_rows` (read-only; `--posting` adds the posting text) and check afterwards with `--diff`, then re-run the script: it should plan no writes.
- Corrections that name real applications go in a JSON file passed to the script, never in the repo.
- openpyxl, and so the tests, accept files that real Excel rejects: `scripts.maint.check_excel` asks real Excel.

