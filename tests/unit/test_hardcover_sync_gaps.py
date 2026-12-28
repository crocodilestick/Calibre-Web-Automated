# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Hardcover answers with something missing: no edition, no page count, no book, no answer at all."""

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from cps.services import hardcover

pytestmark = pytest.mark.unit
IDS = {"hardcover-id": "123"}


def _client(user_book=None):
    with patch.object(hardcover.HardcoverClient, "get_privacy", return_value=3):
        client = hardcover.HardcoverClient("token")
    client.get_user_book = lambda ids: user_book
    return client


def _user_book(edition, status=hardcover.STATUS_READING):
    return {"id": 7, "book_id": 1, "status_id": status, "user_book_reads": [], "edition": edition}


@pytest.mark.parametrize("edition", [None, {"id": 42, "pages": None}])
def test_finishing_a_book_without_a_page_count(edition):
    client = _client(_user_book(edition))
    with patch.object(client, "change_book_status") as status, patch.object(client, "execute"):
        client.update_reading_progress(IDS, 40)
        status.assert_not_called()
        client.update_reading_progress(IDS, 100)
    assert status.call_args.args[1] == hardcover.STATUS_READ


@pytest.mark.parametrize("edition", [None, {"id": 42, "pages": None}])
def test_highlight_without_a_page_count(edition):
    client = _client(_user_book(edition))
    answer = {"insert_reading_journal": {"errors": None, "reading_journal": {"id": 5}}}
    with patch.object(client, "execute", return_value=answer) as execute:
        assert client.add_journal_entry(IDS, None, progress_percent=50.0, highlighted_text="Words") == {"id": 5}
    assert execute.call_args.kwargs["variables"]["metadata"] is None


def test_an_edited_highlight_counts_as_sent():
    client = _client()
    with patch.object(client, "execute", return_value={"update_reading_journal": {"errors": None, "id": 5}}):
        assert client.update_journal_entry(5, highlighted_text="Words") == {"id": 5}


def test_the_users_book_is_found_in_another_edition():
    client = hardcover.HardcoverClient.__new__(hardcover.HardcoverClient)
    with patch.object(client, "execute", return_value={"me": [{"user_books": [{"id": 7}]}]}) as execute:
        assert client.get_user_book({"hardcover-id": "123", "hardcover-edition": "9"}) == {"id": 7}
    query, variables = execute.call_args.args
    assert "_or" in query and variables == {"edition": "9", "query": "123"}


def test_a_book_hardcover_cannot_add():
    client = _client(None)  # only an edition id, so add_book() has nothing to add
    with patch.object(client, "execute") as execute:
        client.update_reading_progress({"hardcover-edition": "9"}, 50)
    execute.assert_not_called()


def test_requests_give_up():
    with patch.object(hardcover.requests, "post") as post:
        post.return_value.json.return_value = {"data": {}}
        _client().execute("query")
    assert post.call_args.kwargs["timeout"] == hardcover.REQUEST_TIMEOUT


