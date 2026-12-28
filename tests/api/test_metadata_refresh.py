# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Fetching chosen books again: what a run writes, how it reports, stopping and undo."""

import json
import os
import sqlite3

import pytest

from conftest import login
from test_metadata_fetch import (  # noqa: F401 - fixtures
    ONE, TITLE, TWO, FakeProvider, _book, _record, book, providers, settings)

pytestmark = pytest.mark.unit
RUNS = "/api/v1/metadata/refreshes"
ALL = ["title", "authors", "description", "cover", "publisher", "published_date", "series", "tags", "rating", "identifiers"]


@pytest.fixture(autouse=True)
def worker(monkeypatch, api_app):
    from cps.services import task_jobs
    monkeypatch.setattr(task_jobs, "worker_alive", lambda: True)
    yield
    store = task_jobs.store()
    for job in store.list(kind="metadata_refresh"):
        store.request_cancel(job.id)


def _start(client, ids, mode="fill", fields=ALL):
    resp = client.post("/api/v1/books/bulk/refresh", json={"book_ids": ids, "mode": mode, "fields": fields})
    assert resp.status_code == 202, resp.get_json()
    return resp.get_json()["run"]["id"]


def _work(run):
    """One pass of the runner over what is waiting."""
    from cps import calibre_db, metadata_helper
    from cps.services import metadata_refresh as refresh
    asked = refresh.asked_for(run)
    for book_id, _tries in refresh.waiting(run):
        result = metadata_helper.fetch_for_book(book_id, source="refresh", refresh=asked) \
            if refresh.still_there(run, book_id) else None
        refresh.note(run, book_id, result)
    calibre_db.session.expire_all()


def _shown(client, run, **query):
    return client.get(f"{RUNS}/{run}", query_string=query).get_json()


def _modified(client, book_id):
    return _book(client, book_id)["last_modified"]


def test_only_what_is_missing(admin_client, settings, providers, book):
    settings(auto_metadata_fetch_enabled=0, auto_metadata_smart_application=0, auto_metadata_update_description=0)
    admin_client.patch(f"/api/v1/books/{book}", json={"publisher": "Mine", "tags": ["Kept"]})
    providers(FakeProvider("One", _record(**{**ONE, **TWO, "description": ONE["description"]})))
    run = _start(admin_client, [book])
    before = _shown(admin_client, run)
    assert before["run"]["running"] and before["counts"]["waiting"] == 1
    _work(run)
    after = _book(admin_client, book)
    assert after["publishers"][0]["name"] == "Mine" and [t["name"] for t in after["tags"]] == ["Kept"]
    assert "From one" in after["description_html"], "the choice wins over the setting"
    shown = _shown(admin_client, run)
    assert not shown["run"]["running"] and shown["undoable"] == [book]
    assert {c["field"] for c in shown["items"][0]["changes"]} == {
        "description", "series", "rating", "published_date", "identifiers"}


def test_replace_touches_only_the_chosen_fields_and_is_undone(admin_client, settings, providers, book):
    assert admin_client.patch(f"/api/v1/books/{book}", json={
        "publisher": "Old House", "description": "<p>Old</p>"}).status_code == 200
    providers(FakeProvider("One", _record(title=TITLE + ": A Novel", **{**ONE, "publisher": ""})),
              FakeProvider("Two", _record(publisher="Second House", rating=5)))
    run = _start(admin_client, [book], "replace", ["publisher", "description"])
    _work(run)
    after = _book(admin_client, book)
    assert after["title"] == TITLE and not after["rating"] and not after["identifiers"]
    assert after["publishers"][0]["name"] == "Second House", "the second provider has what the first lacks"
    assert "From one" in after["description_html"]

    done = admin_client.post(f"{RUNS}/{run}/undo", json={"book_ids": [book]}).get_json()
    assert done == {"done": [book], "kept": 0, "failed": []}
    after = _book(admin_client, book)
    assert after["publishers"][0]["name"] == "Old House" and "Old" in after["description_html"]
    shown = _shown(admin_client, run)
    assert shown["undoable"] == [] and shown["items"][0]["undone"] and shown["items"][0]["changes"] == []
    again = admin_client.post(f"{RUNS}/{run}/undo", json={"book_ids": [book]}).get_json()
    assert again["done"] == [] and again["failed"][0]["id"] == book


