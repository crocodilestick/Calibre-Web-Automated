---
title: Troubleshooting
description: Fixes for the problems people hit most, listed by what you see.
---

Find what you're seeing below. If nothing fits, gather the logs (see the end of this page) and ask on [Discord](https://discord.gg/EjgSeek94R) or in [Discussions](https://github.com/crocodilestick/Calibre-Web-Automated/discussions/categories/q-a).

## "database is locked"

The library or config is on a network share, or two programs are writing to `metadata.db` at once.

- On NFS or SMB, set `NETWORK_SHARE_MODE=true` and keep `/config` on a local disk. See [Network shares](/docs/reference/network-shares/).
- Don't write to the same library from desktop Calibre while CWA is importing.

## Signed out on every click, "Session protection triggered"

CWA sees a different client address on each request, because it trusts fewer proxies than you have. Set `TRUSTED_PROXY_COUNT` to the number of proxies in front of CWA, for example `2` for Cloudflare Tunnel plus nginx.

## Books in the ingest folder never appear

1. Check **Tasks** in the sidebar (uploads) and **Settings → Logs** (CWA runs) for the import and its error.
2. Check the folder is mounted at `/cwa-book-ingest` and the `PUID`/`PGID` user can read and delete files in it.
3. On a network share or Docker Desktop, file events may not arrive: set `NETWORK_SHARE_MODE=true` or `CWA_WATCH_MODE=poll`.
4. Look in **Settings → Duplicates**: the import settings may have kept the library copy.
5. Formats on the ignore list in **Settings → Import** are skipped on purpose.

## "Can't reach the library"

The web app shows this when the server didn't answer, after trying again by itself. Check that CWA is running (`docker ps`, or `systemctl status cwa` on a pip install) and that your device can reach its address, then press **Try again**. If it keeps happening, look at the logs for a crash or a restart.

After a phone switches networks, the page shows **Reconnecting…** and reopens by itself once the server answers again.

## "Something went wrong" when the app opens

The web app couldn't start in the browser. The page shows the reason and a **Try again** button. If reloading doesn't help, clear the site's data in the browser, or try another browser, and include the reason when you report a bug.

## "Permission denied" in the logs

The files belong to a different user than `PUID`/`PGID`. Run `id` on the host and use your user's numbers, and make sure that user owns the config, ingest and library folders. Don't run as `root` (`PUID=0`).

## Pages are slow or the server runs out of memory

Each web worker uses about 150 MB idle and up to about 550 MB under heavy load. On a Raspberry Pi or small NAS, set `CWA_WEB_WORKERS=2`. Big imports and library conversions use extra CPU while they run.

## The Kobo doesn't sync

- The `api_endpoint` line must use an address the Kobo can reach. Open it in a browser on the same network.
- Behind a proxy, allow large responses and pass the external port through.
- On a slow server, set `CWA_KOBO_SYNC_ITEM_LIMIT` lower.
- Still stuck: **Force full Kobo sync** in your profile, then sync again.

See [Kobo](/docs/devices/kobo/).

## KOReader can't sign in to sync

Use a **sync password**, not your CWA password, and make sure the server address ends in `/kosync`. See [KOReader and Readest](/docs/devices/koreader/#if-it-doesnt-work).

## Kindle rejects a book (E999)

Turn on the Kindle EPUB fixer in **Settings → Import** (or run it over the whole library from **Settings → Tasks**), then send it again. Check that the CWA sender address is on your Amazon approved list. See [Send to eReader and Kindle](/docs/devices/send-to-ereader/#kindle-rejections-e999).

## OAuth sign-in fails

- **The sign-in page shows a message instead of the form.** With the login type set to OAuth, everyone signs in over `https://`, also with a password. Open CWA at its `https://` address; the message has a **Go to …** button when **Redirect host** is set.
- **"No user account is linked to your Google account".** Google and GitHub only sign in people who linked them first. Sign in with your password, open **Profile → Linked accounts** and press **Link**.
- **"This … account is already linked to another CWA account".** Each provider login belongs to one CWA account. Unlink it there first, or ask an admin.
- **"This login matches an administrator account it isn't linked to".** Sign in with that admin's password once, open **Profile → Linked accounts** and press **Link**. After that the provider's button works. See [OAuth](/docs/security/oauth/#after-setup).
- **"The sign-in didn't finish. Please try again."** The provider's answer wasn't accepted, for example because the same sign-in link was opened twice. Try again; if it keeps happening, see the next point and the CWA log.
- **It fails after the provider's page.** The callback probably arrived over plain HTTP or on the wrong host. Make the proxy send `X-Forwarded-Proto`, or set **Redirect host** in **Settings → Sign-in**. See [OAuth](/docs/security/oauth/#behind-a-reverse-proxy).

## Metadata fetch returns nothing

- Hardcover needs a token: paste one under the wrench in **Settings → Metadata → Providers** (or set `HARDCOVER_TOKEN`). Google Books may hit the shared daily quota; set `GOOGLE_BOOKS_API_KEY`.
- Lookups have a 30-second deadline, so a slow site is skipped rather than holding up the rest.

## Forgot the admin password

See [Resetting passwords](/docs/reference/passwords/).

## Getting logs for a bug report

- Container output: `docker logs calibre-web-automated`
- The same log in the browser: **Settings → Logs**
- The **Server** settings page lists versions; include it.
- A "The server hit an error" page shows **Technical details** to administrators only; everyone else finds them in the CWA log.

Remove passwords, tokens and email addresses before posting. Then use the [bug report form](https://github.com/crocodilestick/Calibre-Web-Automated/issues/new/choose).