@pytest.mark.parametrize("value, kept", [("your_hardcover_api_key_here", False), ("real-token", True)])
def test_the_example_token_is_no_token(value, kept, tmp_path):
    out = subprocess.run([sys.executable, "-c", "import os, cps; print('HARDCOVER_TOKEN' in os.environ)"],
                         env=dict(os.environ, HARDCOVER_TOKEN=value, CALIBRE_DBPATH=str(tmp_path)),
                         cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip().endswith(str(kept)), out.stderr[-500:]


# ── the ID lookup ─────────────────────────────────────────────────────────

def _lookup(monkeypatch, provider):
    from cps.tasks import auto_hardcover_id as module
    task = module.TaskAutoHardcoverID.__new__(module.TaskAutoHardcoverID)
    task.log = module.logger.create()
    task.min_confidence, task.total_confidence, task.request_gap = 0.85, 0.0, 0
    task.next_request, task.by_isbn, task.by_title, task.provider = 0, {}, {}, provider()
    provider.retry_after = provider.daily_left = None
    task.auto_matched = task.queued_for_review = task.skipped_no_results = 0
    task.applied = []
    task._apply_hardcover_id = lambda book, result: task.applied.append(result.id) or True
    task._note = lambda *a: None
    monkeypatch.setattr(module.hardcover_ids, "rejected_ids", lambda book_id: set())
    provider.calculate_confidence_score = module.Hardcover.calculate_confidence_score
    monkeypatch.setattr(module, "Hardcover", provider)
    return task


def _book(title, author):
    from types import SimpleNamespace as NS
    return NS(id=1, title=title, authors=[NS(name=author)], identifiers=[], series=[], series_index=None,
              publishers=[], pubdate="1873-01-01")


def test_a_refused_token_is_an_error_not_no_results(monkeypatch):
    class Refuses:
        last_error = "Hardcover refused the token"

        def search(self, query):
            return []
    task = _lookup(monkeypatch, Refuses)
    with pytest.raises(RuntimeError, match="refused the token"):
        task._process_book(_book("Emma", "Jane Austen"))
    assert task.skipped_no_results == 0


def test_the_provider_says_why_it_has_nothing(monkeypatch):
    from cps.metadata_provider import hardcover as provider
    response = provider.requests.Response()
    response.status_code = 401
    monkeypatch.setenv("HARDCOVER_TOKEN", "wrong")
    monkeypatch.setattr(provider, "current_user", None)
    monkeypatch.setattr(provider.requests, "post", lambda *a, **k: response)
    searcher = provider.Hardcover()
    assert searcher.search("Emma") == [] and searcher.last_error == "Hardcover refused the token"


def test_a_near_empty_duplicate_loses(monkeypatch):
    from cps.services.Metadata import MetaRecord

    class Finds:
        last_error = None

        def search(self, query):
            def one(rid, readers, published):
                return MetaRecord(id=rid, title="Around the World in Eighty Days", authors=["Jules Verne"], url="",
                                  source=None, publishedDate=published, readers=readers)
            return [one("duplicate", 1, "1873-01-01"), one("real", 2500, "1872-11-06")]
    task = _lookup(monkeypatch, Finds)
    task._process_book(_book("Around the World in Eighty Days", "Jules Verne"))
    assert task.applied == ["real"]


def _paced(monkeypatch, provider):
    task = _lookup(monkeypatch, provider)
    task.waits = []
    task._sleep_with_cancel_check = lambda seconds: task.waits.append(seconds) or True
    return task


def test_a_busy_hardcover_is_asked_again(monkeypatch):
    class Busy:
        last_error = None

        def search(self, query):
            busy = not self.retry_after and not self.last_error
            self.retry_after, self.last_error = (3.0, "limit") if busy else (None, None)
            return [] if busy else ["found"]
    task = _paced(monkeypatch, Busy)
    assert task._ask(task.provider, task.provider.search, "Emma") == ["found"]
    assert 3 < task.waits[-1] <= 4


def test_the_run_ends_when_the_day_is_used_up(monkeypatch):
    from cps.tasks.auto_hardcover_id import DailyLimit

    class Spent:
        last_error = None

        def search(self, query):
            raise AssertionError("asked anyway")
    task = _paced(monkeypatch, Spent)
    task.provider.daily_left = 12
    with pytest.raises(DailyLimit, match="tomorrow"):
        task._ask(task.provider, task.provider.search, "Emma")


def test_the_isbns_of_all_books_go_out_together(monkeypatch):
    from types import SimpleNamespace as NS
    from cps.services.Metadata import MetaRecord
    asked = []

    class Finds:
        last_error = None
        ISBNS_PER_REQUEST = 100

        def search_isbns(self, isbns):
            asked.append(isbns)
            return [MetaRecord(id="7", title="Dune", authors=["Frank Herbert"], url="", source=None, readers=900,
                               identifiers={"isbn": "0441013597", "hardcover-id": "7"})]

        def search(self, query):
            raise AssertionError("the ISBN was enough")
    task = _paced(monkeypatch, Finds)
    dune = _book("Dune", "Frank Herbert")
    dune.identifiers = [NS(type="isbn", val="978-0-441-01359-3")]
    task._load = {1: dune, 2: _book("Emma", "Jane Austen"), 3: None}.get
    task._look_up_isbns([1, 2, 3])
    assert asked == [["0441013597", "9780441013593"]]
    task._process_book(dune)
    assert task.applied == ["7"]


def test_exact_titles_go_out_together_and_few_readers_are_not_enough(monkeypatch):
    from cps.services.Metadata import MetaRecord
    asked, searched = [], []

    def record(number, title, author, readers):
        return MetaRecord(id=number, title=title, authors=[author], url="", source=None, readers=readers,
                          identifiers={"hardcover-id": number})

    class Finds:
        last_error = None

        def search_titles(self, titles, authors):
            asked.append((titles, authors))
            return [record("1", "Emma", "Jane Austen", 5000), record("2", "Emma", "Charlotte Bronte", 9000),
                    record("3", "Mythos", "Stephen Fry", 4)]

        def search(self, query):
            searched.append(query)
            return [record("4", "Mythos", "Stephen Fry", 3000)]
    task = _paced(monkeypatch, Finds)
    emma, mythos = _book("Emma", "Jane Austen"), _book("Mythos", "Stephen Fry")
    emma.id, mythos.id = 1, 2
    task._load = {1: emma, 2: mythos}.get
    task._look_up_titles([1, 2, 3])
    assert asked == [(["Emma", "Mythos"], ["Jane Austen", "Stephen Fry"])]
    task._process_book(emma)
    assert task.applied == ["1"] and searched == []
    task._process_book(mythos)
    assert task.applied == ["1", "4"] and searched == ["Mythos"]


def test_a_title_match_keeps_the_edition_of_the_isbn(monkeypatch):
    from types import SimpleNamespace as NS
    from cps.services.Metadata import MetaRecord

    def record(**identifiers):
        return MetaRecord(id="8", title="Friendly Fire", authors=["Jane Doe"], url="", source=None, readers=9,
                          identifiers={"hardcover-id": "8", **identifiers})
    searched = []

    class Finds:
        last_error = None

        def search(self, query):
            searched.append(query)
            return [record()]
    task = _paced(monkeypatch, Finds)
    written = []
    task._apply_hardcover_id = lambda book, result: written.append(result.identifiers) or True
    book = _book("Friendly Fire", "Jane Doe")
    book.identifiers = [NS(type="isbn", val="9780441013593")]
    task.by_isbn = {"9780441013593": [record(isbn="9780441013593", **{"hardcover-edition": "80"})]}
    task.by_title = {book.id: [record()]}
    task._process_book(book)
    assert written[0]["hardcover-edition"] == "80"
    assert searched == ["Friendly Fire"]        # few readers: one look for a better entry
