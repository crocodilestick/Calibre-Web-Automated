# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The library a KOReader device keeps (/api/sync/v1/library): who sees what, and never a short index."""

import base64
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from xml.etree import ElementTree

import pytest

pytestmark = pytest.mark.unit

API = "/api/sync/v1"
MARKER = "META-INF/cwa-placeholder.json"


def basic(name="reader"):
    password = "admin123" if name == "admin" else "secret123"
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


def user(name="reader"):
    from cps import ub
    return ub.session.query(ub.User).filter(ub.User.name == name).one()


def rule(value, field="tag", operator="equal"):
    return {"condition": "AND", "rules": [{"id": field, "field": field, "operator": operator, "value": value}]}


@pytest.fixture(autouse=True)
def clean(api_app, monkeypatch):
    from cps import calibre_db, config, db, ub
    from cps.progress_syncing import login_pacing
    from cps.progress_syncing.models import KOSyncProgress
    config.config_restricted_column = 0
    KOSyncProgress.__table__.create(bind=ub.session.get_bind(), checkfirst=True)
    login_pacing.reset()
    formats = {(d.book, d.format) for d in calibre_db.session.query(db.Data)}
    before = {u.id: (u.is_child, u.role, u.allowed_column_value) for u in ub.session.query(ub.User)}
    yield
    ub.session.rollback()
    calibre_db.session.rollback()
    for u in ub.session.query(ub.User):
        if u.id in before:
            u.is_child, u.role, u.allowed_column_value = before[u.id]
    for model in (ub.LibraryAccess, ub.LibraryBook, ub.Library, ub.MagicShelf, ub.BookShelf, ub.Shelf, ub.ArchivedBook, KOSyncProgress, ub.KoboBookmark,
                  ub.KoboStatistics, ub.KoboReadingState, ub.ReadBook, ub.Bookmark, ub.BookReview):
        ub.session.query(model).delete()
    ub.session.commit()
    for d in calibre_db.session.query(db.Data):
        if (d.book, d.format) not in formats:
            calibre_db.session.delete(d)
    calibre_db.session.commit()
    config.config_restricted_column = 0
    login_pacing.reset()


def index(client, name="reader", scope=None, **headers):
    return client.get(f"{API}/library", query_string={"scope": scope} if scope else None,
                      headers={**basic(name), **headers})


def ids(client, name="reader", scope=None):
    got = index(client, name, scope)
    assert got.status_code == 200, got.get_data(as_text=True)
    body = got.get_json()
    assert body["count"] == len(body["books"])
    return [row[0] for row in body["books"]]


def magic(name="Only classics", rules=None, owner="reader", **kwargs):
    from cps import ub
    shelf = ub.MagicShelf(name=name, user_id=user(owner).id, rules=rules or rule("Classic"), **kwargs)
    ub.session.add(shelf)
    ub.session.commit()
    return shelf.id


def library(name="", rules=None, owner=None, books=(), **kwargs):
    """A shared library with rules, or somebody's own with some books."""
    from cps import calibre_db, db, ub
    made = ub.Library(name=name, rules=rules, rules_user_id=user("admin").id,
                      owner_id=owner and user(owner).id, **kwargs)
    ub.session.add(made)
    ub.session.flush()
    for book_id in books:
        ub.session.add(ub.LibraryBook(library_id=made.id, book_id=book_id, state="added", via="web",
                                      book_uuid=calibre_db.session.get(db.Books, book_id).uuid, at=datetime.now(timezone.utc)))
    ub.session.commit()
    return made.id


def child(*allowed, name="reader"):
    """Make the account a child's, who sees only its own library and these shared ones."""
    from cps import ub
    user(name).is_child = True
    for library_id in allowed:
        ub.session.add(ub.LibraryAccess(user_id=user(name).id, library_id=library_id))
    ub.session.commit()


