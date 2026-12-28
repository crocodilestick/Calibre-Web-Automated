"""The Library API kit on the website (example server, checker, OpenAPI file) stays in step with CWA's client."""
import importlib.util
import shutil
import subprocess
import sys
import threading
import time
import types
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

KIT = Path(__file__).resolve().parents[2] / "website" / "public" / "library-api"
SAMPLES = Path(__file__).resolve().parents[1] / "fixtures" / "sample_books"

pytestmark = pytest.mark.unit


def _load(name):
    spec = importlib.util.spec_from_file_location(name, KIT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def example(tmp_path):
    books, ingest = tmp_path / "books", tmp_path / "ingest"
    books.mkdir()
    ingest.mkdir()
    shutil.copy(SAMPLES / "christmas_carol.epub", books)
    (books / "Jane Austen - Persuasion.txt").write_text("text")
    mod = _load("example_server")
    mod.time = types.SimpleNamespace(sleep=lambda s: None)  # skip the pretend download time
    server = ThreadingHTTPServer(("127.0.0.1", 0), mod.make_handler(mod.Library(books, ingest), "k"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}{mod.PREFIX}", ingest
    server.shutdown()


def test_checker_passes_the_example_server(example):
    base, ingest = example
    out = subprocess.run([sys.executable, "-I", str(KIT / "check.py"), base, "--key", "k", "--query", "austen",
                          "--request", "--ingest", str(ingest), "--timeout", "20"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "0 failed, 0 warnings" in out.stdout
    assert (ingest / "Jane Austen - Persuasion.txt").exists()


def test_checker_fails_a_wrong_key(example):
    base, _ = example
    out = subprocess.run([sys.executable, "-I", str(KIT / "check.py"), base, "--key", "nope"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 1 and "FAIL" in out.stdout


def test_cwa_client_talks_to_the_example_server(example):
    from cps.services.download_sources.library_api import LibraryApiSource
    base, _ = example
    src = LibraryApiSource({"url": base, "key": "k", "options": {}})
    assert src.test()["info"]["name"] == "Example library"
    found = src.search("christmas carol")
    assert found["found"] == 1 and found["items"][0]["title"].startswith("A Christmas Carol")
    assert src.request(found["items"][0], "cwa:t1", "admin")["duplicate"] is False
    for _ in range(50):
        status = src.status("cwa:t1", "cwa:t1")
        if status["state"] == "delivered":
            break
        time.sleep(0.1)
    assert status["state"] == "delivered" and status["files"] == ["christmas_carol.epub"]


def test_openapi_file_lists_the_four_calls():
    spec = yaml.safe_load((KIT / "openapi.yaml").read_text())
    assert set(spec["paths"]) == {"/info", "/search", "/requests", "/requests/{client_ref}"}
    states = spec["components"]["schemas"]["RequestStatus"]["properties"]["state"]["enum"]
    assert set(states) == {"queued", "downloading", "paused", "transferring", "delivered", "done", "failed"}
