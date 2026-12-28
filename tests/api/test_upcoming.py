# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Upcoming list (cps/api/upcoming.py) with a fake source and a fake metadata provider. No network."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from conftest import login

pytestmark = pytest.mark.unit

TITLE, AUTHOR = "The Unwritten Sequel", "Ada Quill"
SOON = (date.today() + timedelta(days=60)).isoformat()


class FakeSource:
    """A source with files: what ``items`` says, one download at a time."""
    has_releases = False

    def __init__(self):
        self.items, self.requests, self.error = [], [], None
        self.answer = {"state": "downloading", "progress": 0.1}

    def search(self, query, kind="ebooks", page=1, scope="both"):
        if self.error:
            raise self.error
        self.query = query
        return {"items": self.items, "found": len(self.items), "has_more": False}

    def request(self, item, client_ref, requested_by, kind="ebooks", release=None):
        self.requests.append((item["id"], client_ref, requested_by, release))
        return {"remote_id": "R", "duplicate": False, "message": None}

    def status(self, client_ref, remote_id):
        return self.answer


def item(iid, title=TITLE, authors=(AUTHOR,), language="en", formats=("epub",), **extra):
    return dict({"id": iid, "title": title, "authors": list(authors), "language": language,
                 "formats": list(formats)}, **extra)


@pytest.fixture
def source(api_app, monkeypatch):
    import cwa_wanted_books as books
    from cps.api import download_sources as api
    fake = FakeSource()
    row = {"id": "src1", "name": "Fake", "kind": "library_api"}
    monkeypatch.setattr(api, "_all", lambda: [row])
    monkeypatch.setattr(api, "_usable", bool)
    monkeypatch.setattr(api, "_usable_sources", lambda: [row])
    monkeypatch.setattr(api, "_adapter", lambda *a, **k: fake)
    monkeypatch.setattr(api, "REFRESH_EVERY", 0)

    def clear():
        with books._connect() as con:
            con.execute("DELETE FROM cwa_external_downloads")
            con.execute("DELETE FROM cwa_wanted_books")
    clear()
    yield fake
    clear()


@pytest.fixture
def reader(api_app):
    """A second browser, beside admin_client: a user without upload rights."""
    client = api_app.test_client()
    login(client, "reader")
    return client


@pytest.fixture
def provider(api_app, monkeypatch):
    """One metadata provider; set ``dates`` to what it knows."""
    from cps import metadata_helper
    from cps.api import upcoming

    class Provider:
        __id__, __name__, active, provides = "fakebooks", "Fake Books", True, None
        dates = {TITLE: SOON}
        down = False

        def search(self, query, generic_cover="", locale="en"):
            if self.down:
                raise RuntimeError("down")
            return [SimpleNamespace(id=t, title=t, authors=[AUTHOR], publishedDate=when, identifiers={}, languages=[],
                                    series="", series_index=1, cover="https://covers.test/1.jpg")
                    for t, when in self.dates.items()]
    fake = Provider()
    monkeypatch.setattr(upcoming, "_date_providers", lambda: [fake])
    monkeypatch.setattr(metadata_helper, "metadata_providers", [fake])
    monkeypatch.setattr(metadata_helper, "_refusals", {})
    monkeypatch.setattr(metadata_helper, "_CALL_GAP_SECONDS", 0)
    return fake


def add(client, status=201, **extra):
    body = dict({"title": TITLE, "authors": [AUTHOR], "language": "en"}, **extra)
    r = client.post("/api/v1/upcoming", json=body)
    assert r.status_code == status, r.get_json()
    return r.get_json()


def rows():
    import cwa_external_downloads as d
    return d.list_wanted()


def the_book():
    import cwa_wanted_books as books
    return books.get(rows()[0]["wanted_id"])


def run(app):
    from cps.api import upcoming
    with app.app_context():
        return upcoming.run_due()


def poll(app):
    from cps.api import download_sources
    with app.app_context():
        download_sources.check_open_requests()


def due(**fields):
    import cwa_wanted_books as books
    books.update(rows()[0]["wanted_id"], next_try="2020-01-01T00:00:00Z", **fields)


