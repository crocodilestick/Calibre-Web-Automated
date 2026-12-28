# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Libraries > Folders and files > Originals folder."""

import json

import pytest

pytestmark = pytest.mark.webapp


@pytest.fixture
def folder(api_app, tmp_path, monkeypatch):
    import kept_originals
    from cwa_db import CWA_DB
    root = tmp_path / "originals"
    root.mkdir()
    (tmp_path / "run").mkdir()
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(root))
    monkeypatch.setenv("CWA_RUNTIME_DIR", str(tmp_path / "run"))
    CWA_DB().close()

    def clear(store):
        store.con.execute("DELETE FROM cwa_kept_originals")
        store.con.execute("DELETE FROM cwa_kept_originals_state")
        store.con.execute("DELETE FROM cwa_shared_originals")

    with kept_originals.Store() as store:
        clear(store)
        yield root, store
        clear(store)


def _section(page):
    return page.locator("section", has=page.get_by_role("heading", name="Originals folder"))


def test_missing_folder_says_so(page, live_server, folder, monkeypatch):
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(folder[0] / "nope"))
    page.goto(live_server + "/admin/libraries/folders")
    _section(page).get_by_text("Check that the folder is mounted").wait_for()


def test_the_folder_cwa_created_explains_itself(page, live_server, folder, monkeypatch):
    from cps import paths
    monkeypatch.delenv("CWA_ORIGINALS_DIR")
    monkeypatch.setattr(paths, "DEFAULT_ORIGINALS_DIR", str(folder[0] / "mount"))
    monkeypatch.setattr(paths, "default_originals_dir", lambda: str(folder[0]))
    folder[1].set_mode("on")
    page.goto(live_server + "/admin/libraries/folders")
    box = _section(page)
    box.get_by_text(str(folder[0]), exact=True).wait_for()
    box.get_by_text("never changes, moves or deletes the file").wait_for()
    box.get_by_text("To use a folder you already have").wait_for()


def test_first_answer_list_and_import_again(page, live_server, folder):
    import kept_originals
    root, store = folder
    (root / "Carroll").mkdir()
    (root / "Carroll" / "Alice.epub").write_bytes(b"x")
    with open(kept_originals.status_file(), "w") as f:
        json.dump({"found": 2, "problem": None}, f)
    store.set_mode("ask")
    page.goto(live_server + "/admin/libraries/folders")
    box = _section(page)
    box.get_by_text("already holds 2 books").wait_for()
    box.get_by_role("button", name="Import all of them").click()
    box.get_by_text("Watching for new books.").wait_for()
    assert store.mode() == "on"

    store.put("Carroll/Alice.epub", 1, 1, "x", "imported")
    store.put("Dickens/Carol.epub", 1, 1, "y", "changed")
    page.reload()
    box.get_by_text("Dickens/Carol.epub").wait_for()
    box.get_by_label("Show").select_option("changed")
    box.get_by_text("Carroll/Alice.epub").wait_for(state="detached")
    box.get_by_label("Show").select_option("")
    box.get_by_label("Find a file in the originals folder").fill("alice")
    box.get_by_text("Dickens/Carol.epub").wait_for(state="detached")
    box.get_by_role("button", name="Import Carroll/Alice.epub again").click()
    box.get_by_text("Carroll/Alice.epub will be imported again.").wait_for()
    assert store.again_count() == 1
    box.get_by_role("button", name="Pause").click()
    box.get_by_role("button", name="Resume").wait_for()
    assert store.mode() == "paused"


def test_hard_links(page, live_server, folder, monkeypatch):
    import shared_originals
    _root, store = folder
    store.set_mode("on")
    problem = ["other_mount"]
    monkeypatch.setattr(shared_originals, "hard_link_problem", lambda: problem[0])
    page.goto(live_server + "/admin/libraries/folders")
    box = _section(page)
    switch = box.get_by_role("checkbox", name="Hard link PDFs, comics and audiobooks")
    box.get_by_text("Hard link PDFs, comics and audiobooks").click()
    box.get_by_text("A hard link can’t cross mounts.").wait_for()
    assert not switch.is_checked()

    problem[0] = None
    store.con.execute("INSERT INTO cwa_shared_originals VALUES ('a', 'hard', 3145728)")
    with page.expect_response(lambda r: r.request.method == "PATCH"):
        box.get_by_text("Hard link PDFs, comics and audiobooks").click()
    box.get_by_text("1 book so far shares its disk space with the original: 3").wait_for()
    assert switch.is_checked() and shared_originals.hard_links_on(store.con)
