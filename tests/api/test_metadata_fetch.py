# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Automatic fetching against a real library: what it writes, what the book page shows,
undo, and the run over books with gaps."""

import io
import os
from datetime import datetime, timezone

import pytest

from conftest import login

TITLE, AUTHOR = "The Fetched Book", "Fetch Author"


def _record(**fields):
    from cps.services.Metadata import MetaRecord, MetaSourceInfo
    base = dict(id="1", title=TITLE, authors=[AUTHOR], url="", source=MetaSourceInfo("x", "X", ""), cover="")
    return MetaRecord(**{**base, **fields})


class FakeProvider:
    active = True

    def __init__(self, name, *results):
        self.__name__, self.__id__, self.results = name, name.lower(), list(results)

    def search(self, query, generic_cover="", locale="en"):
        return self.results


@pytest.fixture
def settings(api_app):
    """Changes CWA settings for one test."""
    from cwa_db import CWA_DB
    before = {}

    def change(**values):
        db = CWA_DB()
        for name, value in values.items():
            before.setdefault(name, db.cwa_settings[name])
            db.cur.execute(f"UPDATE cwa_settings SET {name} = ?", (value,))
        db.con.commit()
    change(auto_metadata_fetch_enabled=1, auto_metadata_smart_application=1,
           metadata_provider_hierarchy='["one", "two"]')
    yield change
    change(**before)


@pytest.fixture
def providers(monkeypatch):
    from cps import metadata_helper

    def use(*found):
        monkeypatch.setattr(metadata_helper, "metadata_providers", list(found))
        monkeypatch.setattr("cps.search_metadata.refresh_if_changed", lambda *a, **k: None)
        monkeypatch.setattr(metadata_helper, "_CALL_GAP_SECONDS", 0)
        metadata_helper._refusals.clear()
    return use


@pytest.fixture
def book(api_app):
    """A book with a title and an author and nothing else."""
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    session, now = calibre_db.session, datetime.now(timezone.utc)
    new = db.Books(TITLE, TITLE, "Author, Fetch", now, db.Books.DEFAULT_PUBDATE, 1.0, now, "x/y", None, [], [])
    session.add(new)
    session.flush()
    new.path = f"{AUTHOR}/{TITLE} ({new.id})"
    new.authors.append(session.query(db.Authors).filter(db.Authors.name == AUTHOR).first()
                       or db.Authors(AUTHOR, "Author, Fetch"))
    session.commit()
    book_id = new.id
    os.makedirs(os.path.join(config.get_book_path(), new.path), exist_ok=True)
    yield book_id
    cleanup = api_app.test_client()
    login(cleanup, "admin")
    cleanup.delete(f"/api/v1/books/{book_id}")


def _fetch(book_id, **kw):
    from cps import calibre_db, metadata_helper
    result = metadata_helper.fetch_for_book(book_id, **kw)
    calibre_db.session.expire_all()
    return result


def _age_fetches(book_id):
    """As if the book had last been looked up a year ago."""
    from cwa_db import CWA_DB
    db = CWA_DB()
    db.cur.execute("UPDATE cwa_metadata_fetches SET fetched_at = fetched_at - 31536000 WHERE book_id = ?", (book_id,))
    db.con.commit()


def _book(client, book_id):
    return client.get(f"/api/v1/books/{book_id}").get_json()


ONE = dict(description="<p>From one, with enough text to be a description.</p>", publisher="First House", identifiers={"isbn": "9780306406157"})
TWO = dict(description="<p>From two, with enough text to be a description.</p>", tags=["Fiction", "Tales, Long"], rating=4, series="Fetchings",
           series_index=3, publishedDate="2011-04-05")


@pytest.mark.parametrize("kind, smart", [("isbn", True), ("ISBN", False)])
def test_identifier_added_while_fetching(book, kind, smart):
    from cps import calibre_db, db, metadata_helper

    record = calibre_db.get_book(book)
    assert not record.identifiers
    # Another writer supplies an ISBN after the book's identifiers were loaded.
    with calibre_db.session.get_bind().begin() as writer:
        writer.execute(db.Identifiers.__table__.insert().values(book=book, type=kind, val="old"))

    metadata = _record(identifiers={"isbn": "new", "goodreads": "123"})
    assert metadata_helper._apply_metadata_to_book(record, metadata, calibre_db, smart=smart, settings={})
    calibre_db.session.expire_all()
    assert {i.type: i.val for i in record.identifiers} == {
        kind: "old" if smart else "new", "goodreads": "123"}


def test_pending_identifier_is_preserved(book):
    from cps import calibre_db, db, metadata_helper

    record = calibre_db.get_book(book)
    record.identifiers.append(db.Identifiers("local", "isbn", book))
    metadata = _record(identifiers={"isbn": "new", "goodreads": "123"})
    assert metadata_helper._apply_metadata_to_book(record, metadata, calibre_db, smart=True, settings={})
    calibre_db.session.expire_all()
    assert {i.type: i.val for i in record.identifiers} == {"isbn": "local", "goodreads": "123"}


def test_failed_identifier_flush_rolls_back(book, monkeypatch):
    from cps import calibre_db, db, metadata_helper

    def duplicate(book_id):
        calibre_db.session.add(db.Identifiers("other", "isbn", book_id))
        calibre_db.session.flush()

    monkeypatch.setattr(calibre_db, "set_metadata_dirty", duplicate)
    record = calibre_db.get_book(book)
    metadata = _record(identifiers={"isbn": "new"})
    assert not metadata_helper._apply_metadata_to_book(record, metadata, calibre_db, settings={})
    assert metadata.failed
    assert not calibre_db.get_book(book).identifiers


def test_gaps_are_filled_from_both_providers_and_undone(admin_client, settings, providers, book):
    providers(FakeProvider("One", _record(**ONE)), FakeProvider("Two", _record(**TWO)))
    result = _fetch(book)
    assert result.outcome == "applied" and result.providers == ["One", "Two"]
    after = _book(admin_client, book)
    assert "From one" in after["description_html"]
    assert after["rating"] == 8 and after["series"]["name"] == "Fetchings"
    assert {t["name"] for t in after["tags"]} == {"Fiction", "Tales, Long"}

    shown = admin_client.get(f"/api/v1/books/{book}/metadata-fetch").get_json()["fetch"]
    assert shown["providers"] == ["One", "Two"]
    by_field = {c["field"]: c for c in shown["changes"]}
    assert by_field["publisher"]["provider"] == "One" and by_field["tags"]["provider"] == "Two"
    assert by_field["published_date"]["new"] == "2011-04-05"

    undone = admin_client.post(f"/api/v1/books/{book}/metadata-fetch/undo", json={"id": shown["id"]})
    assert undone.status_code == 200 and undone.get_json() == {"kept": []}
    before = _book(admin_client, book)
    assert not before["description_html"] and not before["tags"] and not before["series"]
    assert not before["publishers"] and not before["identifiers"] and not before["rating"] and not before["pubdate"]
    assert admin_client.get(f"/api/v1/books/{book}/metadata-fetch").get_json() == {"fetch": None}
    assert admin_client.post(f"/api/v1/books/{book}/metadata-fetch/undo", json={"id": shown["id"]}).status_code == 404

    # The run over books with gaps leaves it alone from now on.
    _age_fetches(book)
    from cps.services import metadata_history as history
    assert book not in history.books_with_gaps({"description"}) + history.books_with_gaps({"description"}, since=9e12)


def test_one_field_can_be_undone(admin_client, settings, providers, book):
    providers(FakeProvider("One", _record(**ONE)), FakeProvider("Two", _record(**TWO)))
    _fetch(book)
    url = f"/api/v1/books/{book}/metadata-fetch"
    shown = admin_client.get(url).get_json()["fetch"]
    for bad in ([], "publisher", [1]):
        assert admin_client.post(url + "/undo", json={"id": shown["id"], "fields": bad}).status_code == 400
    undone = admin_client.post(url + "/undo", json={"id": shown["id"], "fields": ["publisher"]})
    assert undone.get_json() == {"kept": []}
    after = _book(admin_client, book)
    assert not after["publishers"] and "From one" in after["description_html"] and after["tags"]
    _age_fetches(book)
    from cps.services import metadata_history as history
    assert book not in history.books_with_gaps({"publisher"}, since=9e12)
    left = admin_client.get(url).get_json()["fetch"]
    assert left["id"] == shown["id"] and "publisher" not in {c["field"] for c in left["changes"]}
    rest = [c["field"] for c in left["changes"]]
    assert admin_client.post(url + "/undo", json={"id": shown["id"], "fields": rest}).status_code == 200
    assert admin_client.get(url).get_json() == {"fetch": None}


def _last_row(book_id):
    import json
    from cps.services import metadata_history
    con = metadata_history._connect()
    try:
        row = con.execute("SELECT * FROM cwa_metadata_fetches WHERE book_id = ? ORDER BY id DESC", (book_id,)).fetchone()
        return dict(row, matches=json.loads(row["matches"]), closest=json.loads(row["closest"] or "null"))
    finally:
        con.close()


def test_the_log_says_how_sure_a_match_was(admin_client, settings, providers, book):
    providers(FakeProvider("One", _record(title=TITLE + ": A Long Tale", **ONE)))
    assert _fetch(book).outcome == "unsure"
    closest = _last_row(book)["closest"]
    assert (closest["provider"], closest["grade"], closest["reason"]) == ("One", "possible", "subtitle")
    assert closest["result"]["publisher"] == "First House"

    providers(FakeProvider("One", _record(authors=["Someone Else"], **ONE)))
    assert _fetch(book).outcome == "no_match"
    assert _last_row(book)["closest"]["reason"] == "author"

    providers(FakeProvider("One", _record(**ONE)))
    assert _fetch(book).outcome == "applied"
    row = _last_row(book)
    assert row["matches"] == [{"provider": "One", "grade": "sure", "reason": "title_author", "title": TITLE}]
    assert row["closest"] is None


def test_no_provider_is_worth_asking(admin_client, settings, providers, book):
    only_covers = FakeProvider("One", _record(**ONE))
    only_covers.provides = frozenset({"cover"})
    providers(only_covers)
    settings(auto_metadata_update_cover=0)
    assert _fetch(book).outcome == "nothing_new"
    providers()
    assert _fetch(book).outcome == "no_answer"


def test_pending_books(api_app):
    from cps.services import metadata_history, task_jobs
    jobs = task_jobs._jobs_module()
    store = task_jobs.store()
    now = store.enqueue(jobs.METADATA_FETCH_KIND, {"book_ids": [901, 902]}, lane=jobs.LANE_FETCH)
    later = store.enqueue(jobs.METADATA_FETCH_KIND, {"book_ids": [903], "attempt": 1}, lane=jobs.LANE_FETCH, delay=900)
    try:
        assert metadata_history.pending([901, 903, 904]) == {901}
    finally:
        for job in (now, later):
            store.request_cancel(getattr(job, "id", job))


def test_undo_leaves_later_edits_alone(admin_client, settings, providers, book):
    providers(FakeProvider("One", _record(**ONE)))
    _fetch(book)
    assert admin_client.patch(f"/api/v1/books/{book}", json={"publisher": "My House"}).status_code == 200
    shown = admin_client.get(f"/api/v1/books/{book}/metadata-fetch").get_json()["fetch"]
    assert {c["field"]: c["edited_since"] for c in shown["changes"]}["publisher"] is True
    resp = admin_client.post(f"/api/v1/books/{book}/metadata-fetch/undo", json={"id": shown["id"]})
    assert resp.get_json() == {"kept": ["publisher"]}
    after = _book(admin_client, book)
    assert after["publishers"][0]["name"] == "My House" and not after["description_html"]


def test_replace_mode_overwrites_and_undo_restores(admin_client, settings, providers, book, monkeypatch):
    from cps import config, helper
    settings(auto_metadata_smart_application=0)
    admin_client.patch(f"/api/v1/books/{book}", json={"publisher": "Old House", "tags": ["Mine"], "rating": 4})
    from PIL import Image
    picture = io.BytesIO()
    Image.new("RGB", (60, 90), "red").save(picture, "JPEG")
    old_cover = picture.getvalue()
    admin_client.post(f"/api/v1/books/{book}/cover", data={"cover": (io.BytesIO(old_cover), "c.jpg")})

    def cover_path():
        from cps import calibre_db
        return os.path.join(config.get_book_path(), calibre_db.get_book(book).path, "cover.jpg")
    old_cover = open(cover_path(), "rb").read()

    def save(url, path):
        with open(os.path.join(path, "cover.jpg"), "wb") as f:
            f.write(b"new cover")
        return True, None
    monkeypatch.setattr(helper, "save_cover_from_url", save)
    providers(FakeProvider("One", _record(title=TITLE + ": A Novel", cover="https://x/c.jpg", tags=["Theirs"],
                                          publisher="New House", rating=5)))
    assert _fetch(book).applied
    after = _book(admin_client, book)
    assert after["title"] == TITLE + ": A Novel" and after["publishers"][0]["name"] == "New House"
    assert {t["name"] for t in after["tags"]} == {"Mine", "Theirs"}
    assert open(cover_path(), "rb").read() == b"new cover"

    shown = admin_client.get(f"/api/v1/books/{book}/metadata-fetch").get_json()["fetch"]
    resp = admin_client.post(f"/api/v1/books/{book}/metadata-fetch/undo", json={"id": shown["id"]})
    assert resp.get_json() == {"kept": []}
    after = _book(admin_client, book)
    assert after["title"] == TITLE and after["publishers"][0]["name"] == "Old House" and after["rating"] == 4
    assert [t["name"] for t in after["tags"]] == ["Mine"]
    assert open(cover_path(), "rb").read() == old_cover


def test_replace_mode_deletes_the_names_no_book_uses_any_more(admin_client, settings, providers, book):
    from cps import calibre_db, db
    settings(auto_metadata_smart_application=0)
    admin_client.patch(f"/api/v1/books/{book}", json={"publisher": "Unused House", "series": "Unused Saga"})
    providers(FakeProvider("One", _record(authors=[AUTHOR, "Second Writer"], publisher="New House",
                                          series="New Saga", series_index=2)))
    assert _fetch(book).applied

    def names(table, *wanted):
        calibre_db.session.expire_all()
        return sorted(row.name for row in calibre_db.session.query(table).filter(table.name.in_(wanted)))
    assert names(db.Publishers, "Unused House", "New House") == ["New House"]
    assert names(db.Series, "Unused Saga", "New Saga") == ["New Saga"]
    assert names(db.Authors, AUTHOR, "Second Writer") == [AUTHOR, "Second Writer"]

    # One that another book has stays.
    other = calibre_db.session.query(db.Books).filter(db.Books.id != book).first()
    other_id, had = other.id, [p.name for p in other.publishers]
    admin_client.patch(f"/api/v1/books/{other_id}", json={"publisher": "New House"})
    providers(FakeProvider("One", _record(publisher="Third House")))
    try:
        assert _fetch(book).applied
        assert names(db.Publishers, "New House", "Third House") == ["New House", "Third House"]
        assert names(db.Authors, "Second Writer") == []
    finally:
        admin_client.patch(f"/api/v1/books/{other_id}", json={"publisher": had[0] if had else None})


def test_a_repair_replaces_the_cover_only_when_asked(admin_client, settings, providers, book, monkeypatch):
    from cps import calibre_db, config, helper, metadata_helper
    from PIL import Image
    picture = io.BytesIO()
    Image.new("RGB", (60, 90), "red").save(picture, "JPEG")
    admin_client.post(f"/api/v1/books/{book}/cover", data={"cover": (io.BytesIO(picture.getvalue()), "c.jpg")})
    admin_client.patch(f"/api/v1/books/{book}", json={"publisher": "Old House"})
    path = os.path.join(config.get_book_path(), calibre_db.get_book(book).path, "cover.jpg")

    def cover():
        with open(path, "rb") as f:
            return f.read()
    old_cover = cover()

    def save(url, folder):
        with open(os.path.join(folder, "cover.jpg"), "wb") as f:
            f.write(b"new cover")
        return True, None
    monkeypatch.setattr(helper, "save_cover_from_url", save)
    settings(auto_metadata_update_cover=0)
    providers(FakeProvider("One", _record(cover="https://x/c.jpg", publisher="New House")))
    _fetch(book, source="repair")
    assert cover() == old_cover
    with monkeypatch.context() as m:
        m.setattr(metadata_helper, "_keep_old_cover", lambda b: False)
        _fetch(book, source="repair", new_cover=True)
        assert cover() == old_cover              # nothing to undo with
    result = _fetch(book, source="repair", new_cover=True)
    assert cover() == b"new cover" and [c["field"] for c in result.changes] == ["cover"]
    assert _book(admin_client, book)["publishers"][0]["name"] == "Old House"
    shown = admin_client.get(f"/api/v1/books/{book}/metadata-fetch").get_json()["fetch"]
    assert admin_client.post(f"/api/v1/books/{book}/metadata-fetch/undo", json={"id": shown["id"]}).get_json() == {"kept": []}
    assert cover() == old_cover
    providers(FakeProvider("One", _record(title="Quite Another Book", authors=["Nobody"], cover="https://x/c.jpg")))
    _fetch(book, source="repair", new_cover=True)
    assert cover() == old_cover


def test_another_book_is_left_out_and_not_asked_about_again(admin_client, settings, providers, book):
    from cps.services import metadata_history as history
    fields = {"description", "cover"}
    assert book in history.books_with_gaps(fields)
    providers(FakeProvider("One", _record(title="Something Else", **ONE)))
    assert _fetch(book, source="gaps").outcome == "no_match"
    assert not _book(admin_client, book)["description_html"]
    assert book not in history.books_with_gaps(fields)
    # A run doesn't come back to it either, whenever it began.
    assert book not in history.books_with_gaps(fields, since=9e12)


def test_a_provider_that_fails_is_worth_another_try(settings, providers, book):
    class Broken(FakeProvider):
        def search(self, *a, **k):
            raise RuntimeError("down")
    providers(Broken("One"))
    result = _fetch(book)
    assert result.outcome == "no_answer" and result.retry


def test_the_search_uses_the_store_of_the_books_language(admin_client, settings, providers, book):
    asked = []

    class Stores(FakeProvider):
        def search(self, query, generic_cover="", locale="en", book_language=None):
            asked.append(book_language)
            return self.results
    providers(Stores("One", _record(**ONE)))
    assert admin_client.patch(f"/api/v1/books/{book}", json={"languages": ["fra"]}).status_code == 200
    assert _fetch(book).applied
    assert asked and set(asked) == {"fra"}


def test_nothing_happens_while_fetching_is_off_except_in_the_gap_run(settings, providers, book):
    settings(auto_metadata_fetch_enabled=0, auto_metadata_smart_application=0)
    providers(FakeProvider("One", _record(**ONE)))
    assert _fetch(book) is None
    assert _fetch(book, source="gaps").applied


def test_the_change_log_needs_edit_rights(reader_client):
    assert reader_client.get("/api/v1/books/1/metadata-fetch").status_code == 403
    assert reader_client.post("/api/v1/books/1/metadata-fetch/undo", json={"id": 1}).status_code == 403
    assert reader_client.get("/api/v1/admin/metadata/gaps").status_code == 403
    assert reader_client.post("/api/v1/admin/metadata/gaps").status_code == 403


def test_the_gap_run_is_queued_shown_and_stopped(admin_client, settings, book, monkeypatch):
    from cps.services import task_jobs
    status = admin_client.get("/api/v1/admin/metadata/gaps").get_json()
    assert status["waiting"] >= 1 and status["run"] is None
    assert admin_client.post("/api/v1/admin/metadata/gaps").status_code == 503       # no worker
    monkeypatch.setattr(task_jobs, "worker_alive", lambda: True)
    started = admin_client.post("/api/v1/admin/metadata/gaps").get_json()
    assert started["run"]["running"] and started["run"]["total"] == status["waiting"]
    admin_client.post("/api/v1/admin/metadata/gaps")
    assert len(task_jobs.store().list(kind="metadata_gaps")) == 1
    assert admin_client.delete("/api/v1/admin/metadata/gaps").get_json()["run"]["running"] is False


def test_a_repair_corrects_number_one_in_the_same_series(admin_client, settings, providers, book):
    def put(name, number):
        assert admin_client.patch(f"/api/v1/books/{book}", json={"series": name, "series_index": number}).status_code == 200

    def number():
        return float(_book(admin_client, book)["series_index"])
    providers(FakeProvider("One", _record(**{**ONE, **TWO})))      # Fetchings, 3
    put("Fetchings", 1)
    _fetch(book, source="gaps")
    assert number() == 1
    result = _fetch(book, source="repair")
    assert number() == 3 and [c["field"] for c in result.changes] == ["series"]
    put("Fetchings", 2)
    _fetch(book, source="repair")
    assert number() == 2
    put("Other Series", 1)
    _fetch(book, source="repair")
    assert number() == 1 and _book(admin_client, book)["series"]["name"] == "Other Series"