@pytest.fixture
def library():
    """Adds books to the library the way an import would, and takes them out again."""
    import uuid
    from cps import calibre_db, db, ub
    made = []

    def new(title=TITLE, author=AUTHOR, language=None):
        session = calibre_db.session
        who = session.query(db.Authors).filter(db.Authors.name == author).first() or db.Authors(author, author)
        book = db.Books(title, title, author, datetime.now(timezone.utc), datetime(2027, 1, 1), "1.0",
                        datetime.now(timezone.utc), "x", 0, [who], [])
        book.authors = [who]
        book.uuid = str(uuid.uuid4())
        if language:
            book.languages.append(session.query(db.Languages).filter(db.Languages.lang_code == language).first()
                                  or db.Languages(language))
        session.add(book)
        session.commit()
        made.append(book.id)
        return book.id
    yield new
    for book_id in made:
        calibre_db.session.query(db.Books).filter(db.Books.id == book_id).delete()
        ub.session.query(ub.BookReview).filter(ub.BookReview.book_id == book_id).delete()
        ub.session.query(ub.BookShelf).filter(ub.BookShelf.book_id == book_id).delete()
    calibre_db.session.commit()
    ub.session.commit()


# ---- the list ---------------------------------------------------------------------------

def test_lookup_puts_unreleased_books_first(admin_client, source, provider):
    provider.dates = {"An Older Book": "2019-05-01", "Undated": "", TITLE: SOON}
    r = admin_client.post("/api/v1/upcoming/lookup", json={"q": "ada quill"}).get_json()
    assert [(i["title"], i["release_date"], i["out"]) for i in r["items"]] == [
        (TITLE, SOON, False), ("Undated", None, False), ("An Older Book", "2019-05-01", True)]
    assert r["answered"] and r["items"][0]["provider_name"] == "Fake Books"
    r = admin_client.post("/api/v1/upcoming/lookup", json={"q": "an older book ada quill"}).get_json()
    assert [i["title"] for i in r["items"]] == [TITLE, "An Older Book", "Undated"]


def test_waits_for_the_release_day(admin_client, source, provider, api_app):
    entry = add(admin_client, release_date=SOON, date_source="fakebooks")["entry"]
    assert entry["state"] == "looking" and entry["book"]["date_source_name"] == "Fake Books"
    assert entry["book"]["next_try"][:10] in (SOON, (date.fromisoformat(SOON) - timedelta(days=1)).isoformat())
    source.items = [item("1")]
    assert run(api_app) == 0 and not source.requests
    assert add(admin_client, status=200)["duplicate"] is True
    assert admin_client.delete("/api/v1/upcoming/%d" % entry["id"]).status_code == 204
    assert admin_client.get("/api/v1/upcoming").get_json()["items"] == []


def test_type_your_own_date(admin_client, source, provider, api_app):
    """No provider knows it: the date someone types counts, and providers don't change it later."""
    provider.dates = {}
    entry = add(admin_client)["entry"]
    assert entry["book"]["release_date"] is None
    url = "/api/v1/upcoming/%d" % entry["id"]
    assert admin_client.patch(url, json={"release_date": "soon"}).status_code == 400
    typed = admin_client.patch(url, json={"release_date": SOON}).get_json()["book"]
    assert (typed["release_date"], typed["date_source"]) == (SOON, "typed")
    assert the_book()["next_check"] is None

    provider.dates = {TITLE: "2027-12-01"}
    run(api_app)
    assert the_book()["release_date"] == SOON
    # Taking it off again asks the providers.
    admin_client.patch(url, json={"release_date": None})
    run(api_app)
    assert (the_book()["release_date"], the_book()["date_source"]) == ("2027-12-01", "fakebooks")


def test_typed_while_adding(admin_client, source, provider):
    book = add(admin_client, release_date=SOON)["entry"]["book"]
    assert (book["release_date"], book["date_source"]) == (SOON, "typed")
    add(admin_client, status=400, title="Another", release_date="31.12.2027")
    add(admin_client, status=400, title="Another", authors=[])


def test_a_moved_date_moves_the_first_search(admin_client, source, provider, api_app):
    import cwa_wanted_books as books
    add(admin_client, release_date=SOON, date_source="fakebooks")
    later = (date.today() + timedelta(days=200)).isoformat()
    provider.dates = {TITLE: later}
    books.update(the_book()["id"], next_check="2020-01-01T00:00:00Z")
    run(api_app)
    assert the_book()["release_date"] == later and the_book()["next_try"] > SOON
    # A provider that doesn't answer changes nothing.
    provider.down = True
    books.update(the_book()["id"], next_check="2020-01-01T00:00:00Z")
    run(api_app)
    assert the_book()["release_date"] == later and the_book()["next_check"] > "2026"


# ---- who may, and the admin's OK ----------------------------------------------------------

