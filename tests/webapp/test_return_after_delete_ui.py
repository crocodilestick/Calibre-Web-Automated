# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Removing a book leads back to the list it was opened from."""

import re

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.webapp

LISTS = {"publishers": ("publishers", "publisher"), "authors": ("authors", "author"),
         "series": ("series", "series"), "tags": ("tags", "tag")}


@pytest.fixture
def three(api_app):
    """Three books that share a publisher, an author, a series and a tag: {kind: id}, book ids."""
    import uuid
    from cps import calibre_db
    s = calibre_db.session
    name = f"Return {uuid.uuid4().hex[:6]}"
    books, ids = [], {}
    for kind, (table, _) in LISTS.items():
        columns, values = ("name", ":n") if kind == "tags" else ("name, sort", ":n, :n")
        ids[kind] = s.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({values})"), {"n": name}).lastrowid
    for i in range(3):
        book = s.execute(text(
            "INSERT INTO books (title, author_sort, timestamp, pubdate, series_index, path, has_cover, last_modified) "
            "VALUES (:t, :n, '2020-01-01 10:00:00+00:00', '2001-05-01 00:00:00+00:00', :i, :p, 0, "
            "'2020-01-01 10:00:00+00:00')"), {"t": f"{name} {i}", "n": name, "i": i + 1, "p": f"{name}/{i}"}).lastrowid
        for kind, (table, column) in LISTS.items():
            s.execute(text(f"INSERT INTO books_{table}_link (book, {column}) VALUES (:b, :i)"), {"b": book, "i": ids[kind]})
        books.append(book)
    s.commit()
    yield ids, books, name
    for book in books:
        for table in ("publishers", "authors", "series", "tags"):
            s.execute(text(f"DELETE FROM books_{table}_link WHERE book = :b"), {"b": book})
        s.execute(text("DELETE FROM books WHERE id = :b"), {"b": book})
    for kind, (table, _) in LISTS.items():
        s.execute(text(f"DELETE FROM {table} WHERE id = :i"), {"i": ids[kind]})
    s.commit()


@pytest.fixture
def three_more(three):
    """The same books, with a language, a rating and a format nothing else in the library has."""
    from cps import calibre_db
    s = calibre_db.session
    _, books, _ = three
    language = s.execute(text("INSERT INTO languages (lang_code) VALUES ('isl')")).lastrowid
    rating = s.execute(text("INSERT INTO ratings (rating) VALUES (3)")).lastrowid
    for b in books:
        s.execute(text("INSERT INTO books_languages_link (book, lang_code, item_order) VALUES (:b, :i, 0)"), {"b": b, "i": language})
        s.execute(text("INSERT INTO books_ratings_link (book, rating) VALUES (:b, :i)"), {"b": b, "i": rating})
        s.execute(text("INSERT INTO data (book, format, uncompressed_size, name) VALUES (:b, 'LRF', 1, 'x')"), {"b": b})
    s.commit()
    yield {"languages": "isl", "ratings": rating, "formats": "LRF"}, books
    for sql in ("DELETE FROM books_languages_link WHERE lang_code = :l", "DELETE FROM languages WHERE id = :l",
                "DELETE FROM books_ratings_link WHERE rating = :r", "DELETE FROM ratings WHERE id = :r",
                "DELETE FROM data WHERE format = 'LRF'"):
        s.execute(text(sql), {k: v for k, v in (("l", language), ("r", rating)) if f":{k}" in sql})
    s.commit()


def _open(page, book):
    page.locator(f'main a[href$="/book/{book}"]').first.click()
    page.wait_for_url(re.compile(rf"/book/{book}$"))


def _delete(page, edit=True):
    if edit:
        page.get_by_role("link", name="Edit book").click()
        page.wait_for_url(re.compile(r"/edit$"))
    page.get_by_role("button", name="Remove…").click()
    page.get_by_role("button", name=re.compile("^Delete (book|from CWA)")).click()
    page.get_by_role("button", name="Delete for good").click()
    page.wait_for_url(lambda u: "/book/" not in u)


def _shows(page, books, gone):
    page.locator(f'main a[href$="/book/{books[0]}"]').first.wait_for()
    for book in gone:
        assert page.locator(f'main a[href$="/book/{book}"]').count() == 0


@pytest.mark.parametrize("kind", LISTS)
def test_back_to_the_filtered_list(page, live_server, three, kind):
    ids, books, _ = three
    here = f"{live_server}/browse/{kind}/{ids[kind]}?sort=abc"
    page.goto(here)
    _open(page, books[0])
    _delete(page)  # from the edit page
    assert page.url == here
    _shows(page, books[1:], books[:1])

    _open(page, books[1])
    page.reload()  # the tab still knows
    _delete(page, edit=False)  # from the book's own page
    assert page.url == here
    _shows(page, books[2:], books[:2])

    # The last one takes the publisher (author, ...) with it.
    _open(page, books[2])
    _delete(page)
    assert page.url == f"{live_server}/browse/{kind}"
    page.get_by_role("heading", level=1).wait_for()


def test_back_to_the_search(page, live_server, three):
    _, books, name = three
    page.goto(f"{live_server}/search?q={name.replace(' ', '+')}")
    here = page.url
    _open(page, books[0])
    _delete(page)
    assert page.url == here
    _shows(page, books[1:], books[:1])


