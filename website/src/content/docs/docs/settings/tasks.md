---
title: "Tasks"
description: "Settings → Tasks: queued jobs, library-wide conversion and EPUB fixing, and the nightly maintenance window."
---

## Upcoming jobs

Scheduled auto-sends and other queued operations, soonest first, with who each is for. **Cancel** removes one before it runs.

Conversions, e-reader emails and uploads in progress are on the separate **Tasks** page in the sidebar. Everyone sees their own there; admins see everyone's.

Search, filter and sort that list at the top of the page. The **×** on a row hides it, and **Hide finished** hides everything that is done or failed. Hiding only tidies your own view in this browser: nothing is stopped or deleted, and **Hidden** brings rows back.

## Convert library

Converts every book to the target format set in [Import → Conversion](/docs/settings/import/), except formats under **Never convert** (PDF on a new install). **Run now** starts it, the progress shows here, and **Cancel** stops it. Books that fail are listed in the run's log, which you can download from [Maintenance](/docs/settings/maintenance/).

## EPUB fixer

Runs the Kindle EPUB fixer over every EPUB in the library, with the same **Run now** and **Cancel**. New imports are fixed automatically when the fixer is on in [Import](/docs/settings/import/).

## Nightly maintenance

Housekeeping CWA does once a night:

- **Start at:** the hour the window opens
- **Maximum duration (minutes):** work left when it closes carries on the next night
- **Prepare book covers** (on by default): makes the sizes the web app, Kobo and OPDS load, so covers open fast the first time
- **Back up metadata** (on by default): writes `metadata.opf` next to new and changed books. [Restore Calibre database](/docs/settings/maintenance/) rebuilds your library from these files, so leave this on. If a book can't be written, for example because its folder is missing, the rest still run and that book is tried again the next night. Upgrading from 4.x switches this on once; you can turn it off again.
- **Reconnect to the Calibre database** (off by default): only needed if you add custom columns in Calibre itself. Imports and a replaced `metadata.db` are picked up without it.

Press **Save** after changing them.