def test_everyone_may_wait_but_needs_an_ok(admin_client, reader, source, provider, api_app):
    source.items = [item("1")]
    entry = add(reader, out=True)["entry"]
    assert entry["state"] == "waiting_approval"
    assert run(api_app) == 0
    waiting = admin_client.get("/api/v1/downloads?all=1&waiting=1").get_json()["items"]
    assert [(w["title"], w["upcoming"]) for w in waiting] == [(TITLE, True)]
    assert admin_client.get("/api/v1/admin/upcoming").get_json()["items"] == []
    r = admin_client.post("/api/v1/downloads/%d/approve" % entry["id"])
    assert r.get_json()["state"] == "looking"
    assert run(api_app) == 1
    assert rows()[0]["state"] == "downloading" and source.requests[0][2] == "reader"


def test_a_declined_book_shows_the_reason(admin_client, reader, source, provider, api_app):
    def mine():
        return [(e["id"], e["state"], e["reason"]) for e in reader.get("/api/v1/upcoming").get_json()["items"]]
    first = add(reader, release_date="2020-01-01")["entry"]["id"]
    assert admin_client.post(f"/api/v1/downloads/{first}/decline", json={"reason": "Not for this library"}).status_code == 200
    assert mine() == [(first, "declined", "Not for this library")]
    assert run(api_app) == 0 and source.requests == []
    assert reader.patch(f"/api/v1/upcoming/{first}", json={"release_date": SOON}).status_code == 409

    second = add(reader)["entry"]["id"]  # asked again: the old answer goes
    assert mine() == [(second, "waiting_approval", None)]
    assert admin_client.post(f"/api/v1/downloads/{second}/decline", json={}).status_code == 200
    assert mine() == [(second, "declined", None)]
    assert reader.delete(f"/api/v1/upcoming/{second}").status_code == 204
    assert mine() == []


def test_the_admin_can_turn_it_off(reader, source, provider, monkeypatch):
    from cps import config
    monkeypatch.setattr(config, "config_upcoming_everyone", False)
    add(reader, status=403)
    assert reader.get("/api/v1/upcoming").status_code == 403


def test_only_your_own(admin_client, reader, source, provider):
    mine = add(admin_client)["entry"]["id"]
    assert reader.delete("/api/v1/upcoming/%d" % mine).status_code == 404
    theirs = add(reader)["entry"]["id"]
    assert rows()[0]["wanted_id"] == rows()[1]["wanted_id"]  # one search for both
    assert reader.patch("/api/v1/upcoming/%d" % theirs, json={"release_date": SOON}).status_code == 409
    for path in ("search", "answer"):
        assert reader.post("/api/v1/admin/upcoming/1/" + path, json={"yes": True}).status_code == 403


# ---- finding it -----------------------------------------------------------------------------

def test_only_the_right_book_downloads(admin_client, source, provider, api_app):
    source.items = [item("sample", TITLE + " (Sample)"), item("prev", "The Unwritten Prequel"),
                    item("german", language="de"), item("other", authors=("Someone Else",)), item("right")]
    add(admin_client, out=True)
    run(api_app)
    assert [r[0] for r in source.requests] == ["right"]
    row = rows()[0]
    assert (row["state"], row["source"], row["source_id"]) == ("downloading", "src1", "right")
    assert source.query == TITLE + " " + AUTHOR
    assert run(api_app) == 0  # nothing else while it downloads


def test_nothing_yet_tries_again_tomorrow(admin_client, source, provider, api_app):
    add(admin_client, out=True)
    run(api_app)
    book = the_book()
    assert book["tries"] == 1 and rows()[0]["state"] == "looking"
    assert book["next_try"] > datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_an_epub_goes_before_a_pdf(admin_client, source, provider, api_app):
    source.items = [item("pdf", formats=("pdf",)), item("comic", formats=("CBZ",)), item("both", formats=("PDF", "EPUB"))]
    add(admin_client, out=True)
    run(api_app)
    assert [r[0] for r in source.requests] == ["both"]


@pytest.mark.parametrize("second, winner", [(("epub",), "second"), (("pdf",), "first"), (None, "first")])
def test_the_best_file_of_all_sources(admin_client, source, provider, api_app, monkeypatch, second, winner):
    """The first source has only a PDF. It is taken when the second has nothing better, or is down."""
    from cps.api import download_sources as api
    from cps.services.download_sources import SourceError
    other = FakeSource()
    if second:
        other.items = [item("second", formats=second)]
    else:
        other.error = SourceError("down", "Not answering", 502)
    source.items = [item("first", formats=("pdf",))]
    both = {"src1": source, "src2": other}
    listed = [{"id": i, "name": i, "kind": "library_api"} for i in both]
    monkeypatch.setattr(api, "_all", lambda: listed)
    monkeypatch.setattr(api, "_usable_sources", lambda: listed)
    monkeypatch.setattr(api, "_adapter", lambda row, *a, **k: both[row["id"]])
    add(admin_client, out=True)
    run(api_app)
    assert [r[0] for r in source.requests + other.requests] == [winner]