class TestIndex:
    def test_needs_sign_in(self, client):
        assert client.get(f"{API}/library").status_code == 401

    def test_denied_tags_and_language_are_left_out(self, client):
        assert ids(client) == [1, 2, 3, 4]  # not the "Private" one
        assert ids(client, "german") == [4]
        assert ids(client, "admin") == [1, 2, 3, 4, 5]

    def test_not_modified_until_something_changes(self, client):
        first = index(client)
        etag = first.headers["ETag"]
        assert index(client, **{"If-None-Match": etag}).status_code == 304
        put = client.put(f"{API}/books/3/status", json={"status": "finished"}, headers=basic())
        assert put.status_code == 200
        again = index(client, **{"If-None-Match": etag})
        assert again.status_code == 200
        was, now = ({row[0]: row for row in r.get_json()["books"]} for r in (first, again))
        assert now[3][2] == "finished" and now[3][1] == was[3][1]  # read, but not a new file

    def test_an_edited_book_gets_a_new_version(self, client):
        from datetime import datetime, timezone
        from cps import calibre_db, db
        before = {row[0]: row[1] for row in index(client).get_json()["books"]}
        book = calibre_db.session.get(db.Books, 3)
        old = book.last_modified
        try:
            book.last_modified = datetime(2026, 12, 1, tzinfo=timezone.utc)
            calibre_db.session.commit()
            after = {row[0]: row[1] for row in index(client).get_json()["books"]}
        finally:
            calibre_db.session.get(db.Books, 3).last_modified = old
            calibre_db.session.commit()
        assert after[3] != before[3] and after[1] == before[1]

    def test_archived_books_leave(self, client):
        from cps import ub
        ub.session.add(ub.ArchivedBook(user_id=user().id, book_id=1, is_archived=True))
        ub.session.commit()
        assert ids(client) == [2, 3, 4]
        assert client.get(f"{API}/books/1/placeholder", headers=basic()).status_code == 404

    def test_held_books_are_left_out_for_everyone(self, client):
        from cps import calibre_db, db, ub
        ub.session.add(ub.BookReview(book_id=3, book_uuid=calibre_db.session.get(db.Books, 3).uuid, held=1,
                                     added_at="2026-12-23T10:00:00Z", source="folder"))
        ub.session.commit()
        assert ids(client) == [1, 2, 4]
        assert ids(client, "admin") == [1, 2, 4, 5]

    def test_books_without_a_usable_format_are_counted(self, client):
        from cps import calibre_db, db
        row = calibre_db.session.query(db.Data).filter(db.Data.book == 4).one()
        row.format = "DJVU"
        calibre_db.session.commit()
        try:
            body = index(client).get_json()
            assert [r[0] for r in body["books"]] == [1, 2, 3] and body["skipped"] == 1
        finally:
            calibre_db.session.query(db.Data).filter(db.Data.book == 4).one().format = "PDF"
            calibre_db.session.commit()

    def test_no_download_permission(self, client):
        from cps import constants, ub
        user().role = constants.ROLE_VIEWER
        ub.session.commit()
        for path in ("library", "books/3/file"):
            got = client.get(f"{API}/{path}", headers=basic())
            assert got.status_code == 403
            assert got.get_json()["error"]["code"] == "download_not_allowed"


class TestLibraries:
    def test_a_child_gets_its_own_and_the_ticked_ones(self, client):
        library("reader's", owner="reader", books=[1])
        child(library("Kids", rule("Classic")))
        library("Not ticked", owner=None, books=[2])
        assert ids(client) == [1, 3, 4]
        assert client.get(f"{API}/books/2/file", headers=basic()).status_code == 404

    def test_an_adult_gets_their_own_library(self, client):
        library(owner="reader", books=[1, 3])
        library(owner="admin", books=[2])
        assert ids(client) == [1, 3]

    def test_nor_a_private_library_of_somebody_else(self, client):
        library(owner="reader", books=[1, 3])
        private = library(owner="admin", books=[2], is_private=True)
        assert index(client, scope=f"library:{private}").status_code == 409

    @pytest.mark.parametrize("rules", [rule("x", field="custom_column_99"), rule("")])
    def test_broken_rules_are_an_error_not_an_empty_list(self, client, rules):
        child(library("Kids", rules))
        got = index(client)
        assert got.status_code == 503
        assert got.get_json()["error"]["code"] == "library_unusable"
        assert client.get(f"{API}/library/shelves", headers=basic()).status_code == 503

    def test_a_child_sees_no_public_shelves_of_others(self, client):
        shelf("Adults", [1], owner="admin", public=True)
        child()
        assert client.get(f"{API}/library/shelves", headers=basic()).get_json()["shelves"] == []
        assert client.get(f"{API}/library/scopes", headers=basic()).get_json()["shelves"] == []

    def test_a_missing_restricted_column_is_an_error(self, client):
        from cps import config, ub
        config.config_restricted_column = 99
        assert ids(client) == [1, 2, 3, 4]  # this account doesn't use it
        user().allowed_column_value = "x"
        ub.session.commit()
        got = index(client)
        assert got.status_code == 503 and got.get_json()["error"]["code"] == "restriction_unusable"


