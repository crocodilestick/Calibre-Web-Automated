# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Routes that hand out a book's content by id or uuid respect the user's restrictions.

"reader" has the denied tag "Private", so Secret Diary (5) is hidden from them; Emma (3) is not.
"""

import os
import zipfile
from datetime import datetime, timedelta

import pytest

from conftest import user_id

pytestmark = pytest.mark.unit

HIDDEN, VISIBLE = 5, 3
TOKEN = "restricted-kobo-token"


def _book(book_id):
    from cps import calibre_db
    return calibre_db.get_book(book_id)


@pytest.fixture
def files(api_app):
    """A real EPUB and cover on disk for both books."""
    from cps import calibre_db, config
    made = []
    for book_id in (HIDDEN, VISIBLE):
        book = _book(book_id)
        folder = os.path.join(config.get_book_path(), book.path)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{book.title}.epub")
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("META-INF/container.xml", "<container/>")
        made.append(path)
        with open(os.path.join(folder, "cover.jpg"), "wb") as f:
            f.write(b"cover")
        made.append(f.name)
        book.has_cover = 1
    calibre_db.session.commit()
    yield
    calibre_db.session.rollback()
    for book_id in (HIDDEN, VISIBLE):
        _book(book_id).has_cover = 0
    calibre_db.session.commit()
    for path in made:
        os.remove(path)


def test_show_refuses_a_hidden_book(reader_client, files):
    hidden = reader_client.get(f"/show/{HIDDEN}/epub/book.epub")
    assert not hidden.data.startswith(b"PK")
    # Same answer as for a book that does not exist, so ids can't be probed either.
    missing = reader_client.get("/show/9999/epub/book.epub")
    assert (hidden.status_code, hidden.data) == (missing.status_code, missing.data)


def test_show_still_serves_visible_books(reader_client, files):
    assert reader_client.get(f"/show/{VISIBLE}/epub/book.epub").data.startswith(b"PK")


def test_show_still_serves_admins(admin_client, files):
    assert admin_client.get(f"/show/{HIDDEN}/epub/book.epub").data.startswith(b"PK")


def test_show_still_serves_an_archived_book(reader_client, files):
    from cps import ub
    row = ub.ArchivedBook(user_id=user_id(ub, "reader"), book_id=VISIBLE)
    row.is_archived = True
    ub.session.add(row)
    ub.session.commit()
    try:
        assert reader_client.get(f"/show/{VISIBLE}/epub/book.epub").data.startswith(b"PK")
    finally:
        ub.session.delete(row)
        ub.session.commit()


@pytest.fixture
def outbox(api_app, monkeypatch):
    """Mail set up, and the ids of the books that would have been sent."""
    from cps import config, ub, web
    sent = []

    def fake_send(book_id, *_args, **_kwargs):
        sent.append(book_id)

    monkeypatch.setattr(web, "send_mail", fake_send)
    monkeypatch.setattr(type(config), "get_mail_server_configured", lambda self: True)
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    saved, reader.kindle_mail = reader.kindle_mail, "reader@example.com"
    ub.session.commit()
    yield sent
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    reader.kindle_mail = saved
    ub.session.query(ub.Downloads).filter(ub.Downloads.user_id == reader.id).delete()
    ub.session.commit()


@pytest.fixture
def kobo_token(api_app):
    from cps import config, ub
    if "kobo" not in api_app.blueprints:
        pytest.skip("Kobo blueprint not available")
    saved = (config.config_kobo_sync, config.config_kobo_proxy)
    config.config_kobo_sync, config.config_kobo_proxy = True, False
    token = ub.RemoteAuthToken()
    token.auth_token, token.token_type = TOKEN, 1
    token.user_id = user_id(ub, "reader")
    token.expiration = datetime.now() + timedelta(days=1)
    ub.session.add(token)
    ub.session.commit()
    yield
    ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.auth_token == TOKEN).delete()
    ub.session.commit()
    config.config_kobo_sync, config.config_kobo_proxy = saved


def test_kobo_metadata_and_cover_refuse_a_hidden_book(client, files, kobo_token):
    visible, hidden = _book(VISIBLE).uuid, _book(HIDDEN).uuid
    assert b"Emma" in client.get(f"/kobo/{TOKEN}/v1/library/{visible}/metadata").data
    assert b"Secret Diary" not in client.get(f"/kobo/{TOKEN}/v1/library/{hidden}/metadata").data
    assert client.get(f"/kobo/{TOKEN}/{visible}/300/400/false/image.jpg").status_code == 200
    assert client.get(f"/kobo/{TOKEN}/{hidden}/300/400/false/image.jpg").status_code == 404
