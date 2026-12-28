# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Deleting a book must only drop values no other book still uses.

#1669: text and enumeration custom column values are shared rows in calibre; deleting one
book used to delete the shared row and blank the column on every other book.
#1665: remove_objects asks the database whether a tag, series, publisher or language is
still linked instead of loading every linked book.
"""

import pytest
from sqlalchemy import text

from conftest import login

pytestmark = pytest.mark.unit

_NEXT_ID = [900]


def _session():
    from cps import calibre_db
    return calibre_db.session


def _add_book(title, series_index=1.0, pubdate="2001-05-01 00:00:00+00:00", tag=None, series=None, publisher=None, genre=None, mood=None, pages=None, notes=None):
    """Insert a bare book (no files) through the app's own connection, so calibre's
    triggers find title_sort() and uuid4()."""
    _NEXT_ID[0] += 1
    book_id = _NEXT_ID[0]
    s = _session()
    s.execute(text("INSERT INTO books (id, title, author_sort, timestamp, pubdate, series_index, path, has_cover, "
                   "last_modified) VALUES (:id, :t, 'Test Author', '2026-03-01 10:00:00+00:00', "
                   ":pub, :si, :p, 0, '2026-03-01 10:00:00+00:00')"),
              {"id": book_id, "t": title, "p": "Test Author/{} ({})".format(title, book_id),
               "pub": pubdate, "si": series_index})

    def linked(table, link_table, link_col, name, value_col="name"):
        row = s.execute(text(f"SELECT id FROM {table} WHERE {value_col} = :n"), {"n": name}).first()
        if row:
            vid = row[0]
        elif value_col == "name" and table != "tags":
            vid = s.execute(text(f"INSERT INTO {table} (name, sort) VALUES (:n, :n)"), {"n": name}).lastrowid
        else:
            vid = s.execute(text(f"INSERT INTO {table} ({value_col}) VALUES (:n)"), {"n": name}).lastrowid
        s.execute(text(f"INSERT INTO {link_table} (book, {link_col}) VALUES (:b, :v)"), {"b": book_id, "v": vid})

    if tag:
        linked("tags", "books_tags_link", "tag", tag)
    if series:
        linked("series", "books_series_link", "series", series)
    if publisher:
        linked("publishers", "books_publishers_link", "publisher", publisher)
    if genre:
        linked("custom_column_1", "books_custom_column_1_link", "value", genre, value_col="value")
    if mood:
        linked("custom_column_2", "books_custom_column_2_link", "value", mood, value_col="value")
    if pages is not None:
        s.execute(text("INSERT INTO custom_column_3 (book, value) VALUES (:b, :v)"), {"b": book_id, "v": pages})
    if notes is not None:
        s.execute(text("INSERT INTO custom_column_5 (book, value) VALUES (:b, :v)"), {"b": book_id, "v": notes})
    s.commit()
    return book_id


def _scalar(sql, **params):
    s = _session()
    s.expire_all()
    return s.execute(text(sql), params).scalar()


def _delete(client, book_id):
    resp = client.delete("/api/v1/books/{}".format(book_id))
    assert resp.status_code == 204, resp.get_data(as_text=True)


@pytest.fixture
def admin(client):
    login(client, "admin")
    return client


class TestSharedCustomColumnValues:
    def test_deleting_one_book_keeps_the_shared_text_value_for_the_other(self, admin):
        keep = _add_book("Keeper", genre="Grimdark", mood="Bleak")
        gone = _add_book("Goner", genre="Grimdark", mood="Bleak")

        _delete(admin, gone)

        assert _scalar("SELECT count(*) FROM custom_column_1 WHERE value = 'Grimdark'") == 1
        assert _scalar("SELECT count(*) FROM custom_column_2 WHERE value = 'Bleak'") == 1
        body = admin.get("/api/v1/books/{}".format(keep)).get_json()
        values = {c["label"]: [v["value"] for v in c["values"]] for c in body["custom_columns"]}
        assert values == {"genre": ["Grimdark"], "mood": ["Bleak"]}

        _delete(admin, keep)
        # Last book gone: the value row is now an orphan and must go too.
        assert _scalar("SELECT count(*) FROM custom_column_1 WHERE value = 'Grimdark'") == 0
        assert _scalar("SELECT count(*) FROM custom_column_2 WHERE value = 'Bleak'") == 0
        assert _scalar("SELECT count(*) FROM books_custom_column_1_link WHERE book IN (:a, :b)",
                       a=keep, b=gone) == 0

    def test_per_book_values_are_deleted_with_the_book(self, admin):
        keep = _add_book("Neighbour", pages=111, notes="<p>stays</p>")
        gone = _add_book("Paged", pages=222, notes="<p>goes</p>")

        _delete(admin, gone)

        assert _scalar("SELECT count(*) FROM custom_column_3 WHERE book = :b", b=gone) == 0
        assert _scalar("SELECT count(*) FROM custom_column_5 WHERE book = :b", b=gone) == 0
        assert _scalar("SELECT value FROM custom_column_3 WHERE book = :b", b=keep) == 111
        _delete(admin, keep)


class TestSharedCategories:
    def test_shared_tag_series_and_publisher_survive_until_last_book(self, admin):
        keep = _add_book("Shared One", tag="Delete Test Tag", series="Delete Test Series",
                         publisher="Delete Test House")
        gone = _add_book("Shared Two", tag="Delete Test Tag", series="Delete Test Series",
                         publisher="Delete Test House")

        _delete(admin, gone)
        for table in ("tags", "series", "publishers"):
            assert _scalar(f"SELECT count(*) FROM {table} WHERE name LIKE 'Delete Test %'") == 1, table
        body = admin.get("/api/v1/books/{}".format(keep)).get_json()
        assert [t["name"] for t in body["tags"]] == ["Delete Test Tag"]
        assert body["series"]["name"] == "Delete Test Series"

        _delete(admin, keep)
        for table in ("tags", "series", "publishers"):
            assert _scalar(f"SELECT count(*) FROM {table} WHERE name LIKE 'Delete Test %'") == 0, table

    def test_removing_a_shared_tag_in_an_edit_keeps_it_for_other_books(self, admin):
        keep = _add_book("Edit Keep", tag="Edit Test Tag")
        edited = _add_book("Edit Me", tag="Edit Test Tag")

        resp = admin.patch("/api/v1/books/{}".format(edited), json={"tags": []})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert _scalar("SELECT count(*) FROM tags WHERE name = 'Edit Test Tag'") == 1

        resp = admin.patch("/api/v1/books/{}".format(keep), json={"tags": []})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert _scalar("SELECT count(*) FROM tags WHERE name = 'Edit Test Tag'") == 0
        _delete(admin, keep)
        _delete(admin, edited)
