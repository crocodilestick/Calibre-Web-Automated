# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1 book editing, cover, deletion and upload."""

import io
import json
import os
from datetime import datetime, timezone

import pytest

from conftest import login, _add_user

SCRATCH_TITLE = "Scratch Book"
SCRATCH_AUTHOR = "Test Author"


@pytest.fixture(scope="module")
def editor(api_app):
    """A user with edit, delete and upload rights who must not see "Private" books."""
    from cps import constants, ub
    if not ub.session.query(ub.User).filter(ub.User.name == "curator").first():
        _add_user(ub, "curator", denied_tags="Private",
                  role=constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_EDIT
                  | constants.ROLE_DELETE_BOOKS | constants.ROLE_UPLOAD)
    return "curator"


@pytest.fixture
def scratch_book(api_app):
    """A disposable book with EPUB and PDF files on disk; removed again afterwards."""
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    session = calibre_db.session
    now = datetime.now(timezone.utc)
    book = db.Books(SCRATCH_TITLE, SCRATCH_TITLE, "Author, Test", now, datetime(2000, 1, 1), 1.0, now,
                    "placeholder/placeholder", None, [], [])
    session.add(book)
    session.flush()
    book.path = "{}/{} ({})".format(SCRATCH_AUTHOR, SCRATCH_TITLE, book.id)
    author = session.query(db.Authors).filter(db.Authors.name == SCRATCH_AUTHOR).first() \
        or db.Authors(SCRATCH_AUTHOR, "Author, Test")
    book.authors.append(author)
    book.languages.append(session.query(db.Languages).filter(db.Languages.lang_code == "eng").one())
    for fmt in ("EPUB", "PDF"):
        session.add(db.Data(book.id, fmt, 10, SCRATCH_TITLE))
    session.commit()
    book_id = book.id
    folder = os.path.join(config.get_book_path(), book.path)
    os.makedirs(folder, exist_ok=True)
    for ext in ("epub", "pdf"):
        with open(os.path.join(folder, "{}.{}".format(SCRATCH_TITLE, ext)), "wb") as f:
            f.write(b"x" * 10)
    yield book_id
    if calibre_db.session.query(db.Books).filter(db.Books.id == book_id).first():
        cleanup = api_app.test_client()
        login(cleanup, "admin")
        assert cleanup.delete("/api/v1/books/{}".format(book_id)).status_code == 204


def _spy_change_logs(monkeypatch):
    """Book ids that a metadata change log was written for, or failed to be."""
    from cps import editbooks
    created = []
    real_debug, real_error = editbooks.log.debug, editbooks.log.error_or_exception

    def note(msg):
        for prefix in ("Created metadata change log for book ", "Failed to write metadata change log for book "):
            if isinstance(msg, str) and msg.startswith(prefix):
                created.append(int(msg[len(prefix):].split()[0].rstrip(":")))

    def debug(msg, *args, **kwargs):
        note(msg)
        return real_debug(msg, *args, **kwargs)

    def error(msg, *args, **kwargs):
        note(msg)
        return real_error(msg, *args, **kwargs)

    monkeypatch.setattr(editbooks.log, "debug", debug)
    monkeypatch.setattr(editbooks.log, "error_or_exception", error)
    return created


