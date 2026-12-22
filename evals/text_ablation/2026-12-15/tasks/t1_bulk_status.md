Add a bulk status update to HuntTrackPipe.

Backend: `POST /api/sessions/bulk-status` with the JSON body `{"folders": [<application folder names>], "status": "<Application_Status value>"}`. It sets Application_Status on the tracker row of every listed application, overwriting any existing status, in a single workbook save. Respond with `{"updated": [<folder names>]}`.
- An unknown or unmanaged folder: HTTP 404, change nothing.
- A status that is not one of the current Application_Status dropdown options (user-added options count): HTTP 400, change nothing. An empty `folders` list: HTTP 400.
- Excel holding the workbook: HTTP 423, change nothing.

Frontend: add `bulkStatus(folders, status)` to the `api` object in `frontend/src/api/client.ts`. On the Dashboard, let the user tick rows, pick a status and apply it, then reload the list.

Work only inside this repository. Don't start the sandbox and don't run the browser tests: another process is using their ports. End with a short summary of what you changed and checked.
