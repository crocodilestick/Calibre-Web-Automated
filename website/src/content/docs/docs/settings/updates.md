---
title: "Updates"
description: "Settings → Updates: your version, the newest release, update notices and how to update."
---

## Version

Shows the **Installed** version and the **Newest release**. CWA is updated by pulling a newer image and recreating the container; it can't update itself from the browser.

## Update notices

**Check for new versions every day:** CWA asks `updates.calibre-web-automated.org` for the newest version once a day, and admins see a notice when a new release is out. Turn it off and CWA only looks when you press **Check again**.

### What the daily check sends

Only the name Calibre-Web-Automated: no ID, no version, nothing about your library. The site adds one to that day's total, which is how we estimate the number of installs. IP addresses aren't stored. If the site is down, CWA asks GitHub instead.

## How to update

The tab shows the commands for your setup. With Docker Compose:

```sh
docker compose pull
docker compose up -d
```

Your library, settings and users live in mounted folders and are kept. If your compose file pins a version tag, change the tag first; pulling the same tag again changes nothing. Portainer, Komodo, Unraid and similar tools: use their pull and redeploy (or "recreate") action. For pip installs, see [Install without Docker](/docs/start/pip/).

## What's new

Release notes for every version since the one you have, newest first, with a link to each on GitHub.
