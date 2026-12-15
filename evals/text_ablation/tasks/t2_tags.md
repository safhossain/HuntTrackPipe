Add tags to applications in HuntTrackPipe.

Backend: `PUT /api/sessions/{folder}/tags` with the JSON body `{"tags": [...]}` stores the application's tags and responds with `{"tags": [...]}`, the stored list. Normalize: trim each tag, drop empty ones, and drop case-insensitive duplicates, keeping the first spelling and the given order. Reject more than 10 tags, or any tag longer than 30 characters, with HTTP 400. An unknown application: HTTP 404. Tags are not tracker columns, so never write them to Excel. Applications created before this change must keep loading (no tags means an empty list). Return `tags` on the session in `GET /api/sessions/{folder}` and on every item of `GET /api/sessions`.

Frontend: show and edit tags in the Session overview, show them on Dashboard rows, and add a tag filter to the Dashboard that is kept in the route query as `tag`.

Work only inside this repository. Don't start the sandbox and don't run the browser tests: another process is using their ports. End with a short summary of what you changed and checked.
