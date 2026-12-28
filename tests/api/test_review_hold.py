# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Books held for review ("Hold new books for review") are nowhere to be found until an
admin approves them, and everything that waited for them then happens."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from conftest import _add_user, login, user_id
from test_api_review import review  # noqa: F401 - fixture

pytestmark = pytest.mark.unit

TITLE, AUTHOR = "Zyxwvut Unseen", "Qwertz Hidden"
URL = "/api/v1/admin/review"


def test_no_page_shows_a_held_book():
    """Every GET route there is, so a new page that forgets CalibreDB.not_held() fails here."""
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hold_sweep.py")
    done = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-3000:]
    # The app logs to stdout too, and a background thread can log after the result.
    result = json.loads(next(line for line in done.stdout.splitlines() if line.startswith('{"importing"')))
    assert result["importing"] == {"reader": []}
    assert result["held"] == {"reader": [], "editor": [], "guest": []}
    # The sweep does look in the right places: the same URLs show the book once it is approved.
    assert result["asked"] > 500 and len(result["released"]["reader"]) > 15


@pytest.fixture
def metadata_db(api_app):
    from cps import config
    return os.path.join(config.config_calibre_dir, "metadata.db")


@pytest.fixture
def hold(review, metadata_db, monkeypatch):  # noqa: F811
    """hold(...) imports a book while holding is on."""
    import book_review
    from cps import ub
    monkeypatch.setattr(book_review, "hold_enabled", lambda: True)

    def add(title=TITLE, author=AUTHOR, **kwargs):
        assert book_review.begin_import(metadata_db) is True
        book_id = review(title, author, **kwargs)
        assert book_review.settle_import(metadata_db)
        assert book_review.is_held(book_id)
        return book_id
    yield add
    ub.session.rollback()
    ub.session.query(ub.BookReviewFloor).delete()
    ub.session.commit()


@pytest.fixture
def editor_client(client):
    from cps import constants, ub
    _add_user(ub, "hold-editor", role=constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_EDIT
              | constants.ROLE_DELETE_BOOKS)
    login(client, "hold-editor")
    yield client
    ub.session.rollback()
    ub.session.query(ub.User).filter(ub.User.name == "hold-editor").delete()
    ub.session.commit()


def _book(book_id):
    from cps import calibre_db
    calibre_db.session.rollback()
    calibre_db.session.expire_all()
    return calibre_db.get_book(book_id)


def test_an_admin_opens_it_but_no_list_has_it(admin_client, hold):
    book_id = hold()
    assert admin_client.get(f"/api/v1/books/{book_id}").get_json()["title"] == TITLE
    assert TITLE not in admin_client.get("/api/v1/books?per_page=100").get_data(as_text=True)
    item, = admin_client.get(URL).get_json()["items"]
    assert item["held"] is True
    summary = admin_client.get(URL + "/summary").get_json()
    assert (summary["holding"], summary["held"], summary["requests"]) == (True, 1, 0)


def test_nobody_puts_it_on_a_shelf_or_edits_it(editor_client, hold):
    from cps import ub
    book_id = hold()
    shelf = ub.Shelf(name="Mine", is_public=0, user_id=user_id(ub, "hold-editor"))
    ub.session.add(shelf)
    ub.session.commit()
    try:
        editor_client.post(f"/shelf/add/{shelf.id}/{book_id}", headers={"X-Requested-With": "XMLHttpRequest"})
        editor_client.post(f"/api/v1/shelves/{shelf.id}/books", json={"book_ids": [book_id]})
        assert ub.session.query(ub.BookShelf).filter(ub.BookShelf.book_id == book_id).count() == 0
    finally:
        ub.session.delete(shelf)
        ub.session.commit()
    for method, url, body in (
            ("patch", f"/api/v1/books/{book_id}", {"title": "Changed"}),
            ("put", f"/api/v1/books/{book_id}", {"title": "Changed"}),
            ("post", f"/api/v1/books/{book_id}/send", {}),
            ("post", f"/api/v1/books/{book_id}/read", {"read": True}),
            ("delete", f"/api/v1/books/{book_id}", None)):
        assert getattr(editor_client, method)(url, json=body).status_code >= 400, (method, url)
    assert _book(book_id).title == TITLE


def test_devices_cannot_find_it(api_app, hold):
    """By uuid (Kobo), and by the names and checksums KOReader sends."""
    from cps import calibre_db
    from cps.progress_syncing import document_links, filename_match
    from cps.progress_syncing.filename_match import _md5
    book_id = hold()
    book = _book(book_id)
    names = filename_match.candidate_names(book.title, [AUTHOR], book.data[0].name, "EPUB")
    with api_app.test_request_context():
        assert calibre_db.get_book_by_uuid(book.uuid) is None
        assert document_links.find_book({"title": TITLE, "authors": AUTHOR}) is None
        assert filename_match.find_by_digest(_md5(sorted(names)[0])) is None


