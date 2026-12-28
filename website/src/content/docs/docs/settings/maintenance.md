---
title: "Maintenance"
description: "Settings → Maintenance: reconnect the library, rebuild caches, download logs and a debug pack, and recover a damaged database."
---

## Library

Keeps the Calibre library and CWA's view of it in step.

- **Queue metadata backup:** rewrites every book's `metadata.opf` next to its files. Runs in the background.
- **Reconnect database:** reopens `metadata.db`, so changes made outside CWA (for example in desktop Calibre) show up without a restart. Open pages may briefly fail while it reconnects.

## Hidden book cleanup

Removes hidden-book entries whose book no longer exists, so hidden counts stay right. Run it now, or by itself:

- **Scheduled cleanup:** runs it on a schedule.
- **Cleanup schedule:** how often and when. Daily at 03:00 by default.

## Caches

Throw away derived data so it's rebuilt from the library:

- **Refresh thumbnails:** regenerates cover thumbnails. A few minutes on a big library.
- **Invalidate duplicate cache:** duplicate groups are rebuilt at the next check.

## Diagnostics

**Debug pack → Download zip** bundles your settings, library versions and log files for a bug report. Look through it before posting it publicly.

## Logs

Download whole log files: the Calibre-Web log, the access log (when it's on), and the current or last **Convert Library** and **EPUB Fixer** runs. **Archived service runs** lists older runs. A log written to the console, or not created yet, answers "not found". The [Logs](/docs/settings/logs/) tab shows their latest lines instead.

## Recovery

**Restore Calibre database** is a last resort, for when `metadata.db` is damaged beyond what a reconnect fixes. It rebuilds the library database from the `metadata.opf` files next to each book, the way `calibredb restore_database` does. While the old database can still be read, the latest changes and any missing `metadata.opf` files are written first, and the restore stops without changing anything if a book would still be left out; if it can't be read, changes since the last nightly [metadata backup](/docs/settings/tasks/) are lost.

If the database is so damaged that CWA only shows "Your library has gone missing", an administrator finds the same restore on that page, under **The library is there, but its database is damaged**.

:::danger
It also wipes every book-linked record in CWA's own database: shelf contents, read status, bookmarks, hidden books, Kobo sync state, download history and Hardcover matches. Both databases are copied to `/config/backup` first. Imports and cover jobs pause while it runs, which can take many minutes. Type `RESTORE` to enable the button.
:::
