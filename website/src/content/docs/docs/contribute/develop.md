---
title: Develop and build
description: Run CWA with live reload on a sample library, test your change, and build your own Docker image.
---

CWA 5.0 is a Python server and a separate web app that talks to it over a JSON API. The pages of 4.x and their templates are gone, so a branch made for 4.x won't apply to the interface any more. [How CWA is built](/docs/contribute/architecture/) shows where each part went.

## Pick a setup

| You work on | Use | Reloads |
| --- | --- | --- |
| The web app, the API, most of the server | [The sample library](#run-it-on-a-sample-library) | By itself |
| Import, conversion, writing metadata to files, startup | [The full container](#run-the-full-container) | After a restart |
| These docs | `npm ci`, then `npm run dev` in `website/` | By itself |

Fork [the repository](https://github.com/crocodilestick/Calibre-Web-Automated), clone your fork and make a branch from `main`. Pull requests go to `main` too.

## Run it on a sample library

You need Docker and nothing else. This starts the web app and the real server with a generated library: 54 public-domain books with covers, series, shelves and three users.

```sh
docker compose -f dev/ui-demo/docker-compose.yml up
```

Open `http://localhost:5173` and sign in as `admin` / `admin123` (or `reader` / `reader123`, `editor` / `editor123`). The first start installs packages and takes a few minutes; later starts take seconds.

| You change | What happens |
| --- | --- |
| `frontend/src/**` | The page updates in place |
| `cps/**/*.py` | The server restarts in a few seconds; refresh |
| `requirements.txt`, `frontend/package-lock.json` | Reinstalled on the next `up` |

Calibre and the job worker aren't part of this setup, so import, conversion and automatic metadata fetching don't run. To start without Docker, or to reset the library, see [`dev/ui-demo/README.md`](https://github.com/crocodilestick/Calibre-Web-Automated/blob/main/dev/ui-demo/README.md).

## Run the full container

This builds the image from your checkout and mounts your `cps/` and `scripts/` into it. If your user id isn't 1000, change `PUID` and `PGID` in `docker-compose.yml.dev` first: the container gives those two folders to that user.

```sh
docker compose -f docker-compose.yml.dev up --build
```

Open `http://localhost:8083` and sign in as `admin` / `admin123`. Settings, the ingest folder and the library are in `.cwa-dev/`, which Git ignores. Drop a book into `.cwa-dev/ingest/` to test an import. Delete `.cwa-dev/` to start over.

| You change | Do this |
| --- | --- |
| `cps/`, `scripts/` | `docker compose -f docker-compose.yml.dev restart` |
| `frontend/` | Start with `--build` again, or follow the comment in the file to mount your own build |
| `Dockerfile`, `requirements.txt`, `root/` | Start with `--build` again |

Never point a development build at your real library or config folder. Copy them first.

## Run the checks

You need Python 3.13 and Node 22. On Debian or Ubuntu, install the headers for the LDAP package first:

```sh
sudo apt install python3-venv build-essential libldap2-dev libsasl2-dev libssl-dev
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

Then run the part you changed:

| Part | Command | Takes about |
| --- | --- | --- |
| One Python test file | `pytest tests/api/test_api_shelves.py` | seconds |
| All Python tests without Docker | `pytest -m "smoke or unit" -n auto` | 4 minutes |
| Web app: types | `npm run check` in `frontend/` | 30 seconds |
| Web app: unit tests | `npm test` in `frontend/` | 10 seconds |
| Web app in a browser | `scripts/ci-local.sh webapp` | 5 minutes |

`scripts/ci-local.sh` without an argument runs everything a pull request is checked with. It uses `sudo` to create `/config` and `/books`, as the checks on GitHub do. [`tests/README.md`](https://github.com/crocodilestick/Calibre-Web-Automated/blob/main/tests/README.md) covers the container tests and how to write a new test.

## Build your own image

```sh
docker build -t cwa:dev .
```

Then use `image: cwa:dev` in your compose file. The image builds on `amd64` and `arm64`.

## Open a pull request

Read the [contributing guide](https://github.com/crocodilestick/Calibre-Web-Automated/blob/main/CONTRIBUTING.md) first. In short: talk first for anything big, one change per pull request, say how you tested it, and add before and after screenshots for interface changes.
