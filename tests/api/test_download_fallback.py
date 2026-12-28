# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A download still works when metadata can't be embedded (calibredb missing or failing)."""

import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def stored_epub(api_app):
    from cps import calibre_db, config
    book = calibre_db.get_book(1)
    data = next(d for d in book.data if d.format == "EPUB")
    folder = os.path.join(config.get_book_path(), book.path)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, data.name + ".epub")
    with open(path, "wb") as f:
        f.write(b"PK stored file")
    yield
    os.remove(path)


def test_falls_back_to_the_stored_file(admin_client, stored_epub, monkeypatch):
    from cps import config, helper
    monkeypatch.setattr(config, "config_embed_metadata", True)
    monkeypatch.setenv("CWA_CALIBRE_DIR", "/nonexistent")
    monkeypatch.setattr(helper, "do_calibre_export", lambda book_id, fmt: (None, None))
    resp = admin_client.get("/download/1/epub")
    assert resp.status_code == 200
    assert resp.get_data() == b"PK stored file"


FAKE_CALIBREDB = """#!{python}
import os, sys, time
# Like calibre: refuses to start while another one is running.
try:
    os.mkdir({lock!r})
except FileExistsError:
    print("Another calibre program such as calibre-server or the main calibre program is running.")
    sys.exit(1)
time.sleep(0.05)
if not os.environ.get("FAKE_NOTHING"):
    arg = lambda name: sys.argv[sys.argv.index(name) + 1]
    folder = os.path.join(arg("--to-dir"), arg("--template"))
    os.makedirs(folder)
    with open(os.path.join(folder, arg("--template") + "." + arg("--formats")), "wb") as f:
        f.write(b"PK exported " + sys.argv[-1 if sys.argv[-1].isdigit() else -3].encode())
os.rmdir({lock!r})
"""


@pytest.fixture
def calibredb(api_app, monkeypatch, tmp_path):
    from cps import config, embed_helper, helper
    script = tmp_path / "calibredb"
    script.write_text(FAKE_CALIBREDB.format(python=sys.executable, lock=str(tmp_path / "running")))
    script.chmod(0o755)
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(embed_helper, "get_calibre_binarypath", lambda name: str(script))
    for module in (embed_helper, helper):
        monkeypatch.setattr(module, "get_temp_dir", lambda: str(temp))
    monkeypatch.setattr(config, "config_embed_metadata", True)
    monkeypatch.setattr(type(config), "config_binariesdir", property(lambda self: str(tmp_path)))
    return temp


def test_exports_wait_for_each_other(calibredb):
    """calibredb refuses to run twice at once, which failed downloads made at the same time."""
    from cps.embed_helper import do_calibre_export
    with ThreadPoolExecutor(6) as pool:
        made = list(pool.map(lambda book_id: do_calibre_export(book_id, "epub"), range(1, 7)))
    for book_id, (folder, name) in enumerate(made, 1):
        with open(os.path.join(folder, name + ".epub"), "rb") as f:
            assert f.read() == b"PK exported %d" % book_id
    assert len({folder for folder, _ in made}) == 6


def test_a_download_is_the_export_and_leaves_nothing_behind(admin_client, stored_epub, calibredb):
    resp = admin_client.get("/download/1/epub")
    assert (resp.status_code, resp.get_data()) == (200, b"PK exported 1")
    assert os.listdir(calibredb) == []


@pytest.mark.parametrize("why", ["busy", "nothing exported"])
def test_a_failed_export_sends_the_stored_file(admin_client, stored_epub, calibredb, monkeypatch, why):
    if why == "busy":  # calibre itself is open on this library
        os.mkdir(calibredb.parent / "running")
    else:
        monkeypatch.setenv("FAKE_NOTHING", "1")
    resp = admin_client.get("/download/1/epub")
    assert (resp.status_code, resp.get_data()) == (200, b"PK stored file")
    assert os.listdir(calibredb) == []
