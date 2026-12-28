# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin/hardcover: review queue and auto-fetch trigger. No network is used."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from conftest import login

pytestmark = pytest.mark.unit

BASE = "/api/v1/admin/hardcover"


def _candidate(cid, title, identifiers):
    return {"id": cid, "title": title, "authors": ["Frank Herbert"], "url": f"https://hardcover.app/books/{cid}",
            "cover": "//img.hardcover.app/x.jpg", "description": "", "series": "Dune", "series_index": "1",
            "publisher": "Ace", "publishedDate": "1965-08-01", "identifiers": identifiers}


@pytest.fixture
def matches(api_app):
    from cps import ub
    ub.session.query(ub.HardcoverMatchQueue).delete()
    rows = []
    for book_id, title in ((1, "Dune"), (3, "Emma")):
        row = ub.HardcoverMatchQueue(
            book_id=book_id, book_title=title, book_authors="Someone", search_query=title,
            hardcover_results=json.dumps([_candidate(f"{book_id}01", title, {"hardcover-id": f"{book_id}01",
                                                                             "isbn": "9780000000001"}),
                                          _candidate(f"{book_id}02", title + " (alt)",
                                                     {"hardcover-id": f"{book_id}02"})]),
            confidence_scores=json.dumps([[0.72, "title match"], [0.5, "weak"]]),
            created_at=datetime(2026, 1, book_id).isoformat(), reviewed=0)
        ub.session.add(row)
        rows.append(row)
    ub.session.commit()
    ids = [r.id for r in rows]
    yield ids
    ub.session.query(ub.HardcoverMatchQueue).delete()
    ub.session.commit()


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("HARDCOVER_TOKEN", "test-token")


@pytest.fixture
def no_token(monkeypatch):
    from cps import config
    monkeypatch.delenv("HARDCOVER_TOKEN", raising=False)
    monkeypatch.setattr(config, "config_hardcover_token", None, raising=False)


class TestAccess:
    def test_unauthenticated(self, client):
        assert client.get(f"{BASE}/matches").status_code == 401

    @pytest.mark.parametrize("method,path", [("get", "/matches"), ("post", "/matches/1"),
                                             ("post", "/matches/reject-all"), ("get", "/auto-fetch"),
                                             ("post", "/auto-fetch")])
    def test_reader_forbidden(self, client, method, path):
        login(client, "reader")
        resp = getattr(client, method)(BASE + path, json={"action": "reject"})
        assert resp.status_code == 403


