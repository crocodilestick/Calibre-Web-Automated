---
title: How CWA is built
description: The parts of CWA 5.0, where their code is, and the rules that keep a change from breaking other people's libraries.
---

Read this before your first change to the code. [Develop and build](/docs/contribute/develop/) covers running it.

## What changed since 4.x

| In 4.x | In 5.0 |
| --- | --- |
| Pages from Jinja templates in `cps/templates/`, CSS and JavaScript in `cps/static/` | A SvelteKit app in `frontend/`. The remaining templates are mostly the OPDS feeds |
| Page routes in `cps/web.py` and `cps/admin.py` | JSON routes in `cps/api/`, under `/api/v1` |
| One web process | Up to 4 web worker processes under gunicorn |
| Bash services run by s6-overlay | A Python supervisor (`scripts/cwa_supervisor.py`) and one job worker (`scripts/cwa_worker.py`). The s6 services are only a fallback, `CWA_INIT=s6` |
| Scripts calling `calibredb` on their own | One queue for library writes, `cps/library/writer.py` |
| The wiki on GitHub | The docs in `website/`, which the app shows too |

## What runs in the container

- **Supervisor:** prepares folders and permissions, then starts the two programs below and restarts them when they stop.
- **Web workers:** the Flask app behind gunicorn and uvicorn. They serve the web app, the API, OPDS, Kobo and KOReader sync. Emails, conversions of single books and cover thumbnails run here too, on a background thread.
- **Job worker:** watches the ingest folder and runs the jobs in the `cwa_jobs` table: imports, metadata lookups, writing metadata into book files, backups, web stories.

## Where the code is

| Path | What |
| --- | --- |
| `frontend/src/routes/` | The web app's pages |
| `frontend/src/lib/api/` | Its typed API client |
| `cps/api/` | The JSON API. It is internal and may change between releases; apps should build on OPDS, the KOReader sync server or the [Library API](/docs/contribute/library-api/) |
| `cps/opds.py`, `cps/kobo.py`, `cps/progress_syncing/` | What e-readers and reading apps talk to |
| `cps/library/` | Everything that writes to the Calibre library |
| `cps/tasks/` | Background tasks of the web workers |
| `cps/metadata_provider/` | Built-in metadata sources. New ones go to the [community catalogue](/docs/contribute/providers/) |
| `cps/ub.py`, `cps/config_sql.py` | Tables and settings in `app.db` |
| `scripts/` | Import, conversion and the job worker (`cwa_*_jobs.py`) |
| `koreader/` | The KOReader plugin |
| `website/` | The website and these docs |
| `tests/` | Python and browser tests |

## The three databases

| File | Holds | Changed through |
| --- | --- | --- |
| `metadata.db` | The Calibre library | `cps/library/writer.py` for anything that adds or removes books; the session in `cps/db.py` for edits |
| `app.db` | Users, shelves, libraries, reading progress, server settings | `cps/ub.py`, `cps/config_sql.py` |
| `cwa.db` | Import and conversion settings, statistics, jobs | `scripts/cwa_db.py`, `scripts/cwa_jobs.py` |

They use SQLite's WAL mode on local disks, so the newest changes can be in a second file beside the database. Never copy, rename or replace a database file while CWA runs. `back_up_database` in `cps/library/restore.py` copies one safely.

## Rules for new code

### Books people may not see

Private libraries, children's accounts, tag restrictions and books waiting for review all hide books. `cps/book_filter.py` adds those limits to queries that read `Books` during a request.

- A query that never reads `Books`, such as raw SQL or a list of authors, isn't covered. Ask through `Books`, or names of hidden books leak.
- `whole_library()` turns the limits off. Check the account yourself before you show what you read inside it.
- For shelves, use `ub.shelves_shown()` and `ub.shows_shelf()`. Checking `is_public` alone shows children too much.

### Several web workers

- Don't keep state in a module variable and expect the next request to see it: another process may answer.
- Test changes to settings or caches with `CWA_WEB_WORKERS=4`. A single worker hides these bugs.
- `cps/services/generation.py` tells the other workers that something changed.

### Book files and the library

- Never call `calibredb` directly. Calibre allows one at a time, and `cps/library/writer.py` queues them.
- Never write a book file in place. Write a copy beside it, then `os.replace()` it.
- Never change or delete anything in the originals folder. People keep their only copy there.

### Accounts and secrets

- Every API route needs an account unless it is on the `PUBLIC` list in `tests/api/test_permissions.py`. Routes under `/api/v1/admin/` are for admins; the same test checks them.
- A new blueprint for devices goes into `DEVICE_BLUEPRINTS` in `cps/usermanagement.py`. Otherwise a gateway's sign-in header is trusted on a path the gateway lets everyone reach.
- Store a secret in a column whose name ends in `_e`, which is encrypted, and never log one. If it can't go there, add it to `_SECRET_SETTINGS` in `cps/debug_info.py`, because people post their debug pack publicly.
- A new table with a `user_id` must be emptied for that user in `_delete_user` in `cps/admin.py`.

### Text

- Write plain English in the web app. The build finds the texts and makes them translatable. In Python, wrap texts people read in `_()` from `flask_babel`.
- Write whole sentences, not pieces joined together, so they can be translated.
- Don't edit `.po` files. [Weblate](/docs/contribute/translate/) does that.

## Common changes

### Add a page to the web app

1. Add the page under `frontend/src/routes/(app)/`. Load its data with `apiLoad()` from `$lib/load`.
2. Add its address to `PAGES` in `cps/spa.py`, or it answers 404 when reloaded. `tests/api/test_spa.py` checks this.
3. For a page under `/admin` or `/settings`, add it to the lists in `frontend/src/lib/search/index-plugin.ts`, so search finds it.
4. Look at it at phone width and in more than one of the palettes.

### Add an API route

1. Add it to a module in `cps/api/`. Import a new module at the end of `cps/api/__init__.py`.
2. Use `@login_required_if_no_ano`, or `@admin_only` from `cps/api/cwa.py`. Answer errors with `api_error()`.
3. Add the call to the matching file in `frontend/src/lib/api/`.
4. Add a test in `tests/api/`. It runs the real app on a small library.

### Add a setting

1. **Import, conversion and other automation:** add a line with a default to `cwa_settings` in `scripts/cwa_schema.sql`. Existing installs get the column at the next start. A whole number counts as an on/off switch unless it is listed in `CWA_INTEGER_SETTINGS` in `cps/cwa_functions.py`.
2. **Server and accounts:** add a column to `_Settings` in `cps/config_sql.py`, or to `User` in `cps/ub.py` together with a step in `migrate_user_table`.
3. Add the field to the settings page where people would look for it.
4. Explain it in the docs, on a line that starts with the exact label. The `?` beside the setting shows that line, and `npm test` fails without it.

### Add a background job

1. Register a function with `@handler("name", lane=...)` in one of the `scripts/cwa_*_jobs.py` files. Use the `writer` lane for anything that changes the library.
2. A new file must also be added to the handler lists in `root/etc/s6-overlay/s6-rc.d/cwa-ingest-service/run` and `packaging/calibre_web_automated/__init__.py`.
3. Expect the job to be stopped halfway and started again.

## Style

- Python has to run on 3.10 and later; the image uses 3.13. Lines may be 120 characters long.
- New Python files start with the same licence header as their neighbours.
- In the web app, use the colour names from `frontend/src/app.css` (`bg-surface`, `text-muted`), never fixed colours, so every palette works.
- Match the code around yours. Leave reformatting out of a pull request that changes behaviour.
