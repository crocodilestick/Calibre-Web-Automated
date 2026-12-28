---
title: Upgrading from 4.x
description: What changes when you move from CWA 4.x to 5.0, and what to check before you pull the new image.
---

5.0 is a drop-in upgrade for most Docker installs: pull the new image and start it. Your library, `app.db`, users and settings carry over. Read the breaking changes below if you used linuxserver-style extras.

## Before you upgrade

1. Back up your `/config` folder (at least `app.db`) and your library's `metadata.db`.
2. Check the list below for anything you rely on.
3. Pull and restart:

   ```sh
   docker compose pull && docker compose up -d
   ```

## Breaking changes

:::caution[linuxserver-style extras]
The image is no longer built on the linuxserver base. `DOCKER_MODS`, `/custom-cont-init.d` scripts and cron inside the container no longer work. `PUID`, `PGID`, `UMASK`, `TZ` and `FILE__` secrets still do. The container locale is `C.UTF-8`.
:::

- **Reading apps need a password behind a sign-in proxy:** OPDS and KOReader sync no longer accept a bare username header such as `Remote-User`. If your gateway signed your reading app in that way, enter your CWA password or a [sync password](/docs/devices/koreader/) in the app once. See [OPDS](/docs/devices/opds/#behind-a-login-gateway).
- **New base image:** Debian 13 (python:3.13-slim) with Calibre 9.21. The image is about 1.2 GB on disk and a 443 MB download, down from 1.8 GB.
- **New process supervisor:** tini and a small Python supervisor replace s6-overlay. It restarts a frozen web app by itself and stops in about a second. If something misbehaves, `CWA_INIT=s6` brings s6 back.
- **New import worker:** imports run on a Python job worker. `CWA_AUTOMATION=legacy` brings back the old watcher. Both fallbacks are planned for removal in a later release.
- **`dirs.json` retired:** CWA no longer ships or writes `dirs.json`. The library folder now comes from CWA's settings, and the other folders from environment variables (`CWA_INGEST_DIR`, `CWA_TMP_DIR`) or their defaults. An old, customised `dirs.json` is still read until 5.1, and the log at startup names the variables to set. Most people never changed it and need do nothing.
- **Several web workers:** CWA now runs up to 4 web workers (one per CPU core). Each uses about 150 MB idle. On a Raspberry Pi or small NAS, set `CWA_WEB_WORKERS=2`.
- **Classic interface removed:** scripts that called its addresses, such as `/ajax/...`, `POST /login`, `/upload`, `/shutdown`, `/cwa-library-refresh` or `/cwa-check-monitoring`, stop working. Page bookmarks, OPDS, Kobo, KOReader and downloads keep working, and so does `/reconnect` if you had turned it on with `CALIBRE_RECONNECT`.

## What's new

- **A new web app** takes the place of the classic interface. Bookmarks and old links lead to the matching page. Browsers that are too old for it, such as those on some e-readers, can use [OPDS](/docs/devices/opds/) instead.
- **A library for each person**, shared ones for kids or comics, and children's accounts that see nothing else. If you already have several accounts, nothing changes until an admin answers one question in **Settings → Libraries**. See [Libraries](/docs/security/libraries/).
- **An originals folder:** CWA imports copies from it and leaves your files as they are. See [Keep the original file where it is](/docs/use/adding-books/#keep-the-original-file-where-it-is).
- **Settings regrouped:** the old CWA Settings page is gone. Import, Metadata and KOReader have their own tabs, and every setting is searchable with `/`.
- **Filter instead of Advanced search:** the Filter button beside the sort menu does its job on the library, search results and browse pages. A saved link to one of its searches opens the same filters. See [Filtering](/docs/use/library/#filtering).
- **KOReader sync without the plugin**, using sync passwords. Devices already on the CWA plugin keep working. See [KOReader and Readest](/docs/devices/koreader/).
- **No more freezes** under load, and much faster imports: a 10,000-book folder takes about 2 minutes.
- Metadata manager, a rebuilt magic shelf editor, the web reader, stats and the Updates page.

The full list is in the [release notes](https://github.com/crocodilestick/Calibre-Web-Automated/releases).

## If something goes wrong

- The container won't start: check `docker logs calibre-web-automated` for the first error.
- Pages are slow on a small machine: set `CWA_WEB_WORKERS=2`.
- Your library is on NFS or SMB: make sure `NETWORK_SHARE_MODE=true` is set. See [Network shares](/docs/reference/network-shares/).
- Ask on [Discord](https://discord.gg/EjgSeek94R) or open an [issue](https://github.com/crocodilestick/Calibre-Web-Automated/issues) with the log.
