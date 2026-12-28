---
title: What CWA is
description: Calibre-Web Automated in one page, how it relates to Calibre and Calibre-Web, and what it needs to run.
---

Calibre-Web Automated (CWA) is a self-hosted web app for an ebook library. It runs on a server at home, works on your existing Calibre library, and does the chores Calibre leaves to you: importing, converting, repairing and tagging new books, and getting them onto your e-readers.

![The CWA library: books as spines on wooden shelves](../../../../assets/screens/library.webp)

## How it fits with Calibre and Calibre-Web

- **[Calibre](https://calibre-ebook.com)** is the desktop library manager. CWA uses Calibre's tools for conversions and reads and writes the same `metadata.db` and folders. You can open the library in desktop Calibre at any time; nothing is locked in.
- **[Calibre-Web](https://github.com/janeczku/calibre-web)** is the web interface CWA started from. CWA keeps every Calibre-Web feature and your existing `app.db`, so users, shelves and Kobo tokens carry over.
- **CWA** adds the automation (ingest folder, conversion, Kindle fixes, metadata on import, edits written into files), sync with Kobo, KOReader and Readest without plugins, a new web app, stats and a JSON API.

## What you get

| Area | Highlights |
| --- | --- |
| Import | Drop files in a folder; 45 formats recognised; automatic conversion; Kindle EPUB fixer; metadata and covers on import |
| Library | Spines-on-shelves and cover views, `/` search, filters on every list, bulk edit, metadata manager, magic shelves, duplicates |
| People | A personal library for every adult, made automatically; books sent between adults arrive as offers; real children's accounts whose uploads wait for a parent's yes; shared libraries for kids or comics |
| Reading | Web reader with search and highlights, Kobo sync, KOReader and Readest sync, OPDS, Send to eReader |
| Running it | Several web workers that restart themselves, stats, Updates page, OAuth/OIDC, LDAP, reverse-proxy login |

## What it needs

- A machine that runs Docker on `amd64` or `arm64`: a NAS, a mini PC, a 64-bit Raspberry Pi 4 or a VPS. See [Install with Docker](/docs/start/docker/).
- Or a Linux box with Python 3.10 or newer, without Docker. See [Install without Docker](/docs/start/pip/).
- Each web worker uses about 150 MB of memory idle. CWA starts one per CPU core, up to 4.

## Coming from Calibre-Web

Stop Calibre-Web, mount its config folder (or a copy) as CWA's `/config` and its library as `/calibre-library`, and start CWA. Users, settings, shelves and Kobo tokens come across. Details are on [Install with Docker](/docs/start/docker/#moving-from-calibre-web).
