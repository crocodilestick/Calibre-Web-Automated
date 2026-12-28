# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin/review: the list, its flags, and going back to the file's values.

The fetch tests run the real metadata helper with a stand-in provider against books they
add themselves, so the values restored are the ones a real import would have kept."""

import contextlib
import io
import os
import pathlib
import sqlite3
import uuid

import pytest

pytestmark = pytest.mark.unit

URL = "/api/v1/admin/review"


def _jpeg(color):
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (20, 30), color).save(out, "JPEG")
    return out.getvalue()


@pytest.fixture
def review(api_app, monkeypatch, tmp_path):
    """add(title, author, ...) puts a book in the library and on the Review list."""
    import book_review
    from cps import calibre_db, config, editbooks, helper, metadata_helper, ub
    monkeypatch.setenv("CWA_APP_DB_PATH", ub.app_DB_path)
    monkeypatch.setattr(editbooks, "_queue_duplicate_scan_after_change", lambda ids=None: None)
    monkeypatch.setattr(helper, "replace_cover_thumbnail_cache", lambda *a, **k: None)
    from cps.services import metadata_history
    metadata_db = os.path.join(config.config_calibre_dir, "metadata.db")
    added = []

    def add(title="Quiet Book", author="Ann Author", cover=None, listed=True, **origin):
        con = sqlite3.connect(metadata_db)
        con.create_function("title_sort", 1, lambda t: t)
        con.create_function("uuid4", 0, lambda: str(uuid.uuid4()))
        book_id = con.execute(
            "INSERT INTO books (title, author_sort, timestamp, pubdate, series_index, path, has_cover, last_modified) "
            "VALUES (?, ?, '2026-12-22 10:00:00+00:00', '0101-01-01 00:00:00+00:00', 1.0, '', ?, "
            "'2026-12-22 10:00:00+00:00')", (title, author, int(bool(cover)))).lastrowid
        path = f"{author}/{title} ({book_id})"
        con.execute("UPDATE books SET path = ? WHERE id = ?", (path, book_id))
        row = con.execute("SELECT id FROM authors WHERE name = ?", (author,)).fetchone()
        author_id = row[0] if row else con.execute("INSERT INTO authors (name, sort) VALUES (?, ?)",
                                                   (author, author)).lastrowid
        con.execute("INSERT INTO books_authors_link (book, author) VALUES (?, ?)", (book_id, author_id))
        con.execute("INSERT INTO data (book, format, uncompressed_size, name) VALUES (?, 'EPUB', 10, ?)",
                    (book_id, title))
        con.commit()
        con.close()
        folder = os.path.join(config.config_calibre_dir, path)
        os.makedirs(folder)
        with open(os.path.join(folder, title + ".epub"), "wb") as f:
            f.write(b"epub")
        if cover:
            with open(os.path.join(folder, "cover.jpg"), "wb") as f:
                f.write(cover)
        added.append(book_id)
        if listed:
            entry = {**book_review.origin(origin.pop("path", "/in/a.epub"), "/in", **origin),
                     "book_id": book_id, "merged": False}
            assert book_review.record_imports([entry], metadata_db) == 1
        calibre_db.session.rollback()
        return book_id

    def fetch(book_id, *results, second=None, **settings):
        """Run the automatic metadata fetch with one provider that finds ``results``, and
        another that finds ``second``."""
        class Provider:
            active = True

            def __init__(self, name, found):
                self.__name__, self.__id__, self.found = name, name.lower(), found

            def search(self, *_args):
                return self.found

        class Settings(dict):
            def get(self, key, default=None):
                return super().get(key, True if key.startswith("auto_metadata_update") else default)

        values = Settings({"auto_metadata_fetch_enabled": 1, "metadata_provider_hierarchy": '["stand-in", "other"]', **settings})

        class FakeDB:
            def get_cwa_settings(self):
                return values
        monkeypatch.setattr(metadata_helper, "CWA_DB", FakeDB)
        monkeypatch.setattr(metadata_helper, "metadata_providers",
                            [Provider("Stand-in", list(results))] + ([Provider("Other", [second])] if second else []))
        monkeypatch.setattr(metadata_helper, "_CALL_GAP_SECONDS", 0.0)

        def save(url, book_path):
            with open(os.path.join(book_path, "cover.jpg"), "wb") as f:
                f.write(_jpeg("blue"))
            return True, None
        monkeypatch.setattr(helper, "save_cover_from_url", save)
        applied = metadata_helper.fetch_and_apply_metadata(book_id)
        calibre_db.session.rollback()
        calibre_db.session.expire_all()
        return applied

    add.fetch = fetch
    yield add
    ub.session.rollback()
    ub.session.query(ub.BookReview).delete()
    ub.session.commit()
    calibre_db.session.rollback()
    with sqlite3.connect(metadata_db) as con:   # calibre's own triggers clear the linked rows
        con.executemany("DELETE FROM books WHERE id = ?", [(b,) for b in added])
    con.close()
    with contextlib.closing(metadata_history._connect()) as log, log:
        log.executemany("DELETE FROM cwa_metadata_fetches WHERE book_id = ?", [(b,) for b in added])
    for b in added:
        for name in (f"{b}.jpg", f"{b}-fetched.jpg"):
            pathlib.Path(metadata_history._covers_dir(), name).unlink(missing_ok=True)


def _record(**kwargs):
    from types import SimpleNamespace
    return SimpleNamespace(**{"title": "Quiet Book", "authors": ["Ann Author"], "cover": None, "description": None,
                              "series": None, "series_index": None, "publisher": None, "publishedDate": None,
                              "rating": None, "identifiers": {}, "tags": [], "url": "https://x.example/1", **kwargs})


def _list(client, **query):
    resp = client.get(URL, query_string=query)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _item(client, book_id):
    return next(i for i in _list(client, per_page=200)["items"] if i["book_id"] == book_id)


def test_admins_only(client, reader_client):
    for method, url in (("get", URL), ("get", URL + "/1"), ("post", URL + "/1"), ("get", URL + "/1/cover/file")):
        assert getattr(reader_client, method)(url, json={} if method == "post" else None).status_code == 403


def test_flagged_books_come_first_and_filters_count(admin_client, review):
    fine = review(title="Fine Book", cover=_jpeg("red"))
    bare = review(title="Unknown", author="Unknown")
    newest = review(title="Newest Fine Book", cover=_jpeg("red"))
    body = _list(admin_client)
    assert [i["book_id"] for i in body["items"]] == [bare, newest, fine]
    assert body["items"][0]["flags"] == ["missing_basics", "no_cover"]
    assert body["counts"]["all"] == 3 and body["counts"]["flagged"] == 1 and body["counts"]["no_cover"] == 1
    assert [i["book_id"] for i in _list(admin_client, show="flagged")["items"]] == [bare]
    assert _list(admin_client, show="weak_match")["items"] == []
    assert admin_client.get(URL, query_string={"show": "nope"}).status_code == 400
    page = _list(admin_client, per_page=2, page=2)
    assert [i["book_id"] for i in page["items"]] == [fine] and page["total"] == 3


def test_books_ingest_did_not_add_are_not_listed(admin_client, review):
    other = review(listed=False)
    assert _list(admin_client)["total"] == 0
    assert admin_client.get(f"{URL}/{other}").status_code == 404


def test_who_sent_it(admin_client, review):
    from cps import ub
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one().id
    upload = review(path=f"/in/new_{reader}_20261222_211500_123456_Dune.epub")
    dropped = review(title="Dropped", path="/in/anna/Dropped.epub")
    assert (_item(admin_client, upload)["source"], _item(admin_client, upload)["sent_by"],
            _item(admin_client, upload)["filename"]) == ("upload", "reader", "Dune.epub")
    assert (_item(admin_client, dropped)["source"], _item(admin_client, dropped)["sent_by"]) == ("folder", "anna")


def test_a_request_that_came_through_the_folder(admin_client, review):
    """Shelfmark and the like only drop the file; the request says whose book it is."""
    import cwa_external_downloads as downloads
    from cps import ub
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one().id
    asked = review(title="Asked For", path="/in/Asked For.epub")
    dropped = review(title="Dropped", path="/in/Dropped.epub")
    row = downloads.add(user_id=reader, user_name="reader", source="s", source_id="1", title="Asked For")
    downloads.update(row["id"], state=downloads.IN_LIBRARY, book_id=asked)
    try:
        assert (_item(admin_client, asked)["source"], _item(admin_client, asked)["sent_by"]) == ("request", "reader")
        assert admin_client.get(f"{URL}/{asked}").get_json()["source"] == "request"
        assert (_item(admin_client, dropped)["source"], _item(admin_client, dropped)["sent_by"]) == ("folder", None)
    finally:
        downloads.update(row["id"], book_id=None, state=downloads.FAILED)


def test_possible_duplicate_flag(admin_client, review):
    from cps import duplicate_index, ub
    from cwa_db import CWA_DB
    first = review(title="Twin", cover=_jpeg("red"), listed=False)
    second = review(title="Twin", cover=_jpeg("red"))
    duplicate_index.upsert_book_keys([first, second], CWA_DB().get_cwa_settings())
    try:
        assert _item(admin_client, second)["flags"] == ["possible_duplicate"]
        admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one().id
        row = ub.DismissedDuplicateGroup(user_id=admin, group_hash=duplicate_index.generate_group_hash(
            "Twin", "Ann Author"))
        ub.session.add(row)
        ub.session.commit()
        assert _item(admin_client, second)["flags"] == []   # the admin already said they are not
        ub.session.delete(row)
        ub.session.commit()
    finally:
        duplicate_index.delete_book_keys([first, second])


@pytest.mark.parametrize("result, state, flags", [
    ({"tags": ["New"]}, "applied", []),
    ({"tags": ["New"], "authors": []}, "unsure", ["no_match"]),            # nobody to confirm it
    ({"title": "Another Thing Entirely"}, "no_match", ["no_match"]),
    ({"authors": ["Someone Else"]}, "no_match", ["no_match"]),
])
def test_match_flags(admin_client, review, result, state, flags):
    book_id = review(cover=_jpeg("red"))
    review.fetch(book_id, _record(**result))
    item = _item(admin_client, book_id)
    assert (item["match"]["state"], item["flags"]) == (state, flags)
    if state == "applied":
        assert (item["match"]["providers"], item["match"]["reason"]) == (["Stand-in"], "title_author")
    else:
        closest = item["match"]["closest"]
        assert (closest["title"], closest["provider"]) == (result.get("title", "Quiet Book"), "Stand-in")


def test_two_unsure_results_that_agree_are_a_weak_match(admin_client, review):
    isbn = {"isbn": "9780306406157"}
    book_id = review(cover=_jpeg("red"))
    review.fetch(book_id, _record(authors=[], publisher="Web Press", identifiers=isbn),
                 second=_record(authors=[], tags=["New"], identifiers=isbn))
    item = _item(admin_client, book_id)
    assert item["flags"] == ["weak_match"]
    assert item["match"]["providers"] == ["Stand-in", "Other"] and item["match"]["reason"] == "title"
    fields = admin_client.get(f"{URL}/{book_id}").get_json()["fields"]
    assert {f["name"]: f["provider"] for f in fields} == {
        "publisher": "Stand-in", "tags": "Other", "identifiers": "Stand-in"}


def test_a_book_still_being_fetched_is_not_approved_with_the_rest(admin_client, review, monkeypatch):
    from cps.services import metadata_history
    waiting, done = review(cover=_jpeg("red")), review(title="Done Book", cover=_jpeg("red"))
    monkeypatch.setattr(metadata_history, "pending", lambda ids: {waiting} & set(ids))
    assert _item(admin_client, waiting)["fetching"] and not _item(admin_client, done)["fetching"]
    assert _list(admin_client)["counts"]["ready"] == 1
    assert admin_client.post(BULK, json={"action": "approve", "unflagged": True}).get_json()["count"] == 1
    assert [i["book_id"] for i in _list(admin_client)["items"]] == [waiting]


def test_a_long_description_goes_back_and_forth(admin_client, review):
    """The change log keeps only the start of a long fetched text."""
    book_id = review(cover=_jpeg("red"))
    long = "<p>" + "A long story about a quiet book. " * 40 + "</p>"
    review.fetch(book_id, _record(description=long))
    text = " ".join(long[3:-4].split())
    for side, shown in (("file", ""), ("fetched", text), ("file", ""), ("fetched", text)):
        body = admin_client.post(f"{URL}/{book_id}", json={"action": "restore", "use": {"description": side}}).get_json()
        field = body["fields"][0]
        assert (field["current"], field["now"], field["gone"]) == (side, shown, [])


def test_what_the_log_did_not_keep_cannot_be_picked(admin_client, review):
    book_id = review(cover=_jpeg("red"))
    review.fetch(book_id, _record(description="<p>" + "Words. " * 100 + "</p>",
                                  cover="https://covers.example/1.jpg"))
    from cps.services import metadata_history
    os.remove(metadata_history.kept_cover(book_id))        # swept after 30 days
    assert admin_client.patch(f"/api/v1/books/{book_id}", json={"description": "Mine"}).status_code == 200
    fields = {f["name"]: f for f in admin_client.get(f"{URL}/{book_id}").get_json()["fields"]}
    assert (fields["cover"]["gone"], fields["cover"]["current"]) == (["file"], "fetched")
    assert (fields["description"]["gone"], fields["description"]["current"]) == (["fetched"], "other")
    for name, side in (("cover", "file"), ("description", "fetched")):
        resp = admin_client.post(f"{URL}/{book_id}", json={"action": "restore", "use": {name: side}})
        assert resp.status_code == 400
    # Putting everything back in bulk does what it can.
    assert admin_client.post(BULK, json={"action": "restore", "ids": [book_id]}).get_json()["count"] == 1
    assert _snapshot(book_id)["description"] == ""


def test_the_book_page_and_the_review_page_agree(admin_client, review):
    """Both read one change log: what one puts back, the other shows as put back."""
    book_id = review(cover=_jpeg("red"))
    review.fetch(book_id, _record(publisher="Web Press", tags=["New"]))
    page = f"/api/v1/books/{book_id}/metadata-fetch"

    def on_book_page():
        fetched = admin_client.get(page).get_json()["fetch"]
        return {c["field"] for c in fetched["changes"]} if fetched else set()

    def sides():
        return {f["name"]: f["current"] for f in admin_client.get(f"{URL}/{book_id}").get_json()["fields"]}

    def pick(**use):
        assert admin_client.post(f"{URL}/{book_id}", json={"action": "restore", "use": use}).status_code == 200
    assert on_book_page() == {"publisher", "tags"}
    pick(publisher="file")
    assert on_book_page() == {"tags"}
    pick(tags="file")
    assert on_book_page() == set()
    pick(publisher="fetched")
    assert on_book_page() == {"publisher"}
    row = admin_client.get(page).get_json()["fetch"]["id"]
    assert admin_client.post(page + "/undo", json={"id": row}).get_json() == {"kept": []}
    assert sides() == {"publisher": "file", "tags": "file"}
    pick(tags="fetched")
    assert on_book_page() == {"tags"} and sides() == {"publisher": "file", "tags": "fetched"}


def test_values_from_before_the_book_arrived_are_not_offered(admin_client, review):
    from cps import ub
    book_id = review(cover=_jpeg("red"))
    review.fetch(book_id, _record(publisher="Web Press"))
    ub.session.query(ub.BookReview).update({"added_at": "2099-01-01T00:00:00Z"})
    ub.session.commit()
    item = _item(admin_client, book_id)
    assert item["match"] is None and item["changed"] == []


def test_no_result_at_all_is_no_match(admin_client, review):
    book_id = review(cover=_jpeg("red"))
    review.fetch(book_id)
    item = _item(admin_client, book_id)
    assert item["flags"] == ["no_match"] and item["match"]["closest"] is None


FULL = dict(title="Quiet Books", authors=["Ann Author", "Bea Second"], description="<p>From the web, and long enough to be a description.</p>",
            series="Silence", series_index=3, publisher="Web Press", publishedDate="2020-05-01", rating=4,
            identifiers={"isbn": "9780000000001"}, tags=["Fetched"], cover="https://covers.example/1.jpg")


def _snapshot(book_id):
    from cps import calibre_db
    from cps.services import metadata_history
    calibre_db.session.expire_all()
    return metadata_history.snapshot(calibre_db.get_book(book_id))


def _cover_bytes(book_id):
    from cps import calibre_db, config
    calibre_db.session.expire_all()
    with open(os.path.join(config.config_calibre_dir, calibre_db.get_book(book_id).path, "cover.jpg"), "rb") as f:
        return f.read()


def test_going_back_to_the_file_and_forward_again(admin_client, review):
    red = _jpeg("red")
    book_id = review(cover=red)
    original = _snapshot(book_id)
    assert review.fetch(book_id, _record(**FULL))
    fetched = _snapshot(book_id)
    assert fetched["title"] == "Quiet Books" and _cover_bytes(book_id) != red

    detail = admin_client.get(f"{URL}/{book_id}").get_json()
    names = [f["name"] for f in detail["fields"]]
    assert names == ["cover", "title", "authors", "series", "publisher", "published_date", "tags", "rating",
                     "identifiers", "description"]
    assert {f["current"] for f in detail["fields"]} == {"fetched"}
    by_name = {f["name"]: f for f in detail["fields"]}
    assert (by_name["title"]["file"], by_name["title"]["fetched"]) == ("Quiet Book", "Quiet Books")
    assert by_name["description"]["fetched"] == "From the web, and long enough to be a description."
    assert admin_client.get(by_name["cover"]["file"]).data == red

    resp = admin_client.post(f"{URL}/{book_id}", json={"action": "restore", "use": {n: "file" for n in names}})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert {f["current"] for f in resp.get_json()["fields"]} == {"file"}
    assert resp.get_json()["reviewed_at"] is None
    assert _snapshot(book_id) == original
    assert _cover_bytes(book_id) == red

    resp = admin_client.post(f"{URL}/{book_id}", json={"action": "restore", "use": {n: "fetched" for n in names}})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert {f["current"] for f in resp.get_json()["fields"]} == {"fetched"}
    assert _snapshot(book_id) == fetched
    assert _cover_bytes(book_id) == _jpeg("blue")


def test_approve_with_one_value_from_the_file(admin_client, review):
    book_id = review(cover=_jpeg("red"))
    review.fetch(book_id, _record(title="Quiet Books", publisher="Web Press"))
    resp = admin_client.post(f"{URL}/{book_id}", json={"action": "approve", "use": {"title": "file"}})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["reviewed_by"] == "admin" and body["reviewed_at"]
    assert (_snapshot(book_id)["title"], _snapshot(book_id)["publisher"]) == ("Quiet Book", "Web Press")
    assert _list(admin_client)["total"] == 0
    again = admin_client.post(f"{URL}/{book_id}", json={"action": "approve"}).get_json()
    assert again["reviewed_at"] == body["reviewed_at"]


def test_tags_added_after_the_fetch_survive_going_back(admin_client, review):
    book_id = review(cover=_jpeg("red"))
    review.fetch(book_id, _record(tags=["Fetched"]))
    resp = admin_client.patch(f"/api/v1/books/{book_id}", json={"tags": ["Fetched", "from-anna"]})
    assert resp.status_code == 200
    admin_client.post(f"{URL}/{book_id}", json={"action": "restore", "use": {"tags": "file"}})
    assert _snapshot(book_id)["tags"] == ["from-anna"]


def test_a_book_that_had_no_cover_can_lose_the_fetched_one(admin_client, review):
    book_id = review()
    review.fetch(book_id, _record(cover="https://covers.example/1.jpg"))
    cover = admin_client.get(f"{URL}/{book_id}").get_json()["fields"][0]
    assert cover["name"] == "cover" and cover["file"] is None and cover["fetched"]
    body = admin_client.post(f"{URL}/{book_id}", json={"action": "restore", "use": {"cover": "file"}}).get_json()
    assert body["book"]["cover_url"] is None and "no_cover" in body["flags"]
    body = admin_client.post(f"{URL}/{book_id}", json={"action": "restore", "use": {"cover": "fetched"}}).get_json()
    assert body["book"]["cover_url"] and "no_cover" not in body["flags"]


@pytest.mark.parametrize("body, code", [
    ([], "invalid_body"), ({"action": "nope"}, "invalid_action"), ({"action": "approve", "use": []}, None),
    ({"action": "approve", "use": ["title"]}, "invalid_field"),
    ({"action": "approve", "use": {"title": "other"}}, "invalid_field"),
    ({"action": "approve", "use": {"path": "file"}}, "invalid_field"),
])
def test_bad_requests(admin_client, review, body, code):
    book_id = review()
    review.fetch(book_id, _record(title="Quiet Books"))
    resp = admin_client.post(f"{URL}/{book_id}", json=body)
    if code is None:
        assert resp.status_code == 200
    else:
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == code
        assert _snapshot(book_id)["title"] == "Quiet Books"


def test_deleted_books_leave_the_list(admin_client, review):
    from cps import calibre_db
    book_id = review()
    assert _list(admin_client)["total"] == 1
    book = calibre_db.get_book(book_id)
    book.uuid = str(uuid.uuid4())     # another library's book with the same id
    calibre_db.session.commit()
    assert _list(admin_client)["total"] == 0
    assert admin_client.get(f"{URL}/{book_id}").status_code == 404


BULK = URL + "/bulk"


def test_approve_everything_without_flags(admin_client, review):
    fine = [review(title=f"Fine {n}", cover=_jpeg("red")) for n in range(3)]
    flagged = review(title="Bare")
    body = admin_client.post(BULK, json={"action": "approve", "unflagged": True}).get_json()
    assert body["count"] == 3
    assert [i["book_id"] for i in _list(admin_client)["items"]] == [flagged]
    reviewed = _list(admin_client, state="reviewed")
    assert {i["book_id"] for i in reviewed["items"]} == set(fine) and reviewed["items"][0]["reviewed_by"] == "admin"
    assert admin_client.post(BULK, json={"action": "approve", "unflagged": True}).get_json()["count"] == 0


def test_bulk_restore_and_approve_report_each_book(admin_client, review):
    first, second = review(cover=_jpeg("red")), review(title="Other Book", cover=_jpeg("red"))
    review.fetch(first, _record(publisher="Web Press"))
    body = admin_client.post(BULK, json={"action": "restore", "ids": [first, second, 99999]}).get_json()
    assert body["count"] == 2 and [(f["id"], f["code"]) for f in body["failed"]] == [(99999, "not_found")]
    assert _snapshot(first)["publisher"] == ""
    assert _list(admin_client)["total"] == 2                 # going back does not approve
    assert admin_client.post(BULK, json={"action": "approve", "ids": [first]}).get_json()["count"] == 1
    # A reviewed book can still switch sides.
    resp = admin_client.post(f"{URL}/{first}", json={"action": "restore", "use": {"publisher": "fetched"}})
    assert resp.get_json()["reviewed_at"] and _snapshot(first)["publisher"] == "Web Press"


def test_use_the_closest_match_and_undo_it(admin_client, review):
    red = _jpeg("red")
    book_id = review(cover=red)
    original = _snapshot(book_id)
    review.fetch(book_id, _record(title="Quiet Book: The Complete Edition", publisher="Web Press", tags=["Fetched"],
                                  cover="https://covers.example/1.jpg"))
    assert _item(admin_client, book_id)["flags"] == ["no_match"]
    resp = admin_client.post(f"{URL}/{book_id}", json={"action": "apply_match"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["flags"] == [] and body["match"]["reason"] == "chosen" and body["match"]["providers"] == ["Stand-in"]
    assert {f["name"] for f in body["fields"]} == {"title", "publisher", "tags", "cover"}
    assert _snapshot(book_id)["title"] == "Quiet Book: The Complete Edition" and _cover_bytes(book_id) != red
    assert admin_client.post(f"{URL}/{book_id}", json={"action": "apply_match"}).status_code == 409
    admin_client.post(BULK, json={"action": "restore", "ids": [book_id]})
    assert _snapshot(book_id) == original and _cover_bytes(book_id) == red


@pytest.mark.parametrize("body", [None, {}, {"action": "nope", "ids": [1]}, {"action": "approve"},
                                  {"action": "approve", "ids": []}, {"action": "restore", "unflagged": True},
                                  {"action": "approve", "ids": list(range(1, 502))}])
def test_bad_bulk_requests(admin_client, review, body):
    assert admin_client.post(BULK, json=body).status_code == 400


def test_bulk_is_for_admins(reader_client):
    assert reader_client.post(BULK, json={"action": "approve", "unflagged": True}).status_code == 403