@pytest.mark.unit
class TestEditBook:
    def test_round_trip(self, admin_client, scratch_book):
        url = "/api/v1/books/{}".format(scratch_book)
        resp = admin_client.patch(url, json={
            "title": "Renamed Scratch", "authors": ["Ann Writer", "Bob Writer"], "tags": ["Alpha", "Beta"],
            "series": "Scratch Saga", "series_index": 3, "publisher": "Test House", "rating": 6,
            "pubdate": "1999-12-31", "languages": ["deu"], "identifiers": {"isbn": "123"},
            "description": "<p>Hi</p><script>alert(1)</script>"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["title"] == "Renamed Scratch"

        detail = admin_client.get(url).get_json()
        assert detail["title"] == "Renamed Scratch"
        assert [a["name"] for a in detail["authors"]] == ["Ann Writer", "Bob Writer"]
        assert sorted(t["name"] for t in detail["tags"]) == ["Alpha", "Beta"]
        assert detail["series"]["name"] == "Scratch Saga"
        assert detail["series_index"] == 3
        assert detail["rating"] == 6
        assert [i["val"] for i in detail["identifiers"] if i["type"] == "isbn"] == ["123"]
        assert "<script" not in str(detail)

        from cps import calibre_db, config, db
        book = calibre_db.session.query(db.Books).filter(db.Books.id == scratch_book).one()
        assert book.path == "Ann Writer/Renamed Scratch ({})".format(scratch_book)
        assert os.path.isdir(os.path.join(config.get_book_path(), book.path))
        assert book.publishers[0].name == "Test House"
        assert [lang.lang_code for lang in book.languages] == ["deu"]
        assert book.pubdate.strftime("%Y-%m-%d") == "1999-12-31"

        # Partial update leaves the other fields alone; clearing works.
        resp = admin_client.patch(url, json={"tags": [], "rating": None})
        assert resp.status_code == 200
        detail = admin_client.get(url).get_json()
        assert detail["tags"] == [] and detail["rating"] is None
        assert detail["title"] == "Renamed Scratch"

    def test_same_values_write_no_change_log(self, admin_client, scratch_book, monkeypatch):
        """Resending a book's own values changes nothing, so no change log (#1795 port)."""
        created = _spy_change_logs(monkeypatch)
        before = admin_client.get("/api/v1/books/{}".format(scratch_book)).get_json()
        resp = admin_client.patch("/api/v1/books/{}".format(scratch_book), json={"title": before["title"]})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert created == []
        resp = admin_client.patch("/api/v1/books/{}".format(scratch_book), json={"title": before["title"] + " 2"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert created == [scratch_book]

    def test_change_log_goes_where_the_worker_looks(self, admin_client, scratch_book, monkeypatch, tmp_path):
        """Outside the image too, and with the folder not there yet."""
        monkeypatch.setenv("CWA_STATE_DIR", str(tmp_path / "state"))
        resp = admin_client.patch("/api/v1/books/{}".format(scratch_book), json={"title": "Logged Scratch"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        logs = list((tmp_path / "state" / "metadata_change_logs").glob("*-{}.json".format(scratch_book)))
        assert len(logs) == 1
        assert json.loads(logs[0].read_text(encoding="utf-8"))["title"] == "Logged Scratch"

    def test_sort_fields(self, admin_client, scratch_book):
        """#1168: title_sort and author_sort set as given, alone or after a title change."""
        from cps import calibre_db, db
        url = "/api/v1/books/{}".format(scratch_book)
        resp = admin_client.patch(url, json={"title_sort": "Scratch Book, The", "author_sort": "Writer, Test"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        detail = admin_client.get(url).get_json()
        assert detail["title_sort"] == "Scratch Book, The"
        assert detail["author_sort"] == "Writer, Test"
        book = calibre_db.session.query(db.Books).filter(db.Books.id == scratch_book).one()
        assert (book.sort, book.author_sort) == ("Scratch Book, The", "Writer, Test")
        # A title change would recompute the sort; the given one wins.
        resp = admin_client.patch(url, json={"title": "The Other Book", "title_sort": "Other Book, The"})
        assert resp.status_code == 200
        detail = admin_client.get(url).get_json()
        assert detail["title"] == "The Other Book" and detail["title_sort"] == "Other Book, The"
        # Unchanged sort: no edit, still 200.
        assert admin_client.patch(url, json={"title_sort": "Other Book, The"}).status_code == 200
        for bad in ("", "   ", 5, None):
            resp = admin_client.patch(url, json={"title_sort": bad})
            assert resp.status_code == 400 and resp.get_json()["error"]["field"] == "title_sort"

    @pytest.mark.parametrize("body, field", [
        ({"rating": 11}, "rating"),
        ({"pubdate": "31.12.1999"}, "pubdate"),
        ({"authors": []}, "authors"),
        ({"tags": "notalist"}, "tags"),
        ({"languages": ["xx-nope"]}, "languages"),
        ({"uuid": "x"}, "uuid"),
        ({"custom_columns": {"999": "x"}}, "custom_columns.999"),
    ])
    def test_invalid_field(self, admin_client, body, field):
        resp = admin_client.patch("/api/v1/books/1", json=body)
        assert resp.status_code == 400
        assert resp.get_json()["error"]["field"] == field
        assert admin_client.get("/api/v1/books/1").get_json()["title"] == "Dune"

    def test_not_json(self, admin_client):
        resp = admin_client.patch("/api/v1/books/1", data="title=x")
        assert resp.status_code == 400

    def test_reader_forbidden(self, reader_client):
        resp = reader_client.patch("/api/v1/books/1", json={"title": "Nope"})
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "forbidden"

    def test_hidden_book_not_found(self, client, editor):
        login(client, editor)
        assert client.patch("/api/v1/books/5", json={"title": "Nope"}).status_code == 404
        assert client.delete("/api/v1/books/5").status_code == 404
        assert client.patch("/api/v1/books/999", json={"title": "Nope"}).status_code == 404

    def test_unauthenticated(self, client):
        assert client.patch("/api/v1/books/1", json={"title": "Nope"}).status_code == 401
        assert client.delete("/api/v1/books/1").status_code == 401
        assert client.post("/api/v1/upload").status_code == 401

    def test_csrf_enforced(self, admin_client, csrf_enabled):
        resp = admin_client.patch("/api/v1/books/1", json={"title": "Nope"})
        assert resp.status_code == 400
        token = admin_client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
        resp = admin_client.patch("/api/v1/books/1", json={"title": "Dune"}, headers={"X-CSRFToken": token})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["title"] == "Dune"


def _jpeg():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (60, 90), "red").save(out, "JPEG")
    return out.getvalue()


@pytest.mark.unit
class TestCover:
    def test_a_missing_cover_is_a_404(self, admin_client, scratch_book):
        """So the web app draws its own cover: it got a stock picture with status 200 before."""
        from cps import calibre_db, db
        assert admin_client.get("/cover/{}/sm".format(scratch_book)).status_code == 404
        book = calibre_db.session.query(db.Books).filter(db.Books.id == scratch_book).one()
        book.has_cover = 1      # in the library, but cover.jpg is gone
        calibre_db.session.commit()
        for size in ("sm", "og"):
            assert admin_client.get("/cover/{}/{}".format(scratch_book, size)).status_code == 404

    def test_upload_jpeg(self, admin_client, scratch_book):
        from cps import calibre_db, config, db
        data = {"cover": (io.BytesIO(_jpeg()), "cover.jpg", "image/jpeg")}
        resp = admin_client.post("/api/v1/books/{}/cover".format(scratch_book), data=data,
                                 content_type="multipart/form-data")
        assert resp.status_code == 200, resp.get_data(as_text=True)
        book = calibre_db.session.query(db.Books).filter(db.Books.id == scratch_book).one()
        assert book.has_cover
        assert os.path.isfile(os.path.join(config.get_book_path(), book.path, "cover.jpg"))

    def test_drawn_cover_is_only_a_picture(self, admin_client, scratch_book):
        """What "Generate cover" shows: the form's title, saved or not, and nothing is stored."""
        from cps import calibre_db, db
        url = "/api/v1/books/{}/cover/drawn".format(scratch_book)
        saved, typed = admin_client.get(url), admin_client.get(url, query_string={"title": "Another", "author": "B"})
        assert saved.status_code == typed.status_code == 200 and saved.mimetype == "image/jpeg"
        assert saved.data[:3] == b"\xff\xd8\xff" and saved.data != typed.data
        assert not calibre_db.session.query(db.Books).filter(db.Books.id == scratch_book).one().has_cover
        shades = {admin_client.get(url, query_string={"color": i}).data for i in range(10)}
        assert len(shades) == 10 and saved.data in shades       # the book's own colour is one of them
        for wrong in ("10", "-1", "red", ""):
            assert admin_client.get(url, query_string={"color": wrong}).status_code == 400
        resp = admin_client.get(url, query_string={"title": "ᚠᚢᚦ"})
        assert resp.status_code == 422 and resp.get_json()["error"]["code"] == "no_font"
        assert admin_client.get("/api/v1/books/99999/cover/drawn").status_code == 404

    def test_reset_to_generic_cover_logs_a_change(self, admin_client, scratch_book, monkeypatch):
        """Removing a cover counts as a change, so the enforcer hears about it (#1795 port)."""
        from cps import calibre_db, db
        data = {"cover": (io.BytesIO(_jpeg()), "cover.jpg", "image/jpeg")}
        assert admin_client.post("/api/v1/books/{}/cover".format(scratch_book), data=data,
                                 content_type="multipart/form-data").status_code == 200
        created = _spy_change_logs(monkeypatch)
        resp = admin_client.post("/api/v1/books/{}/cover".format(scratch_book),
                                 json={"url": "https://x.test/static/generic_cover.svg"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        calibre_db.session.expire_all()
        assert not calibre_db.session.query(db.Books).get(scratch_book).has_cover
        assert created == [scratch_book]

    def test_bad_requests(self, admin_client, reader_client):
        assert admin_client.post("/api/v1/books/1/cover", json={}).status_code == 400
        assert admin_client.post("/api/v1/books/1/cover", json={"url": "file:///etc/passwd"}).status_code == 400

    def test_reader_forbidden(self, reader_client):
        assert reader_client.post("/api/v1/books/1/cover", json={"url": "https://x.test/a.jpg"}).status_code == 403


@pytest.mark.unit
class TestDelete:
    def test_delete_format_then_book(self, admin_client, scratch_book):
        from cps import calibre_db, config, db
        book = calibre_db.session.query(db.Books).filter(db.Books.id == scratch_book).one()
        folder = os.path.join(config.get_book_path(), book.path)

        assert admin_client.delete("/api/v1/books/{}/formats/mobi".format(scratch_book)).status_code == 404
        resp = admin_client.delete("/api/v1/books/{}/formats/pdf".format(scratch_book))
        assert resp.status_code == 204, resp.get_data(as_text=True)
        formats = [f["format"] for f in admin_client.get("/api/v1/books/{}".format(scratch_book)).get_json()["formats"]]
        assert formats == ["EPUB"]
        assert sorted(os.listdir(folder)) == ["{}.epub".format(SCRATCH_TITLE)]

        resp = admin_client.delete("/api/v1/books/{}".format(scratch_book))
        assert resp.status_code == 204, resp.get_data(as_text=True)
        assert admin_client.get("/api/v1/books/{}".format(scratch_book)).status_code == 404
        assert not os.path.exists(folder)
        assert admin_client.delete("/api/v1/books/{}".format(scratch_book)).status_code == 404

    def test_reader_forbidden(self, reader_client):
        assert reader_client.delete("/api/v1/books/1").status_code == 403
        assert reader_client.delete("/api/v1/books/2/formats/pdf").status_code == 403


@pytest.mark.unit
class TestUpload:
    @pytest.fixture
    def ingest_dir(self, tmp_path, monkeypatch):
        from cps import editbooks
        monkeypatch.setattr(editbooks, "get_ingest_dir", lambda: str(tmp_path))
        return tmp_path

    @pytest.fixture
    def uploads(self, api_app):
        from cps import config
        saved = config.config_uploading, config.config_check_extensions
        config.config_uploading, config.config_check_extensions = 1, 0
        yield config
        config.config_uploading, config.config_check_extensions = saved

    def test_queued_for_ingest(self, admin_client, uploads, ingest_dir):
        data = {"file": [(io.BytesIO(b"one"), "one.epub"), (io.BytesIO(b"two"), "two.pdf")]}
        resp = admin_client.post("/api/v1/upload", data=data, content_type="multipart/form-data")
        assert resp.status_code == 202, resp.get_data(as_text=True)
        names = sorted(n for n in os.listdir(ingest_dir) if not n.endswith(".cwa.json"))
        assert resp.get_json() == {"status": "queued_for_ingest", "queued": ["one.epub", "two.pdf"],
                                   "ids": names, "held_for_review": False}
        assert len(names) == 2 and all(n.startswith("new_") for n in names)
        assert names[0].endswith("one.epub") and names[1].endswith("two.pdf")
        manifest = json.loads((ingest_dir / (names[0] + ".cwa.json")).read_text())
        assert manifest == {"action": "import", "uploaded_by": 1}  # their own library, and who added it

    def test_disallowed_extension(self, admin_client, uploads, ingest_dir):
        data = {"file": [(io.BytesIO(b"x"), "evil.exe")]}
        resp = admin_client.post("/api/v1/upload", data=data, content_type="multipart/form-data")
        assert resp.status_code == 400
        assert resp.get_json()["error"]["filename"] == "evil.exe"
        assert os.listdir(ingest_dir) == []

    def test_no_file(self, admin_client, uploads):
        assert admin_client.post("/api/v1/upload", data={}, content_type="multipart/form-data").status_code == 400

    def test_uploads_disabled(self, admin_client, uploads, ingest_dir):
        uploads.config_uploading = 0
        data = {"file": [(io.BytesIO(b"one"), "one.epub")]}
        resp = admin_client.post("/api/v1/upload", data=data, content_type="multipart/form-data")
        assert resp.status_code == 403
        assert resp.get_json()["error"]["code"] == "uploads_disabled"
        assert os.listdir(ingest_dir) == []

    def test_reader_forbidden(self, reader_client, uploads):
        data = {"file": [(io.BytesIO(b"one"), "one.epub")]}
        resp = reader_client.post("/api/v1/upload", data=data, content_type="multipart/form-data")
        assert resp.status_code == 403