def test_the_same_values_change_nothing(admin_client, settings, providers, book):
    everything = _record(**{**ONE, **TWO})
    providers(FakeProvider("One", everything))
    _work(_start(admin_client, [book], "replace"))
    before = _modified(admin_client, book)
    run = _start(admin_client, [book], "replace")
    _work(run)
    assert _shown(admin_client, run)["counts"]["same"] == 1
    assert _modified(admin_client, book) == before

    # The next match writes names in capitals, doesn't know the number, and only the year.
    providers(FakeProvider("One", _record(**{**ONE, **TWO, "publisher": "FIRST HOUSE", "series": "FETCHINGS",
                                             "tags": ["FICTION"], "series_index": None, "publishedDate": "2011"})))
    _work(_start(admin_client, [book], "replace"))
    assert _modified(admin_client, book) == before and float(_book(admin_client, book)["series_index"]) == 3


def test_a_placeholder_cover_changes_nothing(admin_client, settings, providers, book, monkeypatch):
    from cps import calibre_db, config, helper
    folder = os.path.join(config.get_book_path(), calibre_db.get_book(book).path)
    with open(os.path.join(folder, "cover.jpg"), "wb") as f:
        f.write(b"good")
    calibre_db.get_book(book).has_cover = 1
    calibre_db.session.commit()
    monkeypatch.setattr(helper, "save_cover_from_url", lambda url, path: (False, helper.NoCover("no cover")))
    providers(FakeProvider("One", _record(cover="https://x/placeholder")))
    run = _start(admin_client, [book], "replace", ["cover"])
    _work(run)
    shown = _shown(admin_client, run)
    assert shown["counts"]["same"] == 1 and shown["undoable"] == [], "answered, and nothing to change"
    with open(os.path.join(folder, "cover.jpg"), "rb") as f:
        assert f.read() == b"good"


def test_the_same_cover_is_no_change_and_keeps_the_old_one(admin_client, settings, providers, book, monkeypatch):
    from cps import calibre_db, config, helper
    from cps.services import metadata_history as history
    folder = os.path.join(config.get_book_path(), calibre_db.get_book(book).path)
    with open(os.path.join(folder, "cover.jpg"), "wb") as f:
        f.write(b"first")
    calibre_db.get_book(book).has_cover = 1
    calibre_db.session.commit()

    def save(url, path):
        with open(os.path.join(path, "cover.jpg"), "wb") as f:
            f.write(url.rsplit("/", 1)[1].encode())
        return True, None
    monkeypatch.setattr(helper, "save_cover_from_url", save)

    def fetch(cover):
        providers(FakeProvider("One", _record(cover="https://x/" + cover)))
        run = _start(admin_client, [book], "replace", ["cover"])
        _work(run)
        return run

    def kept():
        with open(history.kept_cover(book), "rb") as f:
            return f.read()
    second = fetch("second")
    assert kept() == b"first"
    assert _shown(admin_client, fetch("second"))["counts"]["same"] == 1
    assert kept() == b"first" and _shown(admin_client, second)["undoable"] == [book]

    third = fetch("third")
    assert kept() == b"second"
    assert _shown(admin_client, second)["undoable"] == [], "only the latest change can go"
    assert admin_client.post(f"{RUNS}/{second}/undo", json={"book_ids": [book]}).get_json()["done"] == []
    assert admin_client.post(f"{RUNS}/{third}/undo", json={"book_ids": [book]}).get_json()["done"] == [book]
    with open(os.path.join(folder, "cover.jpg"), "rb") as f:
        assert f.read() == b"second"
    # The first cover is gone by now, and Undo says so instead of claiming it.
    change = _shown(admin_client, second)["items"][0]["changes"][0]
    assert change["field"] == "cover" and change["kept_cover"] is False


def test_files_and_kobos_hear_about_it(admin_client, settings, providers, book, monkeypatch, tmp_path):
    from cps import paths, ub
    monkeypatch.setattr(paths, "metadata_change_logs_dir", lambda: str(tmp_path / "logs"))
    ub.session.add(ub.KoboSyncedBooks(user_id=1, book_id=book))
    ub.session.commit()
    try:
        providers(FakeProvider("One", _record(**ONE)))
        _work(_start(admin_client, [book]))
        notes = list((tmp_path / "logs").iterdir())
        assert len(notes) == 1 and json.loads(notes[0].read_text())["title"] == TITLE
        con = sqlite3.connect(paths.app_db_path())
        assert con.execute("SELECT resend FROM kobo_synced_books WHERE book_id = ?", (book,)).fetchone() == (1,)
        con.close()
        _work(_start(admin_client, [book]))
        assert len(list((tmp_path / "logs").iterdir())) == 1, "nothing changed the second time"
    finally:
        ub.session.expire_all()
        ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.book_id == book).delete()
        ub.session.commit()


