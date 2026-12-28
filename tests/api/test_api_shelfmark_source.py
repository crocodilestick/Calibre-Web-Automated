# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Shelfmark as a download source: search, release pick, queue status, and matching the delivered
book by title (Shelfmark writes no import manifest)."""

import json
from urllib.parse import unquote

import pytest

# Up here, not inside a test: by then "conftest" can be the one of the web app tests.
from conftest import login
from test_api_download_sources import _Resp, _configure

URL = "http://shelfmark.test:8084"
SID = "shelf1"
KEY = "shelfmark-key"
SOURCE = {"id": SID, "kind": "shelfmark", "name": "Shelfmark", "url": URL, "enabled": True, "options": {},
          "info": {"kinds": ["ebooks", "audiobooks"], "scopes": ["both"], "options": []}}


def _book(pid, title, authors=("Frank Herbert",), **extra):
    book = {"provider": "hardcover", "provider_id": pid, "provider_display_name": "Hardcover", "title": title,
            "authors": list(authors), "isbn_13": None, "publish_year": 1965, "series_name": "Dune",
            "series_position": 1, "cover_url": "/api/covers/x"}
    book.update(extra)
    return book


class FakeShelfmark:
    def __init__(self):
        self.calls = []
        self.books = [_book("427363", "Dune"), _book("427364", "Children of Dune"),
                      _book("bad id/with slash", "Broken")]
        self.releases = [
            {"source": "prowlarr", "source_id": "pdf-1", "title": "Children of Dune.pdf", "format": "pdf",
             "seeders": 90},
            {"source": "prowlarr", "source_id": "epub-few", "title": "Children of Dune.epub", "format": "epub",
             "seeders": 2},
            {"source": "direct_download", "source_id": "epub-many", "title": "Children of Dune (epub)",
             "format": "epub", "seeders": 40},
        ]
        self.queue = {"queued": {}, "downloading": {}, "complete": {}, "error": {}}
        self.queued = []

    def named(self, title):
        for release in self.releases:
            release["title"] = title

    def request(self, method, url, json=None, params=None, timeout=None, allow_redirects=None, headers=None):
        assert url.startswith(URL) and allow_redirects is False
        path = url[len(URL):]
        self.calls.append((method, path, params, json))
        if headers.get("X-Api-Key") != KEY:
            return _Resp(401, {"error": "Unauthorized"})
        if path == "/api/status":
            return _Resp(200, self.queue)
        if path == "/api/metadata/search":
            return _Resp(200, {"books": self.books, "provider": "hardcover", "page": 1, "total_found": 3,
                               "has_more": False})
        if path == "/api/releases":
            return _Resp(200, {"releases": self.releases, "book": {}, "sources_searched": ["prowlarr"]})
        if method == "DELETE" and path.startswith("/api/download/") and path.endswith("/cancel"):
            task_id = unquote(path[len("/api/download/"):-len("/cancel")])
            for state in ("queued", "downloading"):
                if task_id in self.queue.get(state, {}):
                    self.queue.setdefault("cancelled", {})[task_id] = {**self.queue[state].pop(task_id),
                                                                      "status_message": "Cancelled"}
                    return _Resp(200, {"status": "cancelled", "book_id": task_id})
            return _Resp(404, {"error": "Failed to cancel download or book not found"})
        if path == "/api/releases/download":
            self.queued.append(json)
            self.queue["queued"][json["source_id"]] = {"id": json["source_id"], "progress": 0, "status": "queued"}
            return _Resp(200, {"status": "queued", "priority": 0})
        return _Resp(404, {"error": "nope"})


@pytest.fixture
def shelfmark(api_app, monkeypatch):
    from cps import config
    from cps.services import download_sources
    app = FakeShelfmark()
    monkeypatch.setattr(download_sources.requests, "request", app.request)
    _configure(config, monkeypatch, [dict(SOURCE)], {SID: {"key": KEY}})
    import cwa_external_downloads
    with cwa_external_downloads._connect() as con:
        con.execute("DELETE FROM cwa_external_downloads")
    yield app


def _request(client, item_id="hardcover:427364", title="Children of Dune", **extra):
    body = {"source": SID, "item_id": item_id, "title": title, "authors": ["Frank Herbert"]}
    body.update(extra)
    return client.post("/api/v1/downloads", json=body)


class TestPicking:
    def test_epub_with_best_availability_wins(self):
        from cps.services.download_sources.shelfmark import pick_release
        assert pick_release(FakeShelfmark().releases)["source_id"] == "epub-many"

    def test_audiobooks_prefer_m4b(self):
        from cps.services.download_sources.shelfmark import pick_release
        rel = [{"source": "a", "source_id": "1", "format": "mp3", "seeders": 50},
               {"source": "a", "source_id": "2", "format": "m4b", "seeders": 1}]
        assert pick_release(rel, "audiobooks")["source_id"] == "2"

    def test_format_from_title_when_missing(self):
        from cps.services.download_sources.shelfmark import pick_release, release_format
        rel = [{"source": "prowlarr", "source_id": "a", "title": "Project Hail Mary AZW3", "format": None, "seeders": 90},
               {"source": "prowlarr", "source_id": "b", "title": "Project Hail Mary - Andy Weir EPUB", "format": None,
                "seeders": 3}]
        assert release_format(rel[0]) == "azw3"
        assert pick_release(rel)["source_id"] == "b"
        assert release_format({"title": "Dune (1965)"}) == ""

    def test_release_names_and_sizes(self, monkeypatch):
        from cps.services.download_sources.shelfmark import _name
        assert _name("Daisy Jones &amp;amp;amp; The Six", 500) == "Daisy Jones & The Six"
        assert _name("AT&T", 500) == "AT&T" and _name(None, 500) is None

    def test_another_book_is_never_picked(self):
        from cps.services.download_sources.shelfmark import pick_release
        wanted = {"title": "Persuasion", "authors": ["Jane Austen"]}
        other = {"source": "prowlarr", "source_id": "a", "seeders": 68, "format": None,
                 "title": "Influence: The Psychology of Persuasion by Robert Cialdini EPUB"}
        right = {"source": "prowlarr", "source_id": "b", "seeders": 1, "format": None,
                 "title": "Jane Austen - Persuasion [PDF]"}
        assert pick_release([other, right], wanted=wanted)["source_id"] == "b"
        assert pick_release([other], wanted=wanted) is None

    def test_a_name_with_the_author_beats_a_better_format(self):
        from cps.services.download_sources.shelfmark import pick_release
        rel = [{"source": "p", "source_id": "a", "title": "The Time Machine EPUB", "seeders": 9},
               {"source": "p", "source_id": "b", "title": "The Time Machine - H. G. Wells PDF", "seeders": 1}]
        assert pick_release(rel, wanted={"title": "The Time Machine", "authors": ["H. G. Wells"]})["source_id"] == "b"

    def test_a_file_nobody_offers_comes_last(self):
        from cps.services.download_sources.shelfmark import pick_release
        rel = [{"source": "p", "source_id": "a", "title": "Dracula - Bram Stoker EPUB", "seeders": 0},
               {"source": "p", "source_id": "b", "title": "Dracula - Bram Stoker MOBI", "seeders": 37}]
        assert pick_release(rel)["source_id"] == "b"
        assert pick_release(rel[:1])["source_id"] == "a"
        # Sources that don't count them, such as direct downloads
        assert pick_release([dict(rel[0], source_id="c", seeders=None), rel[1]])["source_id"] == "c"

    def test_nothing_usable(self):
        from cps.services.download_sources.shelfmark import pick_release
        assert pick_release([{"title": "no ids"}]) is None


class TestShelfmark:
    def test_listed_first_with_hint(self, admin_client, shelfmark):
        kinds = admin_client.get("/api/v1/admin/download-sources").get_json()["kinds"]
        assert kinds[0]["kind"] == "shelfmark"
        assert kinds[0]["url_hint"].startswith("http://")

    def test_connection_test_uses_status(self, admin_client, shelfmark):
        body = admin_client.post("/api/v1/admin/download-sources/test", json={"source": SID}).get_json()
        assert body["reachable"] and body["key_valid"]
        assert shelfmark.calls[-1][1] == "/api/status"

    def test_wrong_key(self, admin_client, shelfmark):
        body = admin_client.post("/api/v1/admin/download-sources/test",
                                 json={"kind": "shelfmark", "url": URL, "key": "wrong"}).get_json()
        assert body["key_valid"] is False

    def test_search(self, admin_client, shelfmark):
        body = admin_client.post(f"/api/v1/download-sources/{SID}/search",
                                 json={"q": "dune", "kind": "audiobooks"}).get_json()
        method, path, params, __ = shelfmark.calls[-1]
        assert path == "/api/metadata/search" and params["query"] == "dune" and params["content_type"] == "audiobook"
        ids = [i["id"] for i in body["items"]]
        assert ids == ["hardcover:427363", "hardcover:427364"]  # the id CWA can't carry is left out
        first = body["items"][0]
        assert first["series"] == {"name": "Dune", "index": "1"} and {"label": "Year", "value": "1965"} in first["stats"]
        assert first["badges"] == [{"label": "Hardcover", "tone": "muted"}]

    def test_request_queues_best_release(self, admin_client, shelfmark):
        resp = _request(admin_client)
        assert resp.status_code == 202
        lookup = next(c for c in shelfmark.calls if c[1] == "/api/releases")
        assert lookup[2]["provider"] == "hardcover" and lookup[2]["book_id"] == "427364"
        assert shelfmark.queued[0]["source_id"] == "epub-many"
        body = resp.get_json()
        assert "Children of Dune (epub)" in body["message"]
        import cwa_external_downloads as d
        assert d.get(body["download"]["id"])["remote_id"] == "epub-many"

    def test_no_release(self, admin_client, shelfmark):
        shelfmark.releases = []
        resp = _request(admin_client)
        assert resp.status_code == 409 and "no release" in resp.get_json()["error"]["message"]

    def test_no_clear_file_lets_the_person_choose(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        book = {"title": "Persuasion", "authors": ["Jane Austen"]}
        resp = _request(admin_client, **book)
        assert resp.status_code == 409 and not shelfmark.queued
        error = resp.get_json()["error"]
        assert error["code"] == "pick_file" and "“Persuasion” by Jane Austen" in error["message"]
        assert d.list_requests()[1] == 0  # no failed download is left behind

        files = admin_client.post(f"/api/v1/download-sources/{SID}/files",
                                  json=dict(book, item_id="hardcover:427364")).get_json()["items"]
        assert [f["id"] for f in files] == ["epub-many", "epub-few", "pdf-1"]  # all of them
        assert files[0]["format"] == "epub" and files[0]["availability"] == 40 and "raw" not in files[0]

        assert _request(admin_client, file_id="pdf-1", **book).status_code == 202
        assert shelfmark.queued == [shelfmark.releases[0]]

    def test_only_listed_files_can_be_chosen(self, admin_client, shelfmark):
        resp = _request(admin_client, file_id="made-up")
        assert resp.status_code == 409 and "no longer listed" in resp.get_json()["error"]["message"]
        assert not shelfmark.queued

    def test_admin_chooses_while_approving(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        row = d.add(user_id=2, user_name="anna", source=SID, source_id="hardcover:427364", title="Persuasion",
                    authors="Jane Austen", state=d.WAITING)
        resp = admin_client.post(f"/api/v1/downloads/{row['id']}/approve")
        assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "pick_file"
        assert d.get(row["id"])["state"] == d.WAITING
        assert admin_client.post(f"/api/v1/downloads/{row['id']}/approve", json={"file_id": "pdf-1"}).status_code == 200
        assert d.get(row["id"])["remote_id"] == "pdf-1" and len(shelfmark.queued) == 1

    def test_files_need_the_right_to_download(self, client, shelfmark):
        assert client.post(f"/api/v1/download-sources/{SID}/files",
                           json={"item_id": "hardcover:427364"}).status_code in (401, 403)

    def test_progress_then_title_match(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        shelfmark.named("Dune - Frank Herbert")
        download = _request(admin_client, item_id="hardcover:427363", title="Dune", force=True).get_json()["download"]
        shelfmark.queue = {"downloading": {"epub-many": {"progress": 40, "status": "downloading"}}}
        d.update(download["id"], progress=None)
        body = admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()
        assert body["state"] == "downloading" and body["progress"] == pytest.approx(0.4)
        # Finished: Shelfmark wrote the file to the ingest folder; the seeded Dune stands in for the import.
        shelfmark.queue = {"complete": {"epub-many": {"progress": 100, "status": "complete"}}}
        d.update(download["id"], progress=None)
        with d._connect() as con:
            con.execute("UPDATE cwa_external_downloads SET after_book_id = 0 WHERE id = ?", (download["id"],))
        from cps.api import download_sources as api
        assert api.check_open_requests() == 1
        row = d.get(download["id"])
        assert row["state"] == "in_library" and row["book_id"] == 1

    @pytest.mark.parametrize("filename", [
        "Influence_ The Psychology of Persuasion by Robert Cialdini EPUB.epub",  # Shelfmark's default
        "whatever the admin set up.epub",
    ])
    def test_a_chosen_file_that_is_another_book_arrives(self, admin_client, shelfmark, filename):
        """Asked for Persuasion, chose Influence: done when Influence is in, not a day later."""
        import cwa_external_downloads as d
        import original_uploads
        from cps import calibre_db, db
        from cps.api import download_sources as api
        shelfmark.named("Influence: The Psychology of Persuasion by Robert Cialdini EPUB")
        download = _request(admin_client, title="Persuasion", authors=["Jane Austen"],
                            file_id="epub-many").get_json()["download"]
        # The last book of the library stands in for the import.
        book = calibre_db.session.query(db.Books).order_by(db.Books.id.desc()).first()
        with d._connect() as con:
            con.execute("UPDATE cwa_external_downloads SET after_book_id = ? WHERE id = ?", (book.id, download["id"]))
        release = "Influence: The Psychology of Persuasion by Robert Cialdini EPUB"
        if filename.startswith("whatever"):  # then the release's name has to say which book it is
            release = "{} and more by {} EPUB".format(book.title, book.authors[0].name)
        shelfmark.queue = {"complete": {"epub-many": {"progress": 100, "format": "epub", "title": release}}}
        d.update(download["id"], progress=None)
        api.check_open_requests()
        assert d.get(download["id"])["state"] == "importing"  # not in yet

        with d._connect() as con:
            con.execute("UPDATE cwa_external_downloads SET after_book_id = ? WHERE id = ?",
                        (book.id - 1, download["id"]))
        with original_uploads._cwa() as cwa:
            cwa.execute("DELETE FROM cwa_original_uploads WHERE book_id = ?", (book.id,))
            cwa.execute("INSERT INTO cwa_original_uploads (library_uuid, book_id, book_uuid, format, original_sha256,"
                        " original_size, filename) VALUES ('', ?, ?, 'EPUB', '', 1, ?)", (book.id, book.uuid, filename))
        d.update(download["id"], progress=None)
        api.check_open_requests()
        row = d.get(download["id"])
        assert (row["state"], row["book_id"]) == ("in_library", book.id)
        with original_uploads._cwa() as cwa:
            cwa.execute("DELETE FROM cwa_original_uploads WHERE book_id = ?", (book.id,))

    def test_checked_while_it_is_being_sent(self, admin_client, shelfmark):
        """Shelfmark's file search takes seconds, and the status check runs meanwhile."""
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        row = d.add(user_id=1, user_name="admin", source=SID, source_id="hardcover:427364", title="Persuasion")
        api.check_open_requests()
        assert d.get(row["id"])["state"] == "queued"
        with d._connect() as con:  # the server stopped in the middle of it
            con.execute("UPDATE cwa_external_downloads SET updated_at = '2020-01-01T00:00:00Z' WHERE id = ?", (row["id"],))
        api.check_open_requests()
        assert d.get(row["id"])["state"] == "failed"

    def test_forgotten_after_delivery(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        shelfmark.named("Not In This Library - Frank Herbert")
        download = _request(admin_client, title="Not In This Library").get_json()["download"]
        shelfmark.queue = {"complete": {"epub-many": {"progress": 100}}}
        for shelfmark.queue in (shelfmark.queue, {}):
            d.update(download["id"], progress=None)
            api.check_open_requests()
        assert d.get(download["id"])["state"] == "importing"

    def test_no_match_waits_then_gives_up(self, admin_client, shelfmark, monkeypatch):
        import cwa_external_downloads as d
        from cps.api import download_sources as api
        shelfmark.named("Not In This Library - Frank Herbert")
        download = _request(admin_client, item_id="hardcover:427364", title="Not In This Library").get_json()["download"]
        shelfmark.queue = {"complete": {"epub-many": {"progress": 100}}}
        d.update(download["id"], progress=None)
        api.check_open_requests()
        assert d.get(download["id"])["state"] == "importing"
        with d._connect() as con:
            con.execute("UPDATE cwa_external_downloads SET started_at = '2020-01-01T00:00:00Z' WHERE id = ?",
                        (download["id"],))
        api.check_open_requests()
        row = d.get(download["id"])
        assert row["state"] == "failed" and "no matching book" in row["error"]

    def test_long_release_id_is_tracked(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        long_id = "release:" + "a" * 40 + "&name=Children+of+Dune" + "&mirror=x" * 80
        shelfmark.releases = [{"source": "prowlarr", "source_id": long_id, "title": "Children of Dune EPUB",
                               "format": None, "seeders": 5}]
        body = _request(admin_client).get_json()
        stored = d.get(body["download"]["id"])["remote_id"]
        assert stored.startswith("sha256:") and len(stored) <= 128
        assert shelfmark.queued[0]["source_id"] == long_id  # Shelfmark gets the whole release
        assert "(EPUB)" in body["message"]
        shelfmark.queue = {"downloading": {long_id: {"progress": 60}}}
        d.update(body["download"]["id"], progress=None)
        status = admin_client.get(f"/api/v1/downloads/{body['download']['id']}").get_json()
        assert status["state"] == "downloading" and status["progress"] == pytest.approx(0.6)

    def test_failed_download(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        download = _request(admin_client).get_json()["download"]
        shelfmark.queue = {"error": {"epub-many": {"progress": 10, "status_message": "All mirrors failed"}}}
        d.update(download["id"], progress=None)
        body = admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()
        assert body["state"] == "failed" and "mirrors" in body["error"]

    @pytest.mark.parametrize("message,note", [
        ("Fetching metadata · 0 seeds", "Nobody offers"), ("Downloading · 12 seeds", None),
        ("Downloading · 10 seeds", None), (None, None)])
    def test_a_file_nobody_offers_says_so(self, admin_client, shelfmark, message, note):
        import cwa_external_downloads as d
        download = _request(admin_client).get_json()["download"]
        shelfmark.queue = {"downloading": {"epub-many": {"progress": 0, "status_message": message}}}
        d.update(download["id"], progress=None)
        body = admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()
        assert body["state"] == "downloading"
        assert note in body["error"] if note else body["error"] is None

    def test_shelfmark_gave_up(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        download = _request(admin_client).get_json()["download"]
        shelfmark.queue = {"cancelled": {"epub-many": {"progress": 0, "status_message": "Cancelled"}}}
        d.update(download["id"], progress=None)
        body = admin_client.get(f"/api/v1/downloads/{download['id']}").get_json()
        assert body["state"] == "failed" and "didn't move for too long" in body["error"]

    def test_the_best_file_has_no_availability(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        for release in shelfmark.releases:
            release["seeders"] = 0
        resp = _request(admin_client)
        assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "pick_file"
        assert "availability 0" in resp.get_json()["error"]["message"]
        assert not shelfmark.queued and not d.list_requests()[1]
        # Chosen by hand, it goes ahead.
        assert _request(admin_client, file_id="epub-few").status_code == 202

    def test_internal_hook_checks_open_requests(self, api_app, shelfmark, monkeypatch):
        from cps.api import download_sources as api
        calls = []
        monkeypatch.setattr(api, "check_open_requests", lambda: calls.append(1) or 0)
        from cps import cwa_functions
        with api_app.test_request_context("/cwa-internal/external-download-imported", method="POST",
                                          json={"check_open": True}):
            fn = getattr(cwa_functions.cwa_internal_external_download_imported, "__wrapped__",
                         cwa_functions.cwa_internal_external_download_imported)
            resp, status = fn()
        assert status == 200 and calls == [1]


class TestCancel:
    def _cancel(self, client, download):
        return client.post(f"/api/v1/downloads/{download['id']}/cancel")

    def test_stops_it_in_shelfmark_too(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        long_id = "magnet:?xt=urn:btih:abc&tr=https://tracker.test/a b/" + "x" * 200
        shelfmark.releases = [{"source": "prowlarr", "source_id": long_id, "title": "Children of Dune EPUB",
                               "seeders": 5}]
        download = _request(admin_client).get_json()["download"]
        assert download["can_cancel"]
        resp = self._cancel(admin_client, download)
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["state"] == "cancelled" and body["error"] is None and not body["can_cancel"]
        assert list(shelfmark.queue["cancelled"]) == [long_id]
        # A status check that had already begun doesn't turn it into a failure.
        assert d.update(download["id"], only_from=d.DOWNLOADING, state=d.FAILED)["state"] == "cancelled"
        assert not d.has_open()
        assert self._cancel(admin_client, download).status_code == 409

    def test_already_delivered(self, admin_client, shelfmark):
        download = _request(admin_client).get_json()["download"]
        shelfmark.queue = {"complete": {"epub-many": {"progress": 100}}}
        resp = self._cancel(admin_client, download)
        assert resp.status_code == 409 and "already finished" in resp.get_json()["error"]["message"]
        import cwa_external_downloads as d
        assert d.get(download["id"])["state"] == "downloading"

    def test_shelfmark_unreachable(self, admin_client, shelfmark, monkeypatch):
        import requests
        import cwa_external_downloads as d
        from cps.services import download_sources
        download = _request(admin_client).get_json()["download"]

        def down(*a, **k):
            raise requests.ConnectionError("down")
        monkeypatch.setattr(download_sources.requests, "request", down)
        assert self._cancel(admin_client, download).status_code >= 400
        assert d.get(download["id"])["state"] == "downloading"

    def test_while_it_is_being_sent(self, admin_client, shelfmark):
        import cwa_external_downloads as d
        row = d.add(user_id=1, user_name="admin", source=SID, source_id="hardcover:1", title="X", state=d.QUEUED)
        assert self._cancel(admin_client, row).get_json()["error"]["code"] == "still_sending"

    def test_who_may(self, api_app, admin_client, shelfmark):
        import cwa_external_downloads as d
        from cps import ub
        reader = ub.session.query(ub.User).filter(ub.User.name == "reader").first().id
        theirs = d.add(user_id=reader, user_name="reader", source=SID, source_id="hardcover:1", title="X",
                       state=d.WAITING)
        admins = d.add(user_id=1, user_name="admin", source=SID, source_id="hardcover:2", title="Y", state=d.WAITING)
        # An admin declines somebody else's waiting request; the person takes their own back.
        assert self._cancel(admin_client, theirs).status_code == 409
        client = api_app.test_client()
        login(client, "reader")
        assert self._cancel(client, admins).status_code == 404
        assert self._cancel(client, theirs).get_json()["state"] == "cancelled"
        # An admin stopping somebody's download leaves their name.
        d.update(theirs["id"], state=d.DOWNLOADING, remote_id="gone")
        assert self._cancel(admin_client, theirs).get_json()["error"] == "Cancelled by admin"

    def test_a_source_that_cannot_stop(self, admin_client, shelfmark, monkeypatch):
        from cps.services.download_sources.shelfmark import ShelfmarkSource
        monkeypatch.setattr(ShelfmarkSource, "cancel", lambda *a: None)
        download = _request(admin_client).get_json()["download"]
        body = self._cancel(admin_client, download).get_json()
        assert body["state"] == "cancelled" and "may still arrive" in body["error"]


def test_ingest_has_open(shelfmark):
    import cwa_external_downloads as d
    assert d.has_open() is False
    row = d.add(user_id=1, user_name="admin", source=SID, source_id="x", title="T", authors="", kind="ebooks",
                send_to_ereader=False)
    assert d.has_open() is True
    d.update(row["id"], state=d.FAILED)
    assert d.has_open() is False
