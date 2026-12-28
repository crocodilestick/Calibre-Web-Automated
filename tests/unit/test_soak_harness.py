# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Fast checks for the soak harness pieces (tests/soak); the soak itself runs separately."""

import json
import os
import sqlite3
import sys
import threading
import urllib.error
import urllib.request

import pytest

pytestmark = pytest.mark.unit

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tests", "soak"))

import fault_server  # noqa: E402
import library  # noqa: E402
import run  # noqa: E402


def test_parse_weights_rejects_unknown_behaviour():
    assert fault_server.parse_weights("ok=1,hang=2") == {"ok": 1.0, "hang": 2.0}
    with pytest.raises(ValueError):
        fault_server.parse_weights("ok=1,explode=1")


@pytest.mark.parametrize("weights,status", [("ok=1", 200), ("rate_limited=1", 429), ("error=1", 500)])
def test_fault_server_behaviours(weights, status):
    server = fault_server.make_server(0, fault_server.parse_weights(weights), hang_seconds=1, seed=1)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/search?q=river", timeout=5) as r:
                code, body = r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            code, body = e.code, None
        assert code == status
        if status == 200:
            assert body[0]["title"].startswith("river")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/stats", timeout=5) as r:
            assert sum(json.loads(r.read()).values()) == 1
    finally:
        server.shutdown()


def test_library_is_deterministic_and_complete(tmp_path):
    empty = os.path.join(REPO, "empty_library")
    library.build(str(tmp_path / "a"), empty, 120, seed=3)
    library.build(str(tmp_path / "b"), empty, 120, seed=3)

    def rows(lib):
        con = sqlite3.connect(str(lib / "metadata.db"))
        try:
            return con.execute("SELECT b.id, b.title, a.name FROM books b JOIN books_authors_link l ON l.book = b.id "
                               "JOIN authors a ON a.id = l.author ORDER BY b.id").fetchall()
        finally:
            con.close()

    a = rows(tmp_path / "a")
    assert a == rows(tmp_path / "b")
    assert len(a) == 120
    con = sqlite3.connect(str(tmp_path / "a" / "metadata.db"))
    path, name = con.execute("SELECT b.path, d.name FROM books b JOIN data d ON d.book = b.id WHERE b.id = 7").fetchone()
    con.close()
    assert os.path.getsize(tmp_path / "a" / path / f"{name}.epub") > 0


def test_report_marks_freezes_and_lost_writes_as_failures():
    base = {"duration_seconds": 10, "freezes": [], "longest_unresponsive_seconds": 0, "chaos": [],
            "unexpected_exits": 0, "writes": {"acknowledged": 3, "lost": []},
            "resources": {"first": None, "last": None}, "provider_behaviours": None,
            "settings": {"freeze_seconds": 60},
            "requests": {"probe": {"count": 5, "p50": 0.1, "p95": 0.2, "p99": 0.2, "max": 0.2, "errors": {}}}}
    assert "**PASS**" in run.render_markdown(base)
    frozen = dict(base, freezes=[{"start": 1, "end": None, "seconds": 61, "stack_dump": True}])
    assert "**FAIL**" in run.render_markdown(frozen)
    assert "never recovered" in run.render_markdown(frozen)
    lost = dict(base, writes={"acknowledged": 3, "lost": [{"book": 1, "expected": "x", "found": None}]})
    assert "**FAIL**" in run.render_markdown(lost)