class TestScopes:
    def shelf(self, owner="reader", public=0, books=(1, 5)):
        from cps import ub
        shelf = ub.Shelf(name="Holiday", user_id=user(owner).id, is_public=public)
        ub.session.add(shelf)
        ub.session.commit()
        for order, book_id in enumerate(books):
            shelf.books.append(ub.BookShelf(book_id=book_id, order=order))
        ub.session.commit()
        return shelf.id

    def test_shelves_add_up_and_never_widen_access(self, client):
        shelf = self.shelf()
        assert ids(client, scope=f"shelf:{shelf}") == [1]  # 5 is hidden from this account
        assert ids(client, scope=f"shelf:{shelf},magic:{magic()}") == [1, 3, 4]

    def test_a_library(self, client):
        kids = library("Kids", rule("Classic"))
        library(owner="reader", books=[1])
        assert ids(client) == [1]
        assert ids(client, scope=f"library:{kids}") == [3, 4]

    def test_a_library_with_broken_rules_is_an_error(self, client):
        broken = library("Kids", rule("x", "custom_column_99"))
        got = index(client, scope=f"library:{broken}")
        assert got.status_code == 503 and got.get_json()["error"]["code"] == "scope_unusable"

    def test_someone_elses_or_deleted_choices_are_an_error(self, client):
        private = self.shelf(owner="admin")
        for scope in (f"shelf:{private}", "shelf:999", "magic:999", "library:999"):
            got = index(client, scope=scope)
            assert got.status_code == 409, scope
            assert got.get_json()["error"]["code"] == "scope_gone"

    def test_an_unusable_magic_shelf_is_an_error(self, client):
        assert index(client, scope="magic:%d" % magic(rules=rule("x", "custom_column_99"))).status_code == 503

    @pytest.mark.parametrize("scope", ["nope", "shelf:", "shelf:-1", "shelf:1;", "shelf:²", ",shelf:1"])
    def test_bad_scopes(self, client, scope):
        assert index(client, scope=scope).status_code == 400

    def test_the_choices(self, client):
        kids, mine, shelf = library("Kids", rule("Classic")), magic(), self.shelf()
        library(owner="reader")  # its own is what "all" gives
        self.shelf(owner="admin")
        got = client.get(f"{API}/library/scopes", headers=basic()).get_json()
        assert got == {"libraries": [{"scope": f"library:{kids}", "name": "Kids"}],
                       "shelves": [{"scope": f"shelf:{shelf}", "name": "Holiday"}],
                       "magic_shelves": [{"scope": f"magic:{mine}", "name": "Only classics"}]}


