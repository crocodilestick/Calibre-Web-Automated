---
title: Unraid, Synology and others
description: Run CWA on Unraid, Synology, Portainer, TrueNAS or Kubernetes.
---

CWA is one container with four folders and one port, so every platform that runs Docker images can run it. Use the values from [Install with Docker](/docs/start/docker/) in your platform's form.

| Setting | Value |
| --- | --- |
| Image | `crocodilestick/calibre-web-automated:latest` |
| Port | `8083` (container) to any free host port |
| Folders | `/config`, `/cwa-book-ingest`, `/cwa-originals`, `/calibre-library` |
| Variables | `PUID`, `PGID`, `TZ`; see [Environment variables](/docs/reference/environment/) |

## Unraid

If Community Applications lists a Calibre-Web-Automated template, install it from there; otherwise add a container by hand with the values above. Use the `nobody` user's numbers (`PUID=99`, `PGID=100`) and put the folders under `/mnt/user/appdata/` and your shares. Keep `/config` on the cache pool.

## Synology (Container Manager)

1. Make four folders in File Station, for example under `/docker/cwa/`.
2. In Container Manager, create a **Project**, paste the compose file from [Install with Docker](/docs/start/docker/), and change the paths to `/volume1/docker/cwa/...`.
3. Set `PUID`/`PGID` to your DSM user (run `id` over SSH to find them).

## Portainer

Create a **Stack** and paste the compose file. Everything else is the same as plain Docker Compose.

## TrueNAS SCALE

Use **Apps → Custom App** with the image and the values above, mapping the four folders to datasets. Set `PUID`/`PGID` to the user that owns those datasets.

## Kubernetes

The repo's [`kubernetes/`](https://github.com/crocodilestick/Calibre-Web-Automated/tree/main/kubernetes) folder has a working example: a Deployment with one replica and the `Recreate` strategy, a Service, volume claims for config and library, and optional Istio Gateway manifests. Run one replica only: SQLite can't be shared between pods.

## Without Docker

Proxmox LXC, a VM or a bare Linux box can run CWA with pip: see [Install without Docker](/docs/start/pip/).
