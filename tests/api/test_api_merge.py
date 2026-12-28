# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/books/merge and /books/merge/preview, on books created for each test."""

import os
from datetime import datetime, timezone

import pytest

from conftest import login, _add_user

PREVIEW = "/api/v1/books/merge/preview"
MERGE = "/api/v1/books/merge"
AUTHOR = "Merge Author"


@pytest.fixture(scope="module")
def merge_users(api_app):
    from cps import constants, ub
    roles = {
        "merger": constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_EDIT | constants.ROLE_DELETE_BOOKS,
        "editonly": constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_EDIT,
    }
    for name, role in roles.items():
        if not ub.session.query(ub.User).filter(ub.User.name == name).first():
            _add_user(ub, name, denied_tags="Private", role=role)
    return roles


@pytest.fixture
def make_book(api_app):
    """make_book(title, formats) -> id of a disposable book with real files on disk."""
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    created = []

    def make(title, formats, tags=()):
        session = calibre_db.session
        now = datetime.now(timezone.utc)
        book = db.Books(title, title, AUTHOR, now, datetime(2000, 1, 1), 1.0, now,
                        "placeholder/placeholder", None, [], [])
        session.add(book)
        session.flush()
        book.path = "{}/{} ({})".format(AUTHOR, title, book.id)
        author = session.query(db.Authors).filter(db.Authors.name == AUTHOR).first() or db.Authors(AUTHOR, AUTHOR)
        book.authors.append(author)
        book.languages.append(session.query(db.Languages).filter(db.Languages.lang_code == "eng").one())
        for tag in tags:
            book.tags.append(session.query(db.Tags).filter(db.Tags.name == tag).one())
        for fmt in formats:
            session.add(db.Data(book.id, fmt, 10, title))
        session.commit()
        folder = os.path.join(config.get_book_path(), book.path)
        os.makedirs(folder, exist_ok=True)
        for fmt in formats:
            with open(os.path.join(folder, "{}.{}".format(title, fmt.lower())), "wb") as f:
                f.write(fmt.encode() * 4)
        created.append(book.id)
        return book.id

    yield make
    cleanup = api_app.test_client()
    login(cleanup, "admin")
    for book_id in created:
        if calibre_db.session.query(db.Books).filter(db.Books.id == book_id).first():
            assert cleanup.delete("/api/v1/books/{}".format(book_id)).status_code == 204


@pytest.mark.unit
class TestValidation:
    def test_unauthenticated(self, client):
        assert client.post(PREVIEW, json={"target_id": 1, "source_ids": [2]}).status_code == 401
        assert client.post(MERGE, json={"target_id": 1, "source_ids": [2]}).status_code == 401

    def test_reader_forbidden(self, reader_client):
        assert reader_client.post(PREVIEW, json={"target_id": 1, "source_ids": [2]}).status_code == 403

    def test_edit_without_delete_forbidden(self, client, merge_users):
        login(client, "editonly")
        resp = client.post(MERGE, json={"target_id": 1, "source_ids": [2]})
        assert resp.status_code == 403

    @pytest.mark.parametrize("body,code", [
        ({"source_ids": [2]}, "invalid_target_id"),
        ({"target_id": True, "source_ids": [2]}, "invalid_target_id"),
        ({"target_id": 1, "source_ids": []}, "invalid_source_ids"),
        ({"target_id": 1}, "invalid_source_ids"),
        ({"target_id": 1, "source_ids": ["2"]}, "invalid_source_ids"),
        ({"target_id": 1, "source_ids": [2, 1]}, "invalid_source_ids"),
    ])
    def test_bad_bodies(self, admin_client, body, code):
        for url in (PREVIEW, MERGE):
            resp = admin_client.post(url, json=body)
            assert resp.status_code == 400
            assert resp.get_json()["error"]["code"] == code

    def test_not_json(self, admin_client):
        assert admin_client.post(MERGE, data="x").status_code == 400

    def test_hidden_or_missing_books(self, client, merge_users):
        login(client, "merger")
        # Book 5 is tagged "Private", which this user may not see.
        for body in ({"target_id": 5, "source_ids": [1]}, {"target_id": 1, "source_ids": [5]},
                     {"target_id": 1, "source_ids": [99999]}):
            resp = client.post(PREVIEW, json=body)
            assert resp.status_code == 404
            assert client.post(MERGE, json=body).status_code == 404
        # Nothing was touched.
        from cps import calibre_db, db
        assert calibre_db.session.query(db.Books).filter(db.Books.id.in_([1, 5])).count() == 2