class TestDetails:
    def details(self, client, wanted, name="reader"):
        got = client.post(f"{API}/library/books", json={"ids": wanted}, headers=basic(name))
        assert got.status_code == 200, got.get_data(as_text=True)
        return got.get_json()

    def test_what_a_book_looks_like(self, client):
        shelf = TestScopes().shelf()
        client.put(f"{API}/books/1/progress", json={"cfi": "epubcfi(/6/4!/4/2/1:0)", "fraction": 0.4}, headers=basic())
        body = self.details(client, [1, 5, 999])
        assert body["missing"] == [5, 999]
        book, = body["books"]
        versions = {row[0]: row[1] for row in index(client).get_json()["books"]}
        assert book == {"id": 1, "version": versions[1], "format": "EPUB", "file_name": "Dune - Frank Herbert [1].epub",
                        "size": 1000, "title": "Dune", "authors": ["Frank Herbert"], "tags": book["tags"], "series": "Dune",
                        "series_index": book["series_index"], "status": "reading", "percentage": 40.0,
                        "shelves": [shelf]}
        assert float(book["series_index"]) == 1

    def test_epub_wins_and_pdf_keeps_its_name(self, client):
        books = {b["id"]: b for b in self.details(client, [2, 4])["books"]}
        assert books[2]["format"] == "EPUB"
        assert books[4]["file_name"] == "Der Process - Franz Kafka [4].pdf"

    @pytest.mark.parametrize("body", [None, [], {"ids": "1"}, {"ids": [True]}, {"ids": ["1"]}, {"ids": [0]},
                                      {"ids": [2 ** 70]}, {"ids": list(range(1, 102))}])
    def test_bad_bodies(self, client, body):
        assert client.post(f"{API}/library/books", json=body, headers=basic()).status_code == 400

    @pytest.mark.parametrize("title", ["a/b:c*?\"<>|", "日本語" * 100, "...", "", "x" * 400])
    def test_file_names_are_safe_everywhere(self, api_app, title):
        from types import SimpleNamespace
        from cps.progress_syncing.protocols.device_library import file_name
        with api_app.test_request_context():
            name = file_name(SimpleNamespace(id=7, title=title, authors=[]), "KEPUB")
        assert name.endswith(" [7].kepub.epub") and len(name.encode()) < 230
        assert not set(name) & set('\\/:*?"<>|') and not name.startswith((".", " "))


def write_cover(book_id, size=(1200, 1800)):
    from PIL import Image
    from cps import calibre_db, config, db
    folder = os.path.join(config.get_book_path(), calibre_db.session.get(db.Books, book_id).path)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "cover.jpg")
    Image.new("RGB", size, (30, 70, 130)).save(path, "JPEG")
    return path


@pytest.fixture(params=[True, False], ids=["ImageMagick", "plain"])
def image_magick(request, api_app, monkeypatch):
    """With ImageMagick, as in the Docker image, and without, as on the CI runner."""
    from cps.progress_syncing import placeholder
    if request.param and not placeholder.use_IM:
        pytest.skip("ImageMagick is not installed")
    monkeypatch.setattr(placeholder, "use_IM", request.param)
    return request.param