def test_a_file_nobody_offers_any_more_is_the_last_choice():
    from cps.api.upcoming import _BEST, _rank
    assert _rank(["epub"], {"seeders": 3}) == _rank(["epub"]) == _BEST
    assert _BEST < _rank(["pdf"], {"seeders": 1}) < _rank([]) < _rank(["epub"], {"seeders": 0})


def test_an_unsure_find_is_the_admins_call(admin_client, source, provider, api_app):
    source.items = [item("maybe", language=None)]
    add(admin_client, out=True, language="de")
    run(api_app)
    assert not source.requests
    assert admin_client.get("/api/v1/admin/review/summary").get_json()["requests"] == 1
    (book,) = admin_client.get("/api/v1/admin/upcoming").get_json()["items"]
    assert book["candidate"]["reason"] == "the language isn't given" and book["people"][0]["user"]["name"] == "admin"

    url = "/api/v1/admin/upcoming/%d/answer" % book["id"]
    assert admin_client.post(url, json={"yes": False}).get_json()["candidate"] is None
    due()
    run(api_app)
    assert the_book()["candidate"] is None  # never offered again

    source.items.append(item("maybe2", language=None))
    due()
    run(api_app)
    assert admin_client.post(url, json={"yes": True}).status_code == 200
    assert [r[0] for r in source.requests] == ["maybe2"]
    assert admin_client.post(url, json={"yes": True}).status_code == 404


def test_shelfmark_style_releases(admin_client, source, provider, api_app):
    """The search lists the book before any file exists; only the release list counts."""
    files = []
    source.has_releases = True
    source.items = [item("hardcover:1", language=None, formats=())]
    source.releases = lambda found, kind: files
    add(admin_client, out=True)
    run(api_app)
    assert not source.requests and the_book()["candidate"] is None
    name = "Ada Quill - The Unwritten Sequel (2027) English epub"
    files += [{"id": "f1", "title": "Ada Quill - Something Else epub", "authors": [], "format": "epub", "language": None, "raw": {"n": 1}},
              {"id": "f2", "title": name, "authors": [], "format": "epub", "language": None, "raw": {"n": 2}}]
    due()
    run(api_app)
    assert [(r[0], r[3]) for r in source.requests] == [("hardcover:1", {"n": 2})]


