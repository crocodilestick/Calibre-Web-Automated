# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""News about the series people own (cps/api/series_news.py) with a fake Hardcover. No network."""

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from conftest import login
from test_upcoming import library, source  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit

AUTHOR = "Frank Herbert"
SOON = (date.today() + timedelta(days=90)).isoformat()
LONG_AGO = "2020-01-01T00:00:00Z"


def link(position, title, released=None, series_id=77, book_id=None):
    return {"series_id": series_id, "position": position, "details": str(position), "compilation": False,
            "book": {"id": book_id or position * 100, "title": title, "release_date": released, "users_count": 5,
                     "canonical_id": None, "compilation": False, "is_partial_book": False, "image": None,
                     "contributions": [{"contribution": "Author", "author": {"name": AUTHOR}}]}}


class FakeHardcover:
    __id__, __name__, active = "hardcover", "Hardcover", True

    def __init__(self):
        self.last_error = self.daily_left = None
        self.token, self.asked, self.down = "t", [], False
        self.links = [link(1, "Dune", "1965-08-01"), link(2, "Dune Messiah", "1969-10-15"), link(3, "Children of Dune", SOON)]

    def server_token(self):
        return self.token

    def _answer(self, found):
        self.last_error = "Hardcover answered HTTP 500" if self.down else None
        return [] if self.down else found

    def series_of(self, ids, titles, authors):
        self.asked.append(("series", ids, titles, authors))
        return self._answer([{"title": t, "contributions": [{"author": {"name": AUTHOR}}], "book_series": [
            {"position": p, "series": {"id": 77, "name": "Dune Chronicles", "canonical_id": None}}]}
            for p, t in ((1, "Dune"), (2, "Dune Messiah"))])

    def series_books(self, ids):
        self.asked.append(("books", ids))
        return self._answer(self.links)


class FakeApple:
    __id__, __name__, active, provides = "itunes", "Apple Books", True, None
    dates, down = {}, False

    def search(self, query, generic_cover="", locale="en"):
        if self.down:
            raise RuntimeError("down")
        return [SimpleNamespace(id=t, title=t, authors=[AUTHOR], publishedDate=d, identifiers={}, languages=[], series="",
                                series_index=None, cover="") for t, d in self.dates.items()]


@pytest.fixture
def shops(api_app, monkeypatch):
    import cwa_series_news as store
    import cwa_external_downloads as d
    from cps import metadata_helper, ub
    from cps.api import series_news

    def clear():
        with store._connect() as con:
            for table in ("cwa_series", "cwa_series_news", "cwa_series_choices", "cwa_series_hidden", "cwa_series_state"):
                con.execute("DELETE FROM " + table)
        with d._connect() as con:
            con.execute("DELETE FROM cwa_external_downloads")
        for user in ub.session.query(ub.User).all():
            user.view_settings = {k: v for k, v in (user.view_settings or {}).items() if k != "series_news"}
        ub.session.commit()
    clear()
    fakes = {"hardcover": FakeHardcover(), "itunes": FakeApple()}
    monkeypatch.setattr(series_news, "_provider", fakes.get)
    monkeypatch.setattr(series_news, "REQUEST_GAP", 0)
    monkeypatch.setattr(metadata_helper, "_refusals", {})
    monkeypatch.setattr(metadata_helper, "_CALL_GAP_SECONDS", 0)
    yield SimpleNamespace(**fakes)
    clear()


@pytest.fixture
def reader(api_app):
    client = api_app.test_client()
    login(client, "reader")
    return client


def run(app, times=1):
    from cps.api import series_news
    with app.app_context():
        for _ in range(times):
            series_news.run_due()


def again(app, times=1):
    """Another week."""
    import cwa_series_news as store
    store.set_state("next", LONG_AGO)
    with store._connect() as con:
        con.execute("UPDATE cwa_series SET checked = ? WHERE checked IS NOT NULL", (LONG_AGO,))
        con.execute("UPDATE cwa_series_news SET date_checked = ?", (LONG_AGO,))
    run(app, times)


def titles(client):
    r = client.get("/api/v1/series-news")
    assert r.status_code == 200, r.get_json()
    return [i["title"] for i in r.get_json()["items"]]


def dune(client):
    from cps import calibre_db, db
    return calibre_db.session.query(db.Series.id).filter(db.Series.name == "Dune").scalar()


# ---- the check --------------------------------------------------------------------------

