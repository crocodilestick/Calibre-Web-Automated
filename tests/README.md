# Tests

| Folder | What it tests | Needs |
| --- | --- | --- |
| `unit/` | Single functions and scripts | Python |
| `api/` | The real Flask app on a small seeded library: `/api/v1`, OPDS, Kobo and KOReader sync | Python |
| `smoke/` | That the main parts import and start | Python |
| `webapp/` | The built web app in a browser, served by the real Flask app | Python, `frontend/build`, Playwright |
| `docker/`, `integration/` | A running CWA container, with real imports and conversions | Docker and an image |
| `calibre/` | Scripts that try Calibre's commands after its files were slimmed down | The image |
| `soak/` | CWA under load for a long time ([README](soak/README.md)) | Python |

The web app's own unit tests are next to its code, in `frontend/src/**/*.test.ts`.

## Set up

Python 3.13. On Debian or Ubuntu, `python-ldap` needs headers to build:

```sh
sudo apt install python3-venv build-essential libldap2-dev libsasl2-dev libssl-dev
python3.13 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

## Run

```sh
pytest tests/api/test_api_shelves.py            # one file
pytest tests/api -k "magic and shelf"           # by name
pytest -m "smoke or unit" -n auto               # unit, api and smoke, about 4 minutes
scripts/ci-local.sh                             # everything a pull request is checked with
```

`scripts/ci-local.sh` takes `fast`, `frontend` or `webapp` to run one part. It makes its own environment in `.venv-ci`
and creates `/config` and `/books` with `sudo`, as the checks on GitHub do.

### Browser tests

```sh
pip install playwright && python -m playwright install --with-deps chromium
(cd frontend && npm ci && npm run build)        # again after every change to frontend/
pytest tests/webapp -m webapp -n 2
```

Without a build or Playwright they are skipped. Run them apart from `tests/api`: both start the app, and it can only
be started once per process.

### Container tests

They start one container on port 8085, so never use `-n` with them. The checks on a pull request leave them out; run
them yourself when you change import, conversion or sync. They take about 10 minutes.

```sh
docker build -t cwa:dev .
CWA_TEST_IMAGE=cwa:dev pytest tests/docker tests/integration
```

| Variable | Default | What it does |
| --- | --- | --- |
| `CWA_TEST_IMAGE` | `crocodilestick/calibre-web-automated:dev` | The image to test. Set it, or you test somebody else's build |
| `CWA_TEST_PORT` | `8085` | The port on your machine |
| `USE_DOCKER_VOLUMES` | `false` | `true` when you run the tests inside a container ([details](DOCKER_VOLUMES.md)) |

`./run_tests.sh` offers the same tests in a menu.

## Write a test

- Put it in `tests/api/` when it goes through a route, else in `tests/unit/`. Both are marked `unit` by themselves, so the checks run them.
- `tests/api/conftest.py` starts the app with five books and the users `admin`, `reader` and `german`. The books and what each user may see are at the top of the file.
- A bug fix needs a test that fails without the fix.
- Test what a person or device gets back, not how the code does it.
- Use temporary folders (`tmp_path`). A test may not touch the network, `/config` or a real library.

```python
from conftest import login


def test_a_reader_sees_no_private_books(client):
    login(client, "reader")
    titles = [book["title"] for book in client.get("/api/v1/books").get_json()["items"]]
    assert "Dune" in titles and "Secret Diary" not in titles
```

Some existing tests cover every route or page at once, and fail when a new one is forgotten:

| Test | Asks |
| --- | --- |
| `api/test_permissions.py` | Does every route refuse people without the right account? |
| `api/test_library_leaks.py`, `api/hold_sweep.py` | Does any route show a hidden book? |
| `api/test_spa.py` | Does every page of the web app open by its address? |
| `frontend/src/lib/wiki/wiki.test.ts` | Is every setting explained in the docs? |