def test_a_source_that_is_down_is_asked_again_soon(admin_client, source, provider, api_app):
    from cps.services.download_sources import SourceError
    source.error = SourceError("unreachable", "No answer")
    add(admin_client, out=True)
    run(api_app)
    book = the_book()
    assert book["tries"] == 0 and "No answer" in book["last_error"]
    assert book["next_try"] <= (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_stalled_download_is_given_up_after_a_day(admin_client, source, provider, api_app):
    import cwa_external_downloads as d
    source.items = [item("slow")]
    add(admin_client, out=True)
    run(api_app)
    poll(api_app)
    assert rows()[0]["state"] == "downloading"
    d.update(rows()[0]["id"], started_at="2020-01-01T00:00:00Z")
    poll(api_app)
    assert rows()[0]["state"] == "looking" and "within a day" in the_book()["last_error"]
    due()
    run(api_app)
    assert [r[0] for r in source.requests] == ["slow"]  # not that one again


def test_a_failed_download_looks_on_without_that_release(admin_client, source, provider, api_app):
    source.items = [item("bad")]
    add(admin_client, out=True)
    run(api_app)
    source.answer = {"state": "failed", "error": "Broken file"}
    first_ref = rows()[0]["client_ref"]
    poll(api_app)
    row = rows()[0]
    assert row["state"] == "looking" and row["source"] == "" and row["client_ref"] != first_ref
    assert the_book()["last_error"] == "Broken file"
    due()
    run(api_app)
    assert len(source.requests) == 1  # not again


def test_daily_limit(admin_client, source, provider, api_app, monkeypatch):
    from cps.api import upcoming
    monkeypatch.setattr(upcoming, "MAX_GRABS_PER_DAY", 0)
    source.items = [item("1")]
    add(admin_client, out=True)
    run(api_app)
    assert not source.requests and rows()[0]["state"] == "looking"


# ---- arriving -------------------------------------------------------------------------------

def test_an_upload_ends_the_wait_for_everyone(admin_client, reader, source, provider, library, api_app):
    from cps import ub
    add(admin_client, release_date=SOON)
    add(reader, release_date=SOON)
    library("The Unwritten Prequel")
    poll(api_app)
    assert {r["state"] for r in rows()} == {"looking", "waiting_approval"}
    book_id = library()
    poll(api_app)
    assert {(r["state"], r["book_id"], r["delivered"]) for r in rows()} == {("in_library", book_id, 1)}
    assert ub.session.query(ub.BookShelf).filter(ub.BookShelf.book_id == book_id).count() == 2


def test_a_wrong_file_is_hidden_and_the_search_goes_on(admin_client, source, provider, library, api_app, monkeypatch):
    import book_review
    from cps.api import download_sources
    source.items = [item("1")]
    add(admin_client, out=True)
    run(api_app)
    wrong = library("Cooking for Two", "Somebody")
    monkeypatch.setattr(download_sources, "_book_for_files", lambda row: wrong)
    source.answer = {"state": "delivered", "files": ["x.epub"]}
    poll(api_app)
    assert book_review.is_held(wrong)
    assert rows()[0]["state"] == "looking" and "Cooking for Two" in the_book()["last_error"]
    assert the_book()["rejected"] == ["src1:1"]


def test_the_right_file_is_delivered(admin_client, source, provider, library, api_app):
    source.items = [item("1")]
    add(admin_client, out=True)
    run(api_app)
    book_id = library()
    source.answer = {"state": "delivered"}
    poll(api_app)
    assert (rows()[0]["state"], rows()[0]["book_id"], rows()[0]["delivered"]) == ("in_library", book_id, 1)


def test_no_files_stay_open(source, provider, api_app, admin_client):
    """The worker looks every 30 seconds for as long as CWA runs."""
    import gc
    import os
    add(admin_client, out=True)

    def open_files():
        links = []
        for fd in os.listdir("/proc/self/fd"):
            try:
                links.append(os.readlink("/proc/self/fd/" + fd))
            except OSError:
                pass
        return sum("cwa.db" in link for link in links)
    if not os.path.isdir("/proc/self/fd"):
        pytest.skip("needs /proc")
    run(api_app)
    gc.disable()  # closing them must not depend on it
    try:
        before = open_files()
        for __ in range(20):
            due()
            run(api_app)
        assert open_files() - before < 5
    finally:
        gc.enable()


def test_a_book_hidden_from_the_requester(source, provider, api_app, reader, library, monkeypatch):
    """A copy they may not see doesn't end the wait, and their restrictions don't hide its end either."""
    from cps import ub
    from cps.api import download_sources as api

    def only(language):
        ub.session.query(ub.User).filter(ub.User.name == "reader").one().default_language = language
        ub.session.commit()
    before = ub.session.query(ub.User).filter(ub.User.name == "reader").one().default_language
    only("fra")
    try:
        old = library(language="eng")
        add(reader, out=True)
        assert rows()[0]["after_book_id"] >= old
        with api_app.app_context():
            api.match_asked()
        assert rows()[0]["state"] != "in_library"
        new = library(language="eng")
        with api_app.app_context():
            api.match_asked()
        import cwa_external_downloads as d
        assert (d.get(rows()[0]["id"])["state"], d.get(rows()[0]["id"])["book_id"]) == ("in_library", new)
    finally:
        only(before)


def test_one_broken_source_does_not_stop_the_others(admin_client, source, monkeypatch):
    import cwa_wanted_books as books
    from cps.api import download_sources as api
    from cps.api import upcoming
    source.items = [item("9")]

    class Broken:
        has_releases = False

        def search(self, *a, **k):
            raise KeyError("items")
    rows = [{"id": "bad", "name": "Bad", "kind": "library_api"}, {"id": "src1", "name": "Fake", "kind": "library_api"}]
    monkeypatch.setattr(api, "_all", lambda: rows)
    monkeypatch.setattr(api, "_usable_sources", lambda: rows)
    monkeypatch.setattr(api, "_adapter", lambda row, *a, **k: Broken() if row["id"] == "bad" else source)
    made = admin_client.post("/api/v1/upcoming", json={"title": TITLE, "authors": [AUTHOR], "out": True})
    assert upcoming.try_book(books.get(made.get_json()["entry"]["book"]["id"])) == "downloading"