def test_lists_the_next_book(admin_client, reader, shops, api_app):
    run(api_app)
    item, = admin_client.get("/api/v1/series-news").get_json()["items"]
    assert (item["title"], item["position"], item["series"]["name"], item["release_date"], item["language"]) == (
        "Children of Dune", 3, "Dune", SOON, "eng")
    assert item["new"] is False  # it was announced before CWA first looked
    assert titles(reader) == ["Children of Dune"]
    # Two questions for the whole library, and none on the next tick.
    assert [a[0] for a in shops.hardcover.asked] == ["series", "books"]
    run(api_app)
    assert len(shops.hardcover.asked) == 2


def test_a_later_announcement_is_new_until_seen(admin_client, shops, api_app):
    kept, shops.hardcover.links = shops.hardcover.links, shops.hardcover.links[:2]
    run(api_app)
    assert titles(admin_client) == []
    shops.hardcover.links = kept
    again(api_app)
    assert admin_client.get("/api/v1/series-news").get_json()["items"][0]["new"] is True
    assert admin_client.get("/api/v1/auth/me").get_json()["series_news"] == 1
    import cwa_series_news as store
    with store._connect() as con:
        con.execute("UPDATE cwa_series_news SET found = ?", (LONG_AGO,))
    assert admin_client.patch("/api/v1/series-news", json={"seen": True}).status_code == 200
    assert admin_client.get("/api/v1/series-news").get_json()["items"][0]["new"] is False
    assert admin_client.get("/api/v1/auth/me").get_json()["series_news"] == 0
    # Hardcover dropped it again.
    shops.hardcover.links = kept[:2]
    again(api_app)
    assert titles(admin_client) == []


def test_apple_books_has_the_last_word_on_the_date(admin_client, shops, api_app):
    later = (date.today() + timedelta(days=95)).isoformat()
    shops.itunes.dates = {"Children of Dune": later, "Children of Dune: A Study Guide": SOON}
    run(api_app, 2)
    item, = admin_client.get("/api/v1/series-news").get_json()["items"]
    assert (item["release_date"], item["date_source"]) == (later, "itunes")
    again(api_app)  # Hardcover's date doesn't come back
    assert admin_client.get("/api/v1/series-news").get_json()["items"][0]["release_date"] == later


def test_no_answer_changes_nothing(admin_client, shops, api_app):
    import cwa_series_news as store
    run(api_app)
    shops.hardcover.down = True
    again(api_app)
    assert titles(admin_client) == ["Children of Dune"]
    assert admin_client.get("/api/v1/series-news").get_json()["problem"] == "answer"
    assert store.state("next") > store.now()


def test_without_a_token(admin_client, reader, shops, api_app):
    shops.hardcover.token = None
    run(api_app)
    assert admin_client.get("/api/v1/series-news").get_json()["problem"] == "token"
    assert reader.get("/api/v1/series-news").get_json()["problem"] is None
    shops.hardcover.token = "t"  # the next ticks notice
    run(api_app, 2)
    assert titles(reader) == ["Children of Dune"]


# ---- whose series -----------------------------------------------------------------------

def test_which_series(admin_client, reader, shops, api_app):
    run(api_app)
    url = "/api/v1/series-news/series/%d" % dune(admin_client)
    assert reader.patch("/api/v1/series-news", json={"which": "read"}).get_json() == {"which": "read"}
    assert titles(reader) == [] and titles(admin_client) == ["Children of Dune"]
    from cps import ub
    user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    mark = ub.ReadBook(user_id=user.id, book_id=1, read_status=ub.ReadBook.STATUS_FINISHED)
    ub.session.add(mark)
    ub.session.commit()
    try:
        assert titles(reader) == ["Children of Dune"]
    finally:
        ub.session.delete(mark)
        ub.session.commit()
    reader.patch("/api/v1/series-news", json={"which": "follow"})
    assert reader.get(url).get_json()["on"] is False
    followed = reader.put(url, json={"on": True}).get_json()
    assert followed["on"] and followed["next"]["title"] == "Children of Dune" and titles(reader) == ["Children of Dune"]
    # Off beats "all".
    admin_client.put(url, json={"on": False})
    assert titles(admin_client) == [] and admin_client.get(url).get_json()["next"] is None