class TestPlaceholder:
    def fetch(self, client, book_id, name="reader"):
        got = client.get(f"{API}/books/{book_id}/placeholder", headers=basic(name))
        assert got.status_code == 200
        return got, zipfile.ZipFile(io.BytesIO(got.data))

    def test_epub_with_a_cover(self, client, image_magick):
        from PIL import Image
        path = write_cover(1)
        try:
            got, z = self.fetch(client, 1)
        finally:
            os.remove(path)
        assert z.testzip() is None and z.infolist()[0].filename == "mimetype"
        assert z.infolist()[0].compress_type == zipfile.ZIP_STORED
        marker = json.loads(z.read(MARKER))
        versions = {row[0]: row[1] for row in index(client).get_json()["books"]}
        assert marker == {"book_id": 1, "format": "EPUB", "version": versions[1]}
        assert got.headers["X-CWA-Version"] == versions[1]
        opf = ElementTree.fromstring(z.read("content.opf"))
        text = "{http://purl.org/dc/elements/1.1/}"
        assert opf.find(f".//{text}title").text == "Dune" and opf.find(f".//{text}creator").text == "Frank Herbert"
        metas = {m.get("name"): m.get("content") for m in opf.iter("{http://www.idpf.org/2007/opf}meta")}
        assert metas["calibre:series"] == "Dune" and metas["cover"] == "cover"
        for name in ("page.xhtml", "cover.xhtml", "toc.ncx", "META-INF/container.xml"):
            ElementTree.fromstring(z.read(name))
        assert len(got.data) < 100_000
        cover = Image.open(io.BytesIO(z.read("cover.jpg"))).convert("RGB")
        if not image_magick:
            assert cover.size == (1200, 1800)  # as stored, without the badge
            return
        assert cover.size == (400, 600)
        near = lambda a, b: all(abs(x - y) < 40 for x, y in zip(a, b))  # noqa: E731
        assert near(cover.getpixel((20, 20)), (30, 70, 130))
        assert near(cover.getpixel((341, 491)), (255, 255, 255))  # the arrow
        assert near(cover.getpixel((311, 507)), (30, 30, 30))  # its disc

    def test_a_large_cover_stays_out_when_it_cannot_be_scaled(self, client, monkeypatch):
        from cps.progress_syncing import placeholder
        monkeypatch.setattr(placeholder, "use_IM", False)
        monkeypatch.setattr(placeholder, "MAX_PLAIN_COVER", 100)
        path = write_cover(1)
        try:
            assert "cover.jpg" not in self.fetch(client, 1)[1].namelist()
        finally:
            os.remove(path)

    def test_no_or_broken_cover_still_makes_one(self, client, image_magick):
        path = write_cover(1)
        with open(path, "wb") as f:
            f.write(b"not a picture")
        try:
            __, z = self.fetch(client, 1)
        finally:
            os.remove(path)
        for made in (z, self.fetch(client, 3)[1]):  # drawn from the title, when it can be
            assert ("cover.jpg" in made.namelist()) == image_magick
            assert (b'name="cover"' in made.read("content.opf")) == image_magick

    @pytest.mark.parametrize("title, drawn", [("Emma", True), ("@/etc/passwd %f \\n", True), ("Войнà", True),
                                              ("word " * 200, True), ("日本語", False), ("", False)])
    def test_drawn_covers(self, api_app, title, drawn):
        from cps.progress_syncing import placeholder
        if not placeholder.use_IM:
            pytest.skip("ImageMagick is not installed")
        cover = placeholder.title_cover(title, ["Jane Austen"])
        assert (cover is not None) == drawn and (not drawn or cover[:2] == b"\xff\xd8")

    def test_pdf(self, client, api_app, image_magick):
        from pypdf import PdfReader
        got = client.get(f"{API}/books/4/placeholder", headers=basic("reader")).data
        marker = got[-4096:].split(b"%" + MARKER.encode() + b" ")[1].split(b"\n")[0]
        assert json.loads(marker)["book_id"] == 4 and got.endswith(b"%%EOF\n")
        pdf = PdfReader(io.BytesIO(got), strict=True)
        assert (pdf.metadata.title, pdf.metadata.author) == ("Der Process", "Franz Kafka")
        assert len(pdf.pages) == (2 if image_magick else 1)

    def test_pdf_pictures_and_odd_text(self, api_app, image_magick):
        from pypdf import PdfReader
        from cps.progress_syncing import placeholder
        info = {"book_id": 9, "format": "PDF", "version": "v", "title": "(日本) \\ \ud800\n%%EOF", "authors": ["A", "B"], "tags": ["x"]}
        path = write_cover(1)
        try:
            pdf = PdfReader(io.BytesIO(placeholder.build(info, path)), strict=True)
        finally:
            os.remove(path)
        assert pdf.metadata.title == "(日本) \\ %%EOF" and pdf.metadata.author == "A, B"
        sizes = [page.images[0].image.size for page in pdf.pages]
        assert sizes == [(400, 600) if image_magick else (1200, 1800), (600, 900)]
        assert [tuple(page.mediabox)[2:] for page in pdf.pages] == sizes

    def test_a_comic_gets_a_cbz(self, client, api_app, image_magick):
        from cps.progress_syncing import placeholder
        info = {"book_id": 9, "format": "CBZ", "version": "v", "title": "T", "authors": [], "tags": []}
        path = write_cover(1)
        try:
            z = zipfile.ZipFile(io.BytesIO(placeholder.build(info, path)))
        finally:
            os.remove(path)
        assert z.namelist() == ["001.jpg", "002.jpg", MARKER]
        assert z.read("001.jpg")[:2] == z.read("002.jpg")[:2] == b"\xff\xd8"

    def test_odd_text_stays_valid_xml(self, api_app):
        from cps.progress_syncing import placeholder
        odd = 'A & B <i>"\x00\x0b\ud800'
        z = zipfile.ZipFile(io.BytesIO(placeholder.build(
            {"book_id": 9, "format": "EPUB", "version": "v", "title": odd, "authors": [odd], "tags": [odd],
             "series": odd, "series_index": 1.5, "language": None})))
        for name in ("content.opf", "page.xhtml", "toc.ncx"):
            ElementTree.fromstring(z.read(name))

    def test_hidden_books_have_none(self, client):
        for part in ("placeholder", "file", "place", "cover"):
            assert client.get(f"{API}/books/5/{part}", headers=basic()).status_code == 404