@pytest.mark.unit
class TestMerge:
    def test_preview(self, admin_client, make_book):
        target = make_book("Merge Target", ["EPUB"])
        a = make_book("Merge Source A", ["EPUB", "PDF"])
        b = make_book("Merge Source B", ["PDF", "MOBI"])
        resp = admin_client.post(PREVIEW, json={"target_id": target, "source_ids": [a, b]})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["target"]["id"] == target
        assert [s["id"] for s in body["sources"]] == [a, b]
        assert [(g["format"], g["from_id"]) for g in body["formats_gained"]] == [("PDF", a), ("MOBI", b)]
        assert sorted((s["format"], s["from_id"]) for s in body["formats_skipped"]) == [("EPUB", a), ("PDF", b)]
        assert body["resulting_formats"] == ["EPUB", "PDF", "MOBI"]
        assert body["deleted"] == [{"id": a, "title": "Merge Source A"}, {"id": b, "title": "Merge Source B"}]
        # A preview changes nothing.
        assert admin_client.get("/api/v1/books/{}".format(a)).status_code == 200

    def test_merge(self, client, merge_users, make_book):
        from cps import calibre_db, config, db
        target = make_book("Merge Keep", ["EPUB"])
        a = make_book("Merge Gone A", ["EPUB", "PDF"])
        b = make_book("Merge Gone B", ["MOBI"])
        login(client, "merger")
        resp = client.post(MERGE, json={"target_id": target, "source_ids": [a, b]})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body == {"target_id": target, "formats_added": ["PDF", "MOBI"], "deleted": [a, b], "failed": []}

        assert client.get("/api/v1/books/{}".format(a)).status_code == 404
        assert client.get("/api/v1/books/{}".format(b)).status_code == 404
        detail = client.get("/api/v1/books/{}".format(target)).get_json()
        assert sorted(f["format"] if isinstance(f, dict) else f for f in detail["formats"]) == ["EPUB", "MOBI", "PDF"]

        book = calibre_db.session.query(db.Books).filter(db.Books.id == target).one()
        folder = os.path.join(config.get_book_path(), book.path)
        name = "Merge Keep - Merge Author"
        with open(os.path.join(folder, name + ".pdf"), "rb") as f:
            assert f.read() == b"PDF" * 4
        assert os.path.exists(os.path.join(folder, name + ".mobi"))
        assert {d.name for d in book.data if d.format in ("PDF", "MOBI")} == {name}

    def test_missing_source_file_keeps_source(self, admin_client, make_book):
        from cps import calibre_db, config, db
        target = make_book("Merge Keep Two", ["EPUB"])
        broken = make_book("Merge Broken", ["PDF"])
        book = calibre_db.session.query(db.Books).filter(db.Books.id == broken).one()
        os.remove(os.path.join(config.get_book_path(), book.path, "Merge Broken.pdf"))
        resp = admin_client.post(MERGE, json={"target_id": target, "source_ids": [broken]})
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["deleted"] == [] and body["formats_added"] == []
        assert body["failed"][0]["id"] == broken and body["failed"][0]["code"] == "copy_failed"
        assert admin_client.get("/api/v1/books/{}".format(broken)).status_code == 200
        detail = admin_client.get("/api/v1/books/{}".format(target)).get_json()
        assert [f["format"] if isinstance(f, dict) else f for f in detail["formats"]] == ["EPUB"]