def test_a_shelf_and_the_way_through_another_book(page, live_server, three):
    from cps import ub
    _, books, name = three
    uid = ub.session.query(ub.User).filter(ub.User.name == "admin").one().id
    shelf = ub.Shelf(name=name, is_public=0, user_id=uid)
    shelf.books.extend(ub.BookShelf(book_id=b, order=i) for i, b in enumerate(books[:1], 1))
    ub.session.add(shelf)
    ub.session.commit()
    here = f"{live_server}/shelves/{shelf.id}"
    try:
        page.goto(here)
        _open(page, books[0])
        _open(page, books[1])  # the next in the series, from the book's page
        _delete(page)
        assert page.url == here
        page.locator(f'main a[href$="/book/{books[0]}"]').first.wait_for()
    finally:
        ub.session.delete(ub.session.get(ub.Shelf, shelf.id))
        ub.session.commit()


def test_a_book_opened_directly_leads_to_the_stacks(page, live_server, three):
    _, books, _ = three
    page.goto(f"{live_server}/book/{books[0]}")
    _delete(page)
    assert page.url == f"{live_server}/"


def test_deleting_every_book_of_a_publisher_from_its_list(page, live_server, three):
    ids, _, _ = three
    page.goto(f"{live_server}/browse/publishers/{ids['publishers']}")
    page.get_by_role("button", name="Select", exact=True).click()
    page.get_by_role("button", name=re.compile("^Select (all|page)")).first.click()
    page.get_by_role("region", name="Selected books").get_by_role("button", name="Remove…").click()
    page.get_by_role("button", name=re.compile("^Delete (books|from CWA)")).click()
    page.get_by_role("button", name="Delete for good").click()
    page.wait_for_url(f"{live_server}/browse/publishers")


def test_the_last_book_when_the_list_of_publishers_is_hidden(page, live_server, three):
    from cps import constants, ub
    ids, books, _ = three
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    uid, before = admin.id, admin.sidebar_view
    admin.sidebar_view = before & ~constants.SIDEBAR_PUBLISHER
    ub.session.commit()
    here = f"{live_server}/browse/publishers/{ids['publishers']}"
    try:
        page.goto(here)
        for book in books[:2]:
            _open(page, book)
            _delete(page)
            assert page.url == here
        _open(page, books[2])
        _delete(page)
        assert page.url == f"{live_server}/"
        assert page.get_by_text("Not on the shelf").count() == 0
    finally:
        ub.session.expire_all()
        ub.session.get(ub.User, uid).sidebar_view = before
        ub.session.commit()


@pytest.mark.parametrize("kind", ["languages", "ratings", "formats"])
def test_languages_ratings_and_formats(page, live_server, three_more, kind):
    ids, books = three_more
    here = f"{live_server}/browse/{kind}/{ids[kind]}"
    page.goto(here)
    for i in range(2):
        _open(page, books[i])
        _delete(page)
        assert page.url == here
        _shows(page, books[i + 1:], books[:i + 1])
    _open(page, books[2])
    _delete(page)
    assert page.url == f"{live_server}/browse/{kind}"


def test_the_last_book_of_the_last_page(page, live_server, three, monkeypatch):
    from cps import config
    monkeypatch.setattr(config, "config_books_per_page", 2)
    ids, books, _ = three
    here = f"{live_server}/browse/publishers/{ids['publishers']}"
    page.goto(f"{here}?sort=abc&page=2")
    _open(page, books[2])
    _delete(page)
    page.wait_for_url(f"{here}?sort=abc")
    _shows(page, books[:2], books[2:])


def test_a_shelf_deleted_meanwhile(page, live_server, three):
    from cps import ub
    _, books, name = three
    uid = ub.session.query(ub.User).filter(ub.User.name == "admin").one().id
    shelf = ub.Shelf(name=name, is_public=0, user_id=uid)
    shelf.books.append(ub.BookShelf(book_id=books[0], order=1))
    ub.session.add(shelf)
    ub.session.commit()
    page.goto(f"{live_server}/shelves/{shelf.id}")
    _open(page, books[0])
    ub.session.delete(ub.session.get(ub.Shelf, shelf.id))
    ub.session.commit()
    _delete(page)
    page.wait_for_url(f"{live_server}/")
    page.locator('main a[href*="/book/"]').first.wait_for()


def _select_all(page):
    page.get_by_role("button", name="Select", exact=True).click()
    page.get_by_role("button", name=re.compile("^Select (all|page)")).first.click()
    return page.get_by_role("region", name="Selected books")


def test_deleting_while_editing_one_by_one(page, live_server, three):
    ids, books, _ = three
    here = f"{live_server}/browse/publishers/{ids['publishers']}"

    def remove():
        at = page.url
        page.get_by_role("button", name="Remove…").click()
        page.get_by_role("button", name=re.compile("^Delete (book|from CWA)")).click()
        page.get_by_role("button", name="Delete for good").click()
        page.wait_for_url(lambda u: u != at)

    page.goto(here)
    bar = _select_all(page)
    bar.get_by_role("button", name="Edit", exact=True).click()
    bar.get_by_role("button", name="Edit one by one").click()
    page.wait_for_url(re.compile(r"/edit$"))
    for _ in books:
        page.wait_for_url(re.compile(r"/edit$"))
        remove()
    page.wait_for_url(f"{live_server}/browse/publishers")


def test_taking_a_tag_off_every_book_on_its_page(page, live_server, three):
    ids, books, name = three
    page.goto(f"{live_server}/browse/tags/{ids['tags']}")
    bar = _select_all(page)
    bar.get_by_role("button", name="Edit", exact=True).click()
    bar.get_by_role("button", name=re.compile(r"^Edit all 3 books")).click()
    dialog = page.get_by_role("dialog", name="Change these books together")
    dialog.get_by_role("heading").first.click()  # closes the suggestions that lie over the tags
    dialog.get_by_role("button", name=re.compile("^" + name)).click()
    dialog.get_by_role("button", name="Apply to 3 books").click()
    page.wait_for_url(f"{live_server}/browse/tags")
    page.wait_for_load_state("networkidle")