class TestMatches:
    def test_list_shape(self, admin_client, matches, token):
        body = admin_client.get(f"{BASE}/matches").get_json()
        assert body["total"] == 2 and body["hardcover_configured"] is True
        first = body["items"][0]
        assert first["book_id"] == 3  # newest first
        assert first["book"]["title"] == "Emma"
        cand = first["candidates"][0]
        assert cand["confidence"] == 0.72 and cand["reason"] == "title match"
        assert cand["cover_url"] == "https://img.hardcover.app/x.jpg"
        assert cand["published_date"] == "1965-08-01"

    def test_paging(self, admin_client, matches):
        body = admin_client.get(f"{BASE}/matches?per_page=1&page=2").get_json()
        assert body["pages"] == 2 and [m["book_id"] for m in body["items"]] == [1]

    def test_not_configured_flag(self, admin_client, no_token):
        assert admin_client.get(f"{BASE}/matches").get_json()["hardcover_configured"] is False

    def test_accept_applies_identifiers(self, admin_client, matches):
        from cps import calibre_db, db, ub
        dune = matches[0]
        resp = admin_client.post(f"{BASE}/matches/{dune}", json={"action": "accept", "result_id": "102"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["result_id"] == "102"
        ids = {i.type: i.val for i in calibre_db.session.query(db.Identifiers).filter(db.Identifiers.book == 1)}
        assert ids["hardcover-id"] == "102" and ids["isbn"] == "9780441013593"
        row = ub.session.query(ub.HardcoverMatchQueue).get(dune)
        assert row.reviewed == 1 and row.review_action == "accept" and row.selected_result_id == "102"
        assert admin_client.post(f"{BASE}/matches/{dune}", json={"action": "reject"}).status_code == 409
        # clean up the identifier so other tests see the seeded library
        calibre_db.session.query(db.Identifiers).filter(db.Identifiers.book == 1,
                                                        db.Identifiers.type == "hardcover-id").delete()
        calibre_db.session.commit()

    def test_accept_unknown_result(self, admin_client, matches):
        resp = admin_client.post(f"{BASE}/matches/{matches[0]}", json={"action": "accept", "result_id": "nope"})
        assert resp.status_code == 400

    def test_reject_and_validation(self, admin_client, matches):
        assert admin_client.post(f"{BASE}/matches/{matches[1]}", json={"action": "bogus"}).status_code == 400
        assert admin_client.post(f"{BASE}/matches/999999", json={"action": "reject"}).status_code == 404
        assert admin_client.post(f"{BASE}/matches/{matches[1]}", json={"action": "reject"}).status_code == 200
        assert admin_client.get(f"{BASE}/matches").get_json()["total"] == 1

    def test_reject_all(self, admin_client, matches):
        assert admin_client.post(f"{BASE}/matches/reject-all").get_json() == {"count": 2}
        assert admin_client.get(f"{BASE}/matches").get_json()["items"] == []
        assert admin_client.post(f"{BASE}/matches/reject-all").get_json() == {"count": 0}

    def test_review_summary_counts_them(self, admin_client, matches, no_token):
        def count():
            return admin_client.get("/api/v1/admin/review/summary").get_json()["hardcover"]
        assert count() == 2
        admin_client.post(f"{BASE}/matches/reject-all")
        assert count() is None      # nothing waiting and no token: the tab stays away

    def test_review_summary_with_a_token(self, admin_client, token):
        assert admin_client.get("/api/v1/admin/review/summary").get_json()["hardcover"] == 0

    def test_csrf_enforced(self, admin_client, matches, csrf_enabled):
        assert admin_client.post(f"{BASE}/matches/reject-all").status_code in (400, 403)


@pytest.fixture
def fake_worker(monkeypatch):
    from cps.services import worker
    from cps.tasks import auto_hardcover_id

    class FakeTask:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.stat = worker.STAT_WAITING
            self.progress = 0
            self.error = None
            self.message = "Waiting"
            self.books_processed = 0

    FakeTask.__name__ = "TaskAutoHardcoverID"
    queued = []
    instance = SimpleNamespace(tasks_added_here=queued)
    monkeypatch.setattr(auto_hardcover_id, "TaskAutoHardcoverID", FakeTask)
    monkeypatch.setattr(worker.WorkerThread, "get_instance", classmethod(lambda cls: instance))
    monkeypatch.setattr(worker.WorkerThread, "add", classmethod(
        lambda cls, user, task, hidden=False: queued.append(
            SimpleNamespace(task=task, user=user, added=datetime(2026, 1, 1), hidden=hidden))))
    return queued


class TestAutoFetch:
    def test_requires_token(self, admin_client, no_token, fake_worker):
        resp = admin_client.post(f"{BASE}/auto-fetch")
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "hardcover_not_configured"
        assert fake_worker == []

    def test_start_and_status(self, admin_client, token, fake_worker):
        assert admin_client.get(f"{BASE}/auto-fetch").get_json()["task"] is None
        resp = admin_client.post(f"{BASE}/auto-fetch")
        assert resp.status_code == 202
        body = resp.get_json()
        assert body["running"] is True and body["task"]["status"] == "waiting" and body["task"]["user"] == "admin"
        assert fake_worker[0].task.kwargs["min_confidence"] == pytest.approx(0.85, abs=0.5)
        assert admin_client.post(f"{BASE}/auto-fetch").status_code == 409
        fake_worker[0].task.stat = 3
        fake_worker[0].task.progress = 1
        status = admin_client.get(f"{BASE}/auto-fetch").get_json()
        assert status["running"] is False and status["task"]["status"] == "finished"


@pytest.fixture
def lookup(api_app, monkeypatch, tmp_path):
    """Run the real task over Emma (book 3) alone, against ``answers``: {search text: results}."""
    from cps import ub
    from cps.services import hardcover_ids
    from cps.services.Metadata import MetaRecord
    from cps.tasks import auto_hardcover_id as module
    monkeypatch.setattr(hardcover_ids.generation, "shared_dir", lambda: str(tmp_path))
    monkeypatch.setenv("HARDCOVER_TOKEN", "test-token")
    asked, answers = [], []

    class Provider(module.Hardcover):
        last_error = None

        def _books(self, *args):        # the searches for many books at once find nothing
            return []

        def search(self, query, *args):
            asked.append(query)
            return [MetaRecord(id=rid, title=title, authors=["Jane Austen"], url="", source=None, readers=5,
                               identifiers={"hardcover-id": rid, "hardcover-slug": "emma"}) for rid, title in answers]
    monkeypatch.setattr(module, "Hardcover", Provider)
    find = module.TaskAutoHardcoverID._get_books_without_hardcover_id
    monkeypatch.setattr(module.TaskAutoHardcoverID, "_get_books_without_hardcover_id",
                        lambda self: [i for i in find(self) if i == 3])

    def run(*results):
        asked.clear()
        answers[:] = results
        with api_app.app_context():
            task = module.TaskAutoHardcoverID(request_gap=0, user="admin")
            task.start(None)
        assert not task.error, task.error
        return len(asked)
    ub.session.query(ub.HardcoverMatchQueue).delete()
    ub.session.commit()
    yield run
    ub.session.query(ub.HardcoverMatchQueue).delete()
    ub.session.commit()
    _emma_ids(remove=True)


def _emma_ids(remove=False):
    from cps import calibre_db, db
    calibre_db.session.rollback()
    rows = calibre_db.session.query(db.Identifiers).filter(db.Identifiers.book == 3,
                                                           db.Identifiers.type.like("hardcover%"))
    found = {r.type: r.val for r in rows}
    if remove:
        rows.delete(synchronize_session=False)
        calibre_db.session.commit()
    return found


def test_a_sure_match_is_applied_and_can_be_undone(lookup, admin_client):
    assert lookup(("900", "Emma"))
    assert _emma_ids() == {"hardcover-id": "900", "hardcover-slug": "emma"}
    status = admin_client.get(f"{BASE}/auto-fetch").get_json()
    assert status["running"] is False
    assert (status["task"]["status"], status["task"]["auto_matched"], status["task"]["user"]) == ("finished", 1, "admin")
    assert admin_client.get(f"{BASE}/matches").get_json()["total"] == 0
    applied = admin_client.get(f"{BASE}/matches?applied=1").get_json()["items"]
    assert [m["book_id"] for m in applied] == [3]

    undo = f"{BASE}/matches/{applied[0]['id']}"
    assert admin_client.post(undo, json={"action": "undo"}).status_code == 200
    assert _emma_ids() == {}
    assert admin_client.post(undo, json={"action": "undo"}).status_code == 409
    lookup(("900", "Emma"))                                     # not this one again
    assert _emma_ids() == {}
    assert admin_client.get(f"{BASE}/matches").get_json()["total"] == 0


def test_an_id_taken_off_by_hand_stays_off(lookup):
    lookup(("900", "Emma"))
    _emma_ids(remove=True)
    lookup(("900", "Emma"), ("901", "Emma"))
    assert _emma_ids()["hardcover-id"] == "901"


def test_a_book_that_is_not_found_waits_a_month(lookup):
    from cps import ub
    assert lookup() > 0
    assert lookup() == 0
    row = ub.session.query(ub.HardcoverMatchQueue).one()
    assert row.reviewed == 1 and row.review_action == "not_found"
    row.search_query = "Ema"                                    # the title was corrected since
    ub.session.commit()
    assert lookup() > 0
    row = ub.session.query(ub.HardcoverMatchQueue).one()
    row.reviewed_at = "2020-01-01T00:00:00"
    ub.session.commit()
    assert lookup() > 0


def test_an_unsure_match_waits_and_a_rejected_one_stays_away(lookup, admin_client):
    lookup(("902", "Emma: An Annotated Edition"))
    waiting = admin_client.get(f"{BASE}/matches").get_json()["items"]
    assert [c["id"] for c in waiting[0]["candidates"]] == ["902"] and _emma_ids() == {}
    assert lookup(("902", "Emma: An Annotated Edition")) == 0    # already waiting
    admin_client.post(f"{BASE}/matches/{waiting[0]['id']}", json={"action": "reject"})
    assert lookup(("902", "Emma: An Annotated Edition"), ("903", "Emmanuel")) > 0   # nor a weaker one in its place
    assert admin_client.get(f"{BASE}/matches").get_json()["total"] == 0


def test_a_run_in_another_worker_shows_and_stops(admin_client, token, monkeypatch, tmp_path):
    from cps.services import hardcover_ids
    monkeypatch.setattr(hardcover_ids.generation, "shared_dir", lambda: str(tmp_path))
    hardcover_ids.save_status({"stat": 2, "progress": 0.5, "user": "System", "added": "2099-01-01T00:00:00",
                               "books_processed": 7})
    lock = hardcover_ids.RunLock()
    assert lock.acquire()
    body = admin_client.get(f"{BASE}/auto-fetch").get_json()
    assert body["running"] is True and body["task"]["books_processed"] == 7
    assert admin_client.post(f"{BASE}/auto-fetch").status_code == 409
    assert admin_client.delete(f"{BASE}/auto-fetch").status_code == 200 and hardcover_ids.stop_requested()
    lock.release()                                              # its worker was restarted
    body = admin_client.get(f"{BASE}/auto-fetch").get_json()
    assert body["running"] is False and body["task"]["status"] == "ended"


def test_saving_the_schedule_applies_it(admin_client, token, monkeypatch):
    from cps.services.background_scheduler import BackgroundScheduler
    jobs = BackgroundScheduler().scheduler

    def lookups():
        return [str(j.trigger) for j in jobs.get_jobs() if j.name == "hardcover auto-fetch"]
    url = "/api/v1/cwa/settings"
    try:
        assert admin_client.patch(url, json={"hardcover_auto_fetch_enabled": True,
                                             "hardcover_auto_fetch_schedule": "6hours"}).status_code == 200
        assert lookups() == ["interval[6:00:00]"]
        admin_client.patch(url, json={"hardcover_auto_fetch_schedule": "daily", "hardcover_auto_fetch_schedule_hour": 4})
        assert len(lookups()) == 1 and "hour='4'" in lookups()[0]
    finally:
        admin_client.patch(url, json={"hardcover_auto_fetch_enabled": False, "hardcover_auto_fetch_schedule": "weekly",
                                      "hardcover_auto_fetch_schedule_hour": 2})
    assert lookups() == []