def test_duplicate_scans_leave_it_alone_but_the_review_page_flags_it(admin_client, hold, review):  # noqa: F811
    from cwa_db import CWA_DB
    from cps import duplicate_index
    seen = review("Twice", "Ann Author")
    book_id = hold("Twice", "Ann Author")
    settings = CWA_DB().get_cwa_settings()
    duplicate_index.rebuild_duplicate_index(settings)
    groups = duplicate_index.get_duplicate_groups_from_index(settings, include_dismissed=True)
    assert not {seen, book_id} & {b.id for g in groups for b in g["books"]}
    assert duplicate_index.books_with_duplicates(settings, [book_id]) == {book_id}


@pytest.fixture
def after(api_app, monkeypatch):
    """What approving set off: sends as (user, book), deliveries and scans as book ids."""
    from cps import editbooks, ub
    from cps.api import review as api
    seen = {"sent": [], "delivered": [], "scanned": []}
    monkeypatch.setattr(api.WorkerThread, "add", lambda name, task: seen["sent"].append((name, task.book_id)))
    monkeypatch.setattr(api, "deliver_pending", lambda book_ids: seen["delivered"].extend(book_ids))
    monkeypatch.setattr(editbooks, "_queue_duplicate_scan_after_change", lambda ids: seen["scanned"].extend(ids))
    for name in ("reader", "german"):
        user = ub.session.query(ub.User).filter(ub.User.name == name).one()
        user.auto_send_enabled, user.kindle_mail = True, f"{name}@kindle.test"
    ub.session.commit()
    yield seen
    for name in ("reader", "german"):
        user = ub.session.query(ub.User).filter(ub.User.name == name).one()
        user.auto_send_enabled, user.kindle_mail = False, ""
    ub.session.commit()


def test_approving_makes_it_new_today_and_runs_what_waited(admin_client, hold, after):
    book_id, own = hold(), hold("Zyxwvut Two", path="/in/German/a.epub")
    started = datetime.now(timezone.utc) - timedelta(seconds=2)
    result = admin_client.post(URL + "/bulk", json={"action": "approve", "held": True}).get_json()
    assert result["count"] == 2
    assert {book_id, own} <= {b["id"] for b in admin_client.get("/api/v1/books?per_page=100").get_json()["items"]}
    for stamp in (_book(book_id).timestamp, _book(book_id).last_modified):
        assert (stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)) >= started
    # The one from the user's own ingest subfolder goes to that user only.
    assert sorted(after["sent"]) == [("german", book_id), ("german", own), ("reader", book_id)]
    assert sorted(after["delivered"]) == sorted(after["scanned"]) == [book_id, own]
    assert admin_client.get(URL + "/summary").get_json()["held"] == 0


def test_approving_a_visible_book_changes_no_dates_and_sends_nothing(admin_client, review, after):  # noqa: F811
    book_id = review("Plain Book")
    before = _book(book_id).timestamp
    admin_client.post(f"{URL}/{book_id}", json={"action": "approve"})
    assert _book(book_id).timestamp == before
    assert after == {"sent": [], "delivered": [], "scanned": []}


def test_a_requested_book_says_it_waits(admin_client, hold, monkeypatch):
    import cwa_external_downloads as downloads
    from cps.api import download_sources as api
    book_id = hold()
    row = downloads.add(user_id=1, user_name="admin", source="s", source_id="1", title=TITLE, authors=AUTHOR,
                        kind="ebooks", send_to_ereader=False)
    downloads.record_import(row["client_ref"], book_id=book_id)
    shown = admin_client.get(f"/api/v1/downloads/{row['id']}").get_json()
    assert (shown["state"], shown["book_id"]) == ("in_review", None)
    assert downloads.get(row["id"])["delivered"] == 0
    shelved = []
    monkeypatch.setattr(api, "_shelve", lambda user, book: shelved.append(book))
    admin_client.post(f"{URL}/{book_id}", json={"action": "approve"})
    assert shelved == [book_id]
    shown = admin_client.get(f"/api/v1/downloads/{row['id']}").get_json()
    assert (shown["state"], shown["book_id"]) == ("in_library", book_id)


def test_summary_is_for_admins(reader_client):
    assert reader_client.get(URL + "/summary").status_code == 403