class TestFile:
    def test_the_cover_comes_without_the_badge(self, client):
        from PIL import Image
        from cps.progress_syncing import placeholder
        assert client.get(f"{API}/books/1/cover").status_code == 401
        assert client.get(f"{API}/books/3/cover", headers=basic()).status_code == 404
        path = write_cover(1)
        try:
            got = client.get(f"{API}/books/1/cover", headers=basic())
        finally:
            os.remove(path)
        assert got.status_code == 200 and got.mimetype == "image/jpeg"
        if placeholder.use_IM:
            cover = Image.open(io.BytesIO(got.data))
            assert cover.size == (400, 600)
            assert all(abs(x - y) < 40 for x, y in zip(cover.getpixel((341, 491)), (30, 70, 130)))

    def test_the_real_book(self, client):
        from cps import calibre_db, config, db
        book = calibre_db.session.get(db.Books, 3)
        folder = os.path.join(config.get_book_path(), book.path)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, book.data[0].name + ".epub")
        existed = os.path.exists(path)
        if not existed:
            with open(path, "wb") as f:
                f.write(b"real book")
        try:
            got = client.get(f"{API}/books/3/file", headers=basic())
            assert got.status_code == 200 and int(got.headers["Content-Length"]) == len(got.data) > 0
            if not existed:
                assert got.data == b"real book"
            # KOReader goes by the ending: a comic's file name must not get an EPUB.
            assert client.get(f"{API}/books/3/file?ending=epub", headers=basic()).status_code == 200
            got = client.get(f"{API}/books/3/file?ending=cbz", headers=basic())
            assert got.status_code == 409 and got.get_json()["error"]["code"] == "format_changed"
        finally:
            if not existed:
                os.remove(path)


class TestPlace:
    def row(self, book_id, progress, percentage, device_id="kobo-1"):
        from cps import ub
        from cps.progress_syncing.models import KOSyncProgress
        ub.session.add(KOSyncProgress(user_id=user().id, document=str(book_id), progress=progress,
                                      percentage=percentage, device="KOReader", device_id=device_id))
        ub.session.commit()

    def place(self, client, book_id):
        got = client.get(f"{API}/books/{book_id}/place", headers=basic())
        assert got.status_code == 200
        return got.get_json()

    def test_nothing_read_yet(self, client):
        assert self.place(client, 1) == {"progress": None, "percentage": None, "device": None, "at": None}

    def test_koreaders_own_place(self, client):
        self.row(1, "/body/DocFragment[3]/body/p[2]/text().0", 41.5)
        got = self.place(client, 1)
        assert got["progress"] == "/body/DocFragment[3]/body/p[2]/text().0"
        assert got["percentage"] == 41.5 and got["at"]

    def test_a_pdf_takes_page_numbers_only(self, client):
        self.row(4, "/body/DocFragment[3]/body/p[2]/text().0", 41.5)
        assert self.place(client, 4)["progress"] is None
        self.row(4, "12", 50)
        assert self.place(client, 4)["progress"] == "12"

    def test_the_web_readers_percentage_without_an_exact_place(self, client):
        client.put(f"{API}/books/3/progress", json={"cfi": "epubcfi(/6/4!/4/2/1:0)", "fraction": 0.4}, headers=basic())
        assert self.place(client, 3)["progress"] is None  # no EPUB on disk to convert it with

    @pytest.fixture
    def alice(self, monkeypatch):
        from pathlib import Path
        from cps.progress_syncing import web_reader
        epub = Path(__file__).resolve().parents[1] / "fixtures" / "positions" / "alice-pg11.epub"
        monkeypatch.setattr(web_reader, "library_epub_path", lambda book_id: str(epub))

    @pytest.mark.parametrize("synced", [True, False])
    def test_the_web_readers_place_becomes_an_xpointer(self, client, alice, monkeypatch, synced):
        """With KOReader sync on it comes from the shared row, with sync off from the bookmark."""
        from cps.progress_syncing import web_reader
        monkeypatch.setattr(web_reader, "is_koreader_sync_enabled", lambda: synced)
        cfi = "epubcfi(/6/10!/4/2[pgepubid00005]/76/1:1)"
        assert client.put(f"{API}/books/1/progress", json={"cfi": cfi, "fraction": 0.4},
                          headers=basic()).status_code == 200
        got = self.place(client, 1)
        assert got["progress"].startswith("/body/DocFragment[5]/body/")


