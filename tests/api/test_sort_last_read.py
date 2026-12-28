# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""?sort=lastread: the books somebody is reading first, on any device."""

from datetime import datetime

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def me(api_app):
    from cps import ub
    from cps.progress_syncing.models import ReadingSession
    user = ub.session.query(ub.User).filter(ub.User.name == "admin").one().id
    ub.session.query(ReadingSession).delete()
    for row in ub.session.query(ub.KoboReadingState).all() + ub.session.query(ub.ReadBook).all():
        ub.session.delete(row)
    ub.session.commit()
    yield user
    ub.session.query(ReadingSession).delete()
    for row in ub.session.query(ub.KoboReadingState).all() + ub.session.query(ub.ReadBook).all():
        ub.session.delete(row)
    ub.session.commit()


def _place(user, book, when, percent=40):
    from cps import ub
    ub.session.add(ub.KoboReadingState(user_id=user, book_id=book, current_bookmark=ub.KoboBookmark(
        progress_percent=percent, last_modified=when)))
    ub.session.commit()


def _sitting(user, book, when):
    from cps import ub
    from cps.progress_syncing.models import ReadingSession
    ub.session.add(ReadingSession(user_id=user, book_id=book, source="koreader", key="{}-{}".format(book, when),
                                  started=when, ended=when, seconds=60))
    ub.session.commit()


def _status(user, book, status, when):
    from cps import ub
    ub.session.add(ub.ReadBook(user_id=user, book_id=book, read_status=status, last_modified=when))
    ub.session.commit()


def _ids(client, url="/api/v1/books?sort=lastread&per_page=50"):
    response = client.get(url)
    assert response.status_code == 200, response.get_data(as_text=True)
    body = response.get_json()
    assert body.get("sort") == "lastread"
    return [b["id"] for b in (body.get("books") or body)["items"]]


def test_the_newest_reading_on_any_device_comes_first(admin_client, me):
    newest_first = [b["id"] for b in admin_client.get("/api/v1/books?per_page=50").get_json()["items"]]
    assert _ids(admin_client) == newest_first, "nothing read yet"
    _place(me, 1, datetime(2026, 5, 1, 20, 0, 0, 500))
    _sitting(me, 2, datetime(2026, 5, 1, 21))
    _status(me, 3, 2, datetime(2026, 4, 1))
    rest = [i for i in newest_first if i not in (1, 2, 3)]
    assert _ids(admin_client) == [2, 1, 3] + rest
    # The same day counts by the hour, and the newest of a book's times counts.
    _sitting(me, 1, datetime(2026, 5, 1, 22))
    _sitting(me, 1, datetime(2026, 1, 1))
    assert _ids(admin_client) == [1, 2, 3] + rest


def test_only_real_reading_of_ones_own_counts(admin_client, me):
    before = _ids(admin_client)
    _place(me + 1, before[-1], datetime(2026, 5, 1))
    _sitting(me + 1, before[-1], datetime(2026, 5, 1))
    _status(me, before[-1], 1, datetime(2026, 5, 1))     # ticked off as read
    _place(me, before[-2], datetime(2026, 5, 1), percent=0)  # opened at the cover
    assert _ids(admin_client) == before


def test_a_koreader_place_counts(admin_client, me):
    from cps import ub
    from cps.progress_syncing.models import KOSyncProgress
    before = _ids(admin_client)
    row = KOSyncProgress(user_id=me, document=str(before[-1]), progress="/body", percentage=30.0,
                         device="Kindle", timestamp=datetime(2026, 5, 1))
    ub.session.add(row)
    ub.session.commit()
    try:
        assert _ids(admin_client) == [before[-1]] + before[:-1]
    finally:
        ub.session.delete(row)
        ub.session.commit()


def test_pages_follow_each_other(admin_client, me):
    _sitting(me, 1, datetime(2026, 5, 1))
    whole = _ids(admin_client)
    pages = [i for page in range(1, len(whole) + 1)
             for i in _ids(admin_client, "/api/v1/books?sort=lastread&per_page=1&page={}".format(page))]
    assert pages == whole and whole[0] == 1


@pytest.mark.parametrize("url", ["/api/v1/search?q=dune&", "/api/v1/browse/authors/1/books?", "/api/v1/lists/read?"])
def test_other_lists_take_it(admin_client, me, url):
    before = _ids(admin_client, url + "sort=lastread")
    if len(before) > 1:
        _sitting(me, before[-1], datetime(2026, 5, 1))
        assert _ids(admin_client, url + "sort=lastread") == [before[-1]] + before[:-1]


def test_shelves_and_magic_shelves_take_it(admin_client, me):
    from cps import ub
    shelf = ub.Shelf(name="Last read", user_id=me, is_public=0)
    shelf.books = [ub.BookShelf(book_id=i, order=i) for i in (1, 2, 3)]
    magic = ub.MagicShelf(name="Last read", user_id=me, icon="", rules={"condition": "AND", "rules": [
        {"id": "title", "operator": "is_not_null", "value": None}]})
    ub.session.add_all([shelf, magic])
    ub.session.commit()
    try:
        _sitting(me, 1, datetime(2026, 5, 1))
        _sitting(me, 2, datetime(2026, 5, 2))
        assert _ids(admin_client, "/api/v1/shelves/{}?sort=lastread".format(shelf.id)) == [2, 1, 3]
        assert _ids(admin_client, "/api/v1/magic-shelves/{}/books?sort=lastread".format(magic.id))[:2] == [2, 1]
    finally:
        ub.session.delete(shelf)
        ub.session.delete(magic)
        ub.session.commit()
