# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Kobo sync metadata from custom columns (#1374 page/word counts and ISBN, #1375 subtitle)."""

import pytest
from sqlalchemy import text

from test_merged_delete_cleanup import _add_book, _session

pytestmark = pytest.mark.unit


@pytest.fixture
def kobo_config(api_app):
    from cps import config
    keys = ("config_kobo_pages_cc", "config_kobo_words_cc", "config_kobo_subtitle_cc",
            "config_kobo_subtitle_prefix", "config_kobo_subtitle_suffix")
    saved = {k: getattr(config, k) for k in keys}
    yield config
    for k, v in saved.items():
        setattr(config, k, v)


def _metadata(api_app, book_id):
    from cps import calibre_db, db, kobo
    s = _session()
    s.expire_all()
    book = s.query(db.Books).filter(db.Books.id == book_id).one()
    with api_app.test_request_context("/kobo/x/v1/library/sync"):
        return kobo.get_metadata(book)


def _drop(book_id):
    s = _session()
    for sql in ("DELETE FROM custom_column_3 WHERE book = :b", "DELETE FROM custom_column_4 WHERE book = :b",
                "DELETE FROM custom_column_5 WHERE book = :b", "DELETE FROM identifiers WHERE book = :b",
                "DELETE FROM books WHERE id = :b"):
        s.execute(text(sql), {"b": book_id})
    s.commit()


class TestKoboCustomColumnMetadata:
    def test_pages_words_isbn_and_subtitle_reach_the_kobo(self, api_app, kobo_config):
        book_id = _add_book("Kobo Columns", pages=412)
        s = _session()
        s.execute(text("INSERT INTO custom_column_4 (book, value) VALUES (:b, 98000)"), {"b": book_id})
        s.execute(text("INSERT INTO custom_column_5 (book, value) VALUES (:b, 'A Novel')"), {"b": book_id})
        s.execute(text("INSERT INTO identifiers (book, type, val) VALUES (:b, 'isbn', '9780000000001')"),
                  {"b": book_id})
        s.commit()
        kobo_config.config_kobo_pages_cc = 3
        kobo_config.config_kobo_words_cc = 4
        kobo_config.config_kobo_subtitle_cc = 5
        kobo_config.config_kobo_subtitle_prefix = "("
        kobo_config.config_kobo_subtitle_suffix = ")"
        try:
            meta = _metadata(api_app, book_id)
            assert meta["StorePages"] == 412
            assert meta["ISBN"] == "9780000000001"
            assert meta["Subtitle"] == "( A Novel )"
            assert meta["StoreWordCount"] == 98000
        finally:
            _drop(book_id)

    def test_book_without_values_still_syncs(self, api_app, kobo_config):
        book_id = _add_book("Kobo Empty")
        kobo_config.config_kobo_pages_cc = 3
        kobo_config.config_kobo_words_cc = 4
        kobo_config.config_kobo_subtitle_cc = 5
        try:
            meta = _metadata(api_app, book_id)
            assert meta["StorePages"] is None and meta["StoreWordCount"] is None
            assert meta["ISBN"] is None
            assert meta["Subtitle"] == ""
        finally:
            _drop(book_id)

    def test_columns_off_by_default(self, api_app, kobo_config):
        book_id = _add_book("Kobo Off", pages=10)
        kobo_config.config_kobo_pages_cc = 0
        kobo_config.config_kobo_words_cc = 0
        kobo_config.config_kobo_subtitle_cc = 0
        try:
            meta = _metadata(api_app, book_id)
            assert meta["StorePages"] is None
            assert meta["Subtitle"] == ""
        finally:
            _drop(book_id)

    def test_deleted_column_in_settings_does_not_break_sync(self, api_app, kobo_config):
        """A column removed in calibre leaves its id in the settings; sync must carry on."""
        book_id = _add_book("Kobo Stale")
        kobo_config.config_kobo_pages_cc = 77
        kobo_config.config_kobo_words_cc = 78
        kobo_config.config_kobo_subtitle_cc = 79
        try:
            meta = _metadata(api_app, book_id)
            assert meta["StorePages"] is None
            assert meta["Subtitle"] == ""
        finally:
            _drop(book_id)
