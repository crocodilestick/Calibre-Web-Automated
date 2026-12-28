---
title: Environment variables
description: Every setting you put in the Docker compose file, with defaults.
---

Most settings live in the web app. These are set in the `environment:` section of your compose file and need a container restart to change.

## Common

| Variable | Default | What it does |
| --- | --- | --- |
| `PUID` / `PGID` | `1000` | User and group that own your files. Run `id` on the host to find yours. |
| `TZ` | `UTC` | Your timezone, for example `America/New_York`. |
| `UMASK` | | File permission mask for new files. |
| `CWA_PORT_OVERRIDE` | `8083` | Port the web app listens on inside the container. Below 1024 also needs `cap_add: NET_BIND_SERVICE`. |
| `CWA_WEB_WORKERS` | CPU cores, max 4 | Web worker processes. Each uses about 150 MB idle and up to about 550 MB under heavy load. `2` suits small machines; `1` runs a single process like 4.x. |

## Storage and networking

| Variable | Default | What it does |
| --- | --- | --- |
| `NETWORK_SHARE_MODE` | `false` | Set `true` when the library or config is on NFS or SMB. See [Network shares](/docs/reference/network-shares/). |
| `CWA_WATCH_MODE` | | `poll` watches the ingest and change-log folders by polling everywhere. `inotify` keeps inotify even with `NETWORK_SHARE_MODE=true`, for a library on a share with the ingest folder on local disk. |
| `CWA_POLL_INTERVAL` | `5` | Seconds between polls when polling. |
| `TRUSTED_PROXY_COUNT` | `1` | Number of reverse proxies in front of CWA, for example `2` for Cloudflare Tunnel plus nginx. Too low and people get signed out ("Session protection triggered"). |
| `CWA_LIBRARY_DIR` | `/calibre-library` | Where the library is mounted inside the container. |
| `CWA_INGEST_DIR` | `/cwa-book-ingest` | The watched ingest folder. Replaces `dirs.json`'s `ingest_folder`. |
| `CWA_ORIGINALS_DIR` | `/cwa-originals` if mounted, else `/config/originals` | The folder CWA imports copies from and [never changes](/docs/use/adding-books/#keep-the-original-file-where-it-is). CWA creates `/config/originals`; a folder you set here has to exist. |
| `CWA_ORIGINALS_INTERVAL` | `60` | Seconds between looks at the originals folder. |
| `CWA_CONFIG_DIR` | `/config` | CWA's config folder (app.db, logs, backups). |
| `CWA_TMP_DIR` | `/config/.cwa_conversion_tmp` | Scratch space for conversions. |
| `CWA_FIX_OWNERSHIP` | `auto` | When CWA sets the owner of the library, ingest and config folders to `PUID`/`PGID`. `auto` does it on first start and after a PUID/PGID change; `always` on every start (slow on big or network libraries); `never` skips it, for example when you [hardlink](/docs/use/adding-books/#keep-the-original-file-where-it-is) files into the ingest folder. |
| `CWA_CALIBRE_DIR` | | Folder holding `calibredb` and `ebook-convert`, for Calibre installed somewhere CWA doesn't look. Normally found by itself. |
| `CWA_KEPUBIFY_PATH` | | Path to the kepubify binary, if not on the `PATH`. |
| `CWA_UNRAR_PATH` | | Path to unar or unrar, for CBR comics. |
| `CWA_CALIBRE_PLUGIN_UPLOAD` | `true` | `false` turns off adding [Calibre plugins](/docs/settings/integrations/#calibre-plugins) from Settings, both downloads and files. Plugins copied into the config folder still work. |
| `CWA_INGEST_REJECT_DRM` | `false` | `true` keeps an EPUB out of the library when it is still DRM-protected after the [Calibre plugins](/docs/settings/integrations/#calibre-plugins) ran, and puts it in `processed_books/failed`. Otherwise it is imported, with a warning in the log. |
| `CWA_STORY_CHECK_HOURS` | `24` | How often followed [web stories](/docs/use/web-stories/) are checked for new chapters. |
| `DISABLE_LIBRARY_AUTOMOUNT` | `false` | `true` skips finding or creating the library at startup. |
| `CALIBRE_RECONNECT` | | Any value turns on the address `/reconnect`, which reopens `metadata.db` for scripts that change the library. It asks for no sign-in, so don't expose it to the internet. |

## Metadata

| Variable | Default | What it does |
| --- | --- | --- |
| `HARDCOVER_TOKEN` | | API token for Hardcover, used when none is saved in **Settings → Metadata → Providers**. |
| `GOOGLE_BOOKS_API_KEY` | | Your own Google Books quota instead of the shared one. |
| `COMICVINE_API_KEY` | | Your own ComicVine key instead of the shared one. Can also be set under the provider's wrench. |
| `CWA_CUSTOM_LANGUAGE_CODES` | | Extra language codes, as `"ger:German,fre:French"`. |

## Sign-in and devices

| Variable | Default | What it does |
| --- | --- | --- |
| `CWA_OAUTH_AUTO_LOGIN_HOSTS` | | Hostnames (comma-separated) where signed-out visitors go straight to your OAuth provider. |
| `CWA_KOBO_SYNC_ITEM_LIMIT` | `100` | Books per Kobo sync request, from 1 to 100. Set it lower on slow servers. |
| `COOKIE_PREFIX` | | Prefix for the login cookie names, such as `cwa_`. Set it when other apps run on the same host on other ports: browsers share cookies across ports, so the apps keep signing each other out. |
| `SMTP_ALLOW_UNVERIFIED_SSL` | `false` | Skip certificate checks when sending mail, for local SMTP servers with self-signed certificates such as Proton Mail Bridge. Trusting the certificate (below) is safer. |

## Secrets from files

Prefix any variable with `FILE__` to read its value from a file, for Docker secrets:

```yaml
environment:
  - FILE__HARDCOVER_TOKEN=/run/secrets/hardcover_token
```

## Trusting your own certificates

CWA trusts the container's certificate store. To add a CA, for a TLS-inspecting firewall, a self-hosted OAuth server or a local mail server, mount a folder of `.crt` files:

```yaml
volumes:
  - /path/to/your/ca-certificates:/usr/local/share/ca-certificates/custom:ro
```

## Fallbacks for this release

| Variable | Default | What it does |
| --- | --- | --- |
| `CWA_INIT` | | `s6` runs the old s6-overlay supervisor instead of the new one. |
| `CWA_AUTOMATION` | | `legacy` runs the old ingest watcher instead of the job worker. |
| `CWA_LIBRARY_WRITER` | | `native` adds EPUBs without Calibre, about 8 times faster (experimental in Docker; default for pip installs). |

Both `CWA_INIT=s6` and `CWA_AUTOMATION=legacy` are planned for removal in a later release.