def shelf(name, books, owner="reader", **kwargs):
    from cps import ub
    made = ub.Shelf(name=name, user_id=user(owner).id, is_public=int(kwargs.get("public", False)))
    made.books.extend(ub.BookShelf(book_id=b, order=n) for n, b in enumerate(books))
    ub.session.add(made)
    ub.session.commit()
    return made.id


class TestShelves:
    def get(self, client):
        got = client.get(f"{API}/library/shelves", headers=basic())
        assert got.status_code == 200, got.get_data(as_text=True)
        return got.get_json()

    def test_own_and_public_shelves_in_order(self, api_app):
        client = api_app.test_client()
        mine = shelf("b mine", [3, 1])
        public = shelf("A public", [2], owner="admin", public=True)
        shelf("private", [1], owner="admin")
        got = self.get(client)
        assert got["shelves"] == [{"id": public, "name": "A public", "books": [2]},
                                  {"id": mine, "name": "b mine", "books": [3, 1]}]
        assert got["send"] is None

    def test_a_book_the_user_may_not_see_is_left_out(self, api_app):
        client = api_app.test_client()
        shelf("all", [5, 2, 3])  # 5 has a tag this user is denied
        assert self.get(client)["shelves"][0]["books"] == [2, 3]

    def test_the_send_to_device_shelf_is_named(self, api_app):
        from cps.send_to_device import send_shelf
        client = api_app.test_client()
        with api_app.app_context():
            made = send_shelf(user(), create=True).id
        assert self.get(client)["send"] == made

    def test_broken_rules_are_an_error_not_empty_shelves(self, api_app, monkeypatch):
        from cps import libraries
        shelf("all", [1])

        def broken(_user, strict=False):
            raise ValueError("rule")

        monkeypatch.setattr(libraries, "restriction", broken)
        got = api_app.test_client().get(f"{API}/library/shelves", headers=basic())
        assert got.status_code == 503
        assert got.get_json()["error"]["code"] == "library_unusable"

    def test_needs_sign_in(self, api_app):
        assert api_app.test_client().get(f"{API}/library/shelves").status_code == 401


class TestReading:
    def get(self, client):
        got = client.get(f"{API}/library/reading", headers=basic())
        assert got.status_code == 200, got.get_data(as_text=True)
        return got.get_json()["books"]

    def test_last_read_first_and_only_what_is_being_read(self, client):
        from cps import ub
        assert self.get(client) == []
        for book_id, fraction in ((1, 0.4), (3, 0.1)):
            client.put(f"{API}/books/{book_id}/progress", json={"cfi": "epubcfi(/6/4!/4/2/1:0)", "fraction": fraction},
                       headers=basic())
        client.put(f"{API}/books/2/status", json={"status": "finished"}, headers=basic())
        first = ub.session.query(ub.KoboBookmark).join(ub.KoboReadingState).filter(ub.KoboReadingState.book_id == 3).one()
        first.last_modified = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        ub.session.commit()
        got = self.get(client)
        assert [(b["id"], b["percentage"]) for b in got] == [(1, 40.0), (3, 10.0)]
        assert got[1]["at"] == int(datetime(2026, 12, 1, 12, tzinfo=timezone.utc).timestamp())

    def test_without_a_percentage_and_never_a_hidden_book(self, client):
        from cps import ub
        for book_id in (4, 5):  # 5 has a tag this user is denied
            ub.session.add(ub.ReadBook(user_id=user().id, book_id=book_id, read_status=ub.ReadBook.STATUS_IN_PROGRESS))
        ub.session.commit()
        assert [(b["id"], b["percentage"]) for b in self.get(client)] == [(4, None)]
