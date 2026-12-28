# Soak harness

Runs CWA under mixed load with faults injected, and fails if the server freezes, crashes
or loses an edit it confirmed. It is the measuring stick for the 5.0 stability work: each
failure class gets a run here before and after its fix.

## Run it

```sh
python tests/soak/run.py --out /tmp/soak --books 20000 --minutes 30
```

It builds a synthetic library (`library.py`), starts CWA the way the container does
(`serve.py`: gunicorn + uvicorn by default, `--server gevent` for the old server), starts a misbehaving metadata provider (`fault_server.py`, reached through
`cps/metadata_provider/soakfake.py`, which only loads when `CWA_SOAK_PROVIDER_URL` is set),
then runs for `--minutes`. Results land in `--out`: `report.md`, `report.json` and
`server.log` (with an all-thread stack dump for every freeze).

Exit code 0 means: no freeze, no unexpected exit, no lost write.

## What it does at once

| Load | Default | What it covers |
|---|---|---|
| Readers | 8 | JSON API lists, book pages, search, suggest; classic index and book pages; OPDS |
| Editors | 2 | `PATCH /api/v1/books/<id>` on disjoint book ranges; every confirmed edit is checked in metadata.db at the end |
| Metadata users | 2 | `POST /api/v1/metadata/search` through the fake provider (ok, slow, 429, 500, hang; `--weights`) |
| Ingest reconnect | every 20 s | `POST /cwa-internal/reconnect-db`, as the ingest processor does after each batch |
| Duplicate scan | every 120 s | `POST /api/v1/duplicates/scan` |
| Admin reconnect | off | `--admin-reconnect-every` |
| kill -9 | off | `--chaos-every N` kills and restarts the server, measures recovery |
| Probe | every 2 s | `--probe-path` (default `/api/v1/auth/csrf`); no answer in `--freeze-seconds` (60) is a freeze |

RSS, open files and thread count of the server are sampled every 10 s.

## Against a running container

```sh
python tests/soak/run.py --out /tmp/soak --base-url http://localhost:8083 \
  --user admin --password '...' \
  --pid-cmd "docker inspect -f '{{.State.Pid}}' cwa" --kill-cmd "docker kill -s KILL cwa"
```

In this mode the harness neither builds a library nor checks lost writes, and the fake
provider only takes part if the container has `CWA_SOAK_PROVIDER_URL` pointing at the
harness host (`--provider-port`, default 8098). Do not point it at a real library: editors
overwrite book descriptions.

## Pieces

- `library.py`: N books (seeded), ~2% near-duplicates, one small EPUB each, no covers.
- `serve.py`: `cps.main.main()` with data under `--data`, the library forced to `--library`,
  login rate limit off, SIGUSR1 stack dumps.
- `fault_server.py`: the provider backend; `/stats` counts each behaviour.
- `run.py`: load, probe, chaos, report.
