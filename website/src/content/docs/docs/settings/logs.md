---
title: "Logs"
description: "Settings → Logs: the newest lines of the server and CWA service logs."
---

## Logs

The newest entries, without leaving the browser.

- **Log:** which log to read.
- **Lines:** how many of its newest lines to show.

The logs you can pick:

- **Calibre-Web:** the **Main log** of the web app, and the **Access log** when access logging is on
- **CWA runs:** the import, conversion and EPUB fixer services
- **CWA archive:** older service runs

## What gets logged

For the logs of the web app itself:

| Setting | What it does |
|---|---|
| Detail | How much is written. **Info** is right for everyday use; **Debug** writes everything, for chasing a problem, and grows fast; **Warning** and **Error** keep only what looks wrong or failed |
| Access log | One line for every request: who asked for what, and when |
| Access log file | The file the access log is written to |

## Whole files

Download whole files from [Maintenance](/docs/settings/maintenance/#logs). With Docker, `docker logs calibre-web-automated` shows the container's own output too.