def test_hidden_books_give_nothing_away(reader, shops, api_app, monkeypatch):
    """A series all of whose books the reader may not see doesn't exist for them."""
    run(api_app)
    from cps import calibre_db, db

    def tag(on):
        private = calibre_db.session.query(db.Tags).filter(db.Tags.name == "Private").one()
        for book in calibre_db.session.query(db.Books).filter(db.Books.id.in_([1, 2])).all():
            (book.tags.append if on else book.tags.remove)(private)
        calibre_db.session.commit()
    series_id = dune(reader)
    tag(True)
    try:
        assert titles(reader) == []
        assert reader.get("/api/v1/series-news/series/%d" % series_id).status_code == 404
        import cwa_series_news as store
        assert reader.put("/api/v1/series-news/%d/hidden" % store.news()[0]["id"]).status_code == 404
    finally:
        tag(False)


def test_not_interested_and_undo(admin_client, reader, shops, api_app):
    run(api_app)
    news = admin_client.get("/api/v1/series-news").get_json()["items"][0]["id"]
    url = "/api/v1/series-news/%d/hidden" % news
    assert reader.put(url).status_code == 204
    assert titles(reader) == [] and titles(admin_client) == ["Children of Dune"]
    assert reader.delete(url).status_code == 204 and titles(reader) == ["Children of Dune"]


def test_adding_it_takes_it_off_the_news(admin_client, shops, source, api_app):  # noqa: F811
    run(api_app)
    n = admin_client.get("/api/v1/series-news").get_json()["items"][0]
    r = admin_client.post("/api/v1/upcoming", json={
        "title": n["title"], "authors": n["authors"], "language": n["language"], "series": n["series"]["name"],
        "series_index": str(n["position"]), "provider": n["provider"], "provider_id": n["provider_id"],
        "release_date": n["release_date"], "date_rough": n["date_rough"], "date_source": n["date_source"]})
    assert r.status_code == 201
    assert titles(admin_client) == []
    of = admin_client.get("/api/v1/series-news/series/%d" % dune(admin_client)).get_json()
    assert of["waiting"] is True and of["next"]["title"] == "Children of Dune"
    assert admin_client.delete("/api/v1/upcoming/%d" % r.get_json()["entry"]["id"]).status_code == 204
    assert titles(admin_client) == ["Children of Dune"]


def test_a_book_that_is_here_is_no_news(admin_client, shops, api_app, library):  # noqa: F811
    from cps import calibre_db, db
    run(api_app)
    made = library("Children of Dune", AUTHOR)
    book = calibre_db.session.get(db.Books, made)
    book.series.append(calibre_db.session.query(db.Series).filter(db.Series.name == "Dune").one())
    book.series_index = "3"
    calibre_db.session.commit()
    try:
        assert titles(admin_client) == []
    finally:
        book.series = []
        calibre_db.session.commit()


@pytest.mark.parametrize("body", [{}, [], {"which": "some"}, {"seen": False}, {"what": 1}])
def test_bad_settings(admin_client, shops, body):
    assert admin_client.patch("/api/v1/series-news", json=body).status_code == 400


# ---- messages ---------------------------------------------------------------------------

def test_one_message_about_what_is_new(admin_client, shops, api_app, monkeypatch):
    from cps import ub
    from cps.services import notifications
    sent = []
    # Only the admin: other tests may leave settings on the other accounts.
    monkeypatch.setattr(notifications, "user_services", lambda user, settings=None:
                        {"ntfy": lambda: user.name} if user.name == "admin" else {})
    monkeypatch.setattr(notifications, "deliver", lambda build, title, body: sent.append((build(), title, body)) or True)
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    kept, admin.notifications = admin.notifications, {"ntfy_topic": "x"}
    ub.session.commit()
    try:
        links, shops.hardcover.links = shops.hardcover.links, shops.hardcover.links[:2] + [link(3, "Children of Dune")]
        run(api_app, 3)
        assert sent == []  # known from the first look
        shops.hardcover.links = links[:2] + [link(3, "Children of Dune", book_id=901)]
        again(api_app, 4)
        assert sent == [("admin", "News about your series", "Dune 3: Children of Dune, no date yet\n/upcoming")] or \
            sent[0][2].startswith("Dune 3: Children of Dune, no date yet")
        assert len(sent) == 1
    finally:
        admin.notifications = kept
        ub.session.commit()


def test_a_deleted_account_leaves_nothing(admin_client, shops, api_app):
    import cwa_series_news as store
    store.choose(999, 1, True)
    store.hide(999, "5")
    store.forget_user(999)
    assert store.choices(999) == {} and store.hidden(999) == set()