def test_a_match_counts_although_another_provider_is_down(admin_client, settings, providers, book, monkeypatch):
    class Broken(FakeProvider):
        def search(self, *a, **k):
            raise RuntimeError("down")
    providers(Broken("One"), FakeProvider("Two", _record(**ONE)))
    _work(_start(admin_client, [book], "replace"))
    run = _start(admin_client, [book], "replace")
    _work(run)
    assert _shown(admin_client, run)["counts"]["same"] == 1

    # A cover that could not be downloaded is no "nothing new".
    from cps import helper
    monkeypatch.setattr(helper, "save_cover_from_url", lambda url, path: (False, "refused"))
    providers(FakeProvider("Two", _record(cover="https://x/c.jpg")))
    run = _start(admin_client, [book], "replace", ["cover"])
    _work(run)
    _work(run)
    assert _shown(admin_client, run)["counts"]["unanswered"] == 1


def test_no_match_no_answer_and_try_again(admin_client, settings, providers, book):
    class Broken(FakeProvider):
        def search(self, *a, **k):
            raise RuntimeError("down")
    providers(Broken("One"))
    run = _start(admin_client, [book])
    _work(run)
    assert _shown(admin_client, run)["counts"]["waiting"] == 1, "a second try comes later"
    _work(run)
    shown = _shown(admin_client, run)
    assert shown["counts"]["unanswered"] == 1 and shown["again"] == [book] and not shown["run"]["running"]

    providers(FakeProvider("One", _record(title=TITLE + ": A Long Tale", **ONE)))
    run = _start(admin_client, shown["again"])
    _work(run)
    item = _shown(admin_client, run, show="unmatched")["items"][0]
    assert item["outcome"] == "unsure" and item["closest"]["title"] == TITLE + ": A Long Tale"
    assert _shown(admin_client, run, show="changed")["items"] == []
    assert admin_client.get(f"{RUNS}/{run}?show=nope").status_code == 400


def test_stop_leaves_the_rest_out(admin_client, settings, providers, book):
    providers(FakeProvider("One", _record(**ONE)))
    run = _start(admin_client, [book])
    assert admin_client.post(f"{RUNS}/{run}/stop").get_json()["run"]["running"] is False
    _work(run)
    assert not _book(admin_client, book)["description_html"]
    assert _shown(admin_client, run)["again"] == [book]


def test_a_deleted_book_whose_id_was_reused_is_left_alone(admin_client, settings, providers, book):
    from cps.services import metadata_history as history, metadata_refresh as refresh
    providers(FakeProvider("One", _record(**ONE)))
    run = refresh.create(1, "admin", [(book, "another-uuid")], {"description"}, True)
    _work(run)
    assert refresh.books(run)[0]["outcome"] == refresh.GONE
    assert not _book(admin_client, book)["description_html"] and _shown(admin_client, run)["items"] == []
    assert history.book_uuid(book) != "another-uuid"


def test_who_may_and_what_is_refused(api_app, admin_client, settings, providers, book, monkeypatch):
    from cps.services import metadata_refresh as refresh, task_jobs
    reader_client = api_app.test_client()
    login(reader_client, "reader")
    providers(FakeProvider("One"))
    good = {"book_ids": [book], "mode": "fill", "fields": ["tags"]}
    url = "/api/v1/books/bulk/refresh"
    assert reader_client.post(url, json=good).status_code == 403
    assert reader_client.get(RUNS).status_code == 403
    for bad in ({"mode": "maybe"}, {"fields": []}, {"fields": ["nope"]}, {"book_ids": []}, {"fields": [["tags"]]}):
        assert admin_client.post(url, json={**good, **bad}).status_code == 400, bad
    assert admin_client.post(url, json={**good, "book_ids": [999999]}).status_code == 404
    run = _start(admin_client, [book])
    for call in (reader_client.get(f"{RUNS}/{run}"), reader_client.post(f"{RUNS}/{run}/stop"),
                 reader_client.post(f"{RUNS}/{run}/undo", json={"book_ids": [book]})):
        assert call.status_code == 403
    assert admin_client.get(f"{RUNS}/999999").status_code == 404
    offer = admin_client.get(RUNS).get_json()
    assert offer["runs"][0]["id"] == run and "description" in offer["fields"]
    assert refresh.runs(user_id=424242) == []
    providers()
    assert admin_client.post(url, json=good).status_code == 409
    monkeypatch.setattr(task_jobs, "worker_alive", lambda: False)
    assert admin_client.post(url, json=good).status_code == 503


def test_the_gap_run_does_not_count_it_as_tried(admin_client, settings, providers, book):
    from cps.services import metadata_history as history
    providers(FakeProvider("One", _record(publisher="A House")))
    _work(_start(admin_client, [book], "replace", ["publisher"]))
    assert book in history.books_with_gaps({"description"})
