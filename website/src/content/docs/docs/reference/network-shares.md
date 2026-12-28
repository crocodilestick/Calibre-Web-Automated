---
title: Network shares (NFS, SMB)
description: Running CWA with the library or config on a NAS share, and what NETWORK_SHARE_MODE changes.
---

Keep the library and config on a local disk if you can. If they must live on an NFS or SMB share, set `NETWORK_SHARE_MODE=true`.

## Why shares cause trouble

Calibre, Calibre-Web and CWA all keep their data in SQLite databases (`metadata.db`, `app.db`). SQLite relies on file locking and atomic writes that network filesystems often don't provide, which shows up as "database is locked" errors, slow pages and, at worst, corruption.

## What `NETWORK_SHARE_MODE=true` does

- Turns off SQLite's WAL mode on `metadata.db` and `app.db`, which network filesystems handle badly.
- Skips ownership changes, which often fail on NFS and SMB, and keeps folder owners as they are.
- Watches the ingest folder by polling, because file events don't reach the container reliably over the network.

Docker Desktop on Windows and macOS is detected and uses polling too. To force polling anywhere, set `CWA_WATCH_MODE=poll`.

## Recommendations

- Put `/config` on a local disk even if the library is on a share. It holds `app.db`, which is written often.
- Use one CWA instance per library. Don't open the same `metadata.db` from desktop Calibre over the share while CWA is writing to it.
- Expect shares to be slower than local disks, especially for big imports.

:::note
Running over network shares works for many people, but problems that only happen on shares are hard to diagnose and get best-effort support.
:::
