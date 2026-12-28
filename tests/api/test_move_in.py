# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin/move-in: everything a real Grimmory held (tests/fixtures/migration/grimmory.sql,
dumped from version 3.7.0) ends up in CWA, with its files unchanged."""

import gzip
import hashlib
import io
import os
import re
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from conftest import login

pytestmark = pytest.mark.unit
URL = "/api/v1/admin/move-in"
DUMP = Path(__file__).parents[1] / "fixtures" / "migration" / "grimmory.sql"
JPEG = b"\xff\xd8\xff\xe0 a picture"

FILES = {   # below the folder: how the file is made
    "books/Dev Ruiz/Manual/Manual.pdf": "pdf",
    "books/Ada North/The Glass Harbour/The Glass Harbour.epub": "epub",
    "books/Ada North/The Salt Bridge/The Salt Bridge.epub": "epub",
    "books/Gil Hart/Night Radio/Night Radio.m4b": "bytes",
    "books/Gil Hart/Folder Audio/01.mp3": "bytes",
    "books/Gil Hart/Folder Audio/02.mp3": "bytes",
    "books/Cora Vale/Bad Metadata/scan0001.epub": "epub",
    "books/Cora Vale/Quiet Engines/Quiet Engines.pdf": "pdf",
    "books/Cora Vale/Quiet Engines/Quiet Engines.epub": "epub",
    "comics/Star Post/Star Post 001.cbz": "bytes",
    "comics/Star Post/Star Post 002.cbz": "bytes",
}


def _epub(name):
    out = io.BytesIO()
    chapters = range(1, 5)
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("c.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{}</dc:title></metadata><manifest>{}'
                   '</manifest><spine>{}</spine></package>'.format(
                       name, "".join('<item id="c{0}" href="c{0}.xhtml" media-type="application/xhtml+xml"/>'.format(n)
                                     for n in chapters),
                       "".join('<itemref idref="c{}"/>'.format(n) for n in chapters)))
        for n in chapters:
            z.writestr("c{}.xhtml".format(n), '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head>'
                       '<body>{}</body></html>'.format("".join(
                           "<p>Paragraph {} of chapter {} in {}.</p>".format(p, n, name) for p in range(1, 15))))
    return out.getvalue()


@pytest.fixture
def folder(tmp_path):
    """Grimmory's folders as they are mounted for the move: books, comics and its data."""
    root = tmp_path / "cwa-move"
    for name, kind in FILES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_epub(path.stem) if kind == "epub" else name.encode() * 400)
    for book_id in (1, 2, 3, 6, 7, 8, 9):
        cover = root / "data" / "images" / str(book_id) / "cover.jpg"
        cover.parent.mkdir(parents=True)
        cover.write_bytes(JPEG)
    return root


@pytest.fixture
def clean(api_app, monkeypatch):
    """Both databases are put back afterwards, and the move runs in the request."""
    from cps import calibre_db, config, libraries, ub
    from cps.migration import store
    from cps.services.worker import WorkerThread
    paths = [ub.app_DB_path, os.path.join(config.config_calibre_dir, "metadata.db")]
    kept = []
    ub.session.commit()
    for path in paths:
        copy = sqlite3.connect(":memory:")
        with closing(sqlite3.connect(path)) as con:
            con.backup(copy)
        kept.append(copy)
    monkeypatch.setattr(libraries, "start", lambda: None)
    monkeypatch.setattr(WorkerThread, "add", classmethod(lambda cls, user, task, hidden=False: task.start(None)))
    store.discard()
    yield
    store.discard()
    ub.session.remove()
    calibre_db.session.rollback()
    for path, copy in zip(paths, kept):
        with closing(sqlite3.connect(path)) as con:
            copy.backup(con)
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")      # for tests that copy the file
        copy.close()
    ub.session.remove()


def upload(client, data=None, name="grimmory.sql"):
    return client.post(URL, data={"file": (io.BytesIO(DUMP.read_bytes() if data is None else data), name)})


def start(client, folder, **accounts):
    people = {p["id"]: {"account": accounts.get(p["name"], p["account"])} for p in client.get(URL).get_json()["people"]}
    return client.post(URL + "/start", json={"folder": str(folder), "people": people})


def library_rows(sql, *args):
    from cps import config
    with closing(sqlite3.connect(os.path.join(config.config_calibre_dir, "metadata.db"))) as con:
        return con.execute(sql, args).fetchall()


def user(name):
    from cps import ub
    return ub.session.query(ub.User).filter(ub.User.name == name).one()


def book(title):
    return library_rows("SELECT id FROM books WHERE title = ?", title)[0][0]


@pytest.fixture
def moved(admin_client, clean, folder):
    assert upload(admin_client).status_code == 201
    resp = start(admin_client, folder)
    assert resp.status_code == 202, resp.get_data(as_text=True)
    state = admin_client.get(URL).get_json()
    assert state["phase"] == "done", state["error"]
    return state["report"]


def test_admins_only(client, reader_client):
    for method, path in (("get", URL), ("post", URL), ("delete", URL), ("post", URL + "/check"), ("post", URL + "/start")):
        assert getattr(reader_client, method)(path).status_code == 403, path


def test_signed_out(client):
    assert client.get(URL).status_code == 401


def test_the_dump_is_read_and_not_kept(admin_client, clean):
    from cps.migration import store
    assert admin_client.get(URL).get_json() == {"phase": "empty"}
    state = upload(admin_client).get_json()
    assert state["phase"] == "ready" and state["app"] == "grimmory"
    assert state["holds"]["books"] == 9 and state["holds"]["people"] == 3
    assert sorted(os.listdir(store.folder())) == ["lock", "source.json", "state.json"]
    stored = Path(store.folder(), "source.json")
    assert "kosecret" not in stored.read_text() and stored.stat().st_mode & 0o077 == 0
    by_name = {p["name"]: p for p in state["people"]}
    assert by_name["admin"]["account"] == user("admin").id and by_name["mia"]["account"] == "new"
    assert by_name["mia"]["read"] == 1 and by_name["leo"]["libraries"] == ["Books"] and by_name["leo"]["denied_tags"] == ["Science Fiction"]
    assert admin_client.delete(URL).status_code == 204
    assert admin_client.get(URL).get_json() == {"phase": "empty"}


def test_a_gzipped_dump(admin_client, clean):
    assert upload(admin_client, gzip.compress(DUMP.read_bytes()), "d.sql.gz").status_code == 201


@pytest.mark.parametrize("data, code", [
    (b"hello", "not_a_dump"), (DUMP.read_bytes()[:30000], "incomplete"), (b"\x1f\x8bbroken", "damaged")])
def test_files_it_cannot_read(admin_client, clean, data, code):
    resp = upload(admin_client, data)
    assert resp.status_code == 422 and resp.get_json()["error"]["code"] == code
    assert admin_client.get(URL).get_json() == {"phase": "empty"}


def test_check(admin_client, clean, folder):
    assert admin_client.post(URL + "/check", json={"folder": str(folder)}).get_json()["error"]["code"] == "no_dump"
    upload(admin_client)
    before = library_rows("SELECT COUNT(*) FROM books")
    found = admin_client.post(URL + "/check", json={"folder": str(folder)}).get_json()
    assert (found["books"], found["new"], found["known"], found["missing"]) == (9, 9, 0, 0)
    assert found["covers_found"] == found["covers"] == 7 and found["spare_files"] == 1
    assert found["libraries"] == ["Books", "Comics"]
    (folder / "comics/Star Post/Star Post 001.cbz").unlink()
    found = admin_client.post(URL + "/check", json={"folder": str(folder)}).get_json()
    assert found["missing"] == 1 and found["missing_files"] == ["/comics/Star Post/Star Post 001.cbz"]
    assert library_rows("SELECT COUNT(*) FROM books") == before
    for bad, code in (("books", "invalid_folder"), (str(folder / "nowhere"), "no_folder")):
        assert admin_client.post(URL + "/check", json={"folder": bad}).get_json()["error"]["code"] == code


def test_books(moved, folder):
    from cps import config
    assert moved["books_added"] == 9 and moved["formats_added"] == 1 and "books_failed" not in moved
    rows = library_rows("SELECT b.path || '/' || d.name || '.' || lower(d.format) FROM data d JOIN books b ON b.id = d.book "
                        "WHERE b.id > 5")
    here = sorted(hashlib.sha256(Path(config.config_calibre_dir, p).read_bytes()).hexdigest() for (p,) in rows)
    there = sorted(hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in FILES if not name.endswith("02.mp3"))
    assert here == there    # every byte the same, and nothing taken away
    assert library_rows("SELECT b.title, s.name, b.series_index, p.name, substr(b.pubdate, 1, 10), substr(b.timestamp, 1, 19), "
                        "b.has_cover FROM books b JOIN books_series_link sl ON sl.book = b.id JOIN series s ON s.id = sl.series "
                        "JOIN books_publishers_link pl ON pl.book = b.id JOIN publishers p ON p.id = pl.publisher "
                        "WHERE b.title = 'The Paper Orchard'") == [
        ("The Paper Orchard", "Orchard", 1.0, "Real House", "2001-02-03", "2026-12-26 11:54:24", 1)]
    book_id = book("The Paper Orchard")
    assert dict(library_rows("SELECT type, val FROM identifiers WHERE book = ?", book_id)) == {
        "isbn": "9780306406157", "goodreads": "12345"}
    assert {t for (t,) in library_rows("SELECT t.name FROM tags t JOIN books_tags_link l ON l.tag = t.id WHERE l.book = ?",
                                       book_id)} == {"Mystery", "cosy", "Wistful", "Teen", "16+"}
    assert [a for (a,) in library_rows("SELECT a.name FROM authors a JOIN books_authors_link l ON l.author = a.id "
                                       "WHERE l.book = ? ORDER BY l.id", book("The Glass Harbour"))] == ["Ada North", "Ben Quill"]
    path = library_rows("SELECT path FROM books WHERE id = ?", book_id)[0][0]
    assert Path(config.config_calibre_dir, path, "cover.jpg").read_bytes() == JPEG


def test_accounts(moved, api_app):
    from cps import constants, libraries, ub
    mia, leo = user("mia"), user("leo")
    assert mia.role == constants.ROLE_VIEWER | constants.ROLE_PASSWD | constants.ROLE_DOWNLOAD | constants.ROLE_UPLOAD | \
        constants.ROLE_EDIT
    assert (mia.email, mia.kindle_mail, bool(mia.is_child)) == ("mia@example.org", "mia@kindle.com", False)
    assert leo.is_child and leo.denied_tags == "Science Fiction"
    names = {library.id: library.name for library in libraries.shared()}
    seen = ub.session.query(ub.LibraryAccess.library_id).filter(ub.LibraryAccess.user_id == leo.id)
    assert [names[i] for (i,) in seen] == ["Books"] and set(names.values()) == {"Books", "Comics"}
    # He sees the books of that library and no comics.
    client = api_app.test_client()
    login(client, "leo", "Leo#12345")
    titles = {b["title"] for b in client.get("/api/v1/books?per_page=100").get_json()["items"]}
    assert "The Glass Harbour" in titles and not titles & {"Issue 1", "Issue 2", "Dune"}
    assert [a["sign_in"] for a in moved["accounts"]] == ["own", "password", "password"]


def test_the_old_password_is_replaced_at_the_first_sign_in(moved, api_app):
    from cps import ub
    client = api_app.test_client()
    assert client.post("/api/v1/auth/login", json={"username": "mia", "password": "wrong"}).status_code == 401
    assert user("mia").password.startswith("$2a$")
    login(client, "mia", "Mia#12345")
    ub.session.expire_all()
    assert not user("mia").password.startswith("$2")
    login(api_app.test_client(), "mia", "Mia#12345")


def test_single_sign_on_finds_the_moved_account(admin_client, clean, folder, api_app):
    """Grimmory gives such an account a password nobody has; the provider knows the name or the address."""
    from cps import oauth_bb, ub
    from test_merged_auth import _bound_user, _oauth_login
    dump = DUMP.read_text(encoding="utf-8")
    mine = next(line for line in dump.splitlines() if line.startswith("(2,'mia',"))
    parts = mine.split("'LOCAL',NULL")
    parts[0] = parts[0].replace(parts[0].split("','")[1].split("'")[0], "OIDC_USER_1f0c")
    upload(admin_client, dump.replace(mine, "'OIDC','subject-1'".join(parts)).encode())
    people = {p["name"]: p["sign_in"] for p in admin_client.get(URL).get_json()["people"]}
    assert people == {"admin": "password", "mia": "sso", "leo": "password"}
    assert start(admin_client, folder).status_code == 202
    moved_to, count = user("mia").id, ub.session.query(ub.User).count()
    assert api_app.test_client().post(
        "/api/v1/auth/login", json={"username": "mia", "password": "OIDC_USER_1f0c"}).status_code == 401
    try:
        for name, subject in (("mia", "move-1"), ("mia.reader", "move-2")):     # by name, then by address
            _oauth_login(api_app, {"sub": subject, "preferred_username": name, "email": "mia@example.org"})
            assert _bound_user(subject) == "mia"
        assert ub.session.query(ub.User).count() == count and user("mia").id == moved_to
    finally:
        ub.session.query(ub.OAuth).filter(ub.OAuth.provider == str(oauth_bb.oauthblueprints[2]["id"]),
                                          ub.OAuth.provider_user_id.in_(["move-1", "move-2"])).delete()
        ub.session.commit()


def test_koreader_signs_in_with_the_old_password(moved, api_app, monkeypatch):
    from cps.progress_syncing.protocols import kosync
    from cps.progress_syncing.sync_password import verify_sync_key
    key = hashlib.md5(b"kosecret").hexdigest()
    assert verify_sync_key(user("mia").id, key) is not None and verify_sync_key(user("leo").id, key) is None
    assert {a["name"]: a["koreader"] for a in moved["accounts"]} == {"admin": False, "mia": True, "leo": False}
    assert kosync is not None


def test_shelves(moved, api_app):
    from cps import ub
    shelves = {s.name: s for s in ub.session.query(ub.Shelf) if s.user_id == user("mia").id}
    assert set(shelves) == {"Beach reads", "Paused", "Abandoned", "Won't read"}    # the empty Favorites stays behind
    order = [b.book_id for b in sorted(shelves["Beach reads"].books, key=lambda b: b.order)]
    assert order == [book("The Glass Harbour"), book("The Salt Bridge"), book("Quiet Engines")]
    public = ub.session.query(ub.Shelf).filter(ub.Shelf.name == "House picks").one()
    assert public.is_public == 1 and public.user_id == user("admin").id
    wand = ub.session.query(ub.MagicShelf).filter(ub.MagicShelf.name == "Finished fantasy").one().id
    client = api_app.test_client()
    login(client, "mia", "Mia#12345")
    found = client.get("/api/v1/magic-shelves/{}/books".format(wand)).get_json()["books"]["items"]
    assert [b["title"] for b in found] == ["The Salt Bridge"]


def test_rules_name_languages_as_calibre_does():
    from cps.migration import importer
    rule = lambda field, value: {"id": field, "operator": "in", "value": value}
    rules = {"condition": "AND", "rules": [rule("language", ["en", "German", "xx"]), rule("title", "en"),
                                           {"condition": "OR", "rules": [rule("language", "fr"), rule("language", None)]}]}
    ours = importer._with_our_languages(rules)["rules"]
    assert ours[:2] == [rule("language", ["eng", "deu", "xx"]), rule("title", "en")]
    assert [r["value"] for r in ours[2]["rules"]] == ["fra", None]


def test_reading(moved, api_app):
    from cps import ub
    mia = user("mia")
    marks = {(m.book_id, m.format): m for m in ub.session.query(ub.Bookmark).filter(ub.Bookmark.user_id == mia.id)}
    assert {k: m.bookmark_key for k, m in marks.items()} == {
        (book("The Glass Harbour"), "EPUB"): "epubcfi(/6/6!/4/22:0)", (book("Quiet Engines"), "PDF"): "page:12",
        (book("Issue 1"), "CBZ"): "epubcfi(/6/10!)", (book("Night Radio"), "M4B"): "time:45"}
    assert str(marks[book("The Glass Harbour"), "EPUB"].last_modified) == "2026-12-26 11:54:56"
    read = {r.book_id: r for r in ub.session.query(ub.ReadBook).filter(ub.ReadBook.user_id == mia.id)}
    done = read[book("The Salt Bridge")]
    assert done.read_status == ub.ReadBook.STATUS_FINISHED and str(done.last_modified) == "2026-12-26 11:54:54"
    assert {i for i, r in read.items() if r.read_status == ub.ReadBook.STATUS_IN_PROGRESS} == {
        book(t) for t in ("The Glass Harbour", "The Paper Orchard", "Issue 1", "Quiet Engines", "Night Radio")}
    client = api_app.test_client()
    login(client, "mia", "Mia#12345")
    opened = client.get("/api/v1/books/{}/reader?format=EPUB".format(book("The Glass Harbour")))
    assert opened.status_code == 200 and "epubcfi(/6/6!/4/22:0)" in opened.get_data(as_text=True)


def test_highlights(moved):
    from cps.progress_syncing.models import ReaderAnnotation
    from cps import ub
    rows = ub.session.query(ReaderAnnotation).filter(
        ReaderAnnotation.user_id == user("mia").id, ReaderAnnotation.kind != "bookmark").order_by(ReaderAnnotation.cfi).all()
    assert [(r.color, r.note, r.chapter, r.format) for r in rows] == [
        ("yellow", "", "Chapter 3", ""), ("blue", "Check this later", "Chapter 3", ""),
        ("green", "A reader note", "Chapter 4", "")]
    assert moved["left_out"]["pdf_highlights"] == 1


def test_ratings_and_reviews(moved, api_app):
    from cps import ub
    assert (moved["ratings"], moved["reviews"]) == (2, 1) and not {"ratings", "book_notes"} & set(moved["left_out"])
    rows = {(r.user_id, r.book_id): r for r in ub.session.query(ub.ReaderReview)}
    mine, his = rows[user("mia").id, book("The Salt Bridge")], rows[user("leo").id, book("The Glass Harbour")]
    assert (mine.rating, mine.text, mine.shared) == (9, "Thoughts\nLoved the ending.", False)
    assert (his.rating, his.text, his.shared) == (6, "", False)
    # Private there, private here, until the writer shares it.
    path = "/api/v1/books/{}/reviews".format(book("The Salt Bridge"))
    seen = {}
    for name, password in (("mia", "Mia#12345"), ("leo", "Leo#12345")):
        client = api_app.test_client()
        login(client, name, password)
        seen[name] = client.get(path).get_json()["items"]
    assert [r["rating"] for r in seen["mia"]] == [9] and seen["leo"] == []


def test_a_second_run_adds_nothing_and_undoes_nothing(moved, admin_client, folder):
    from cps import libraries, ub
    from cps.progress_syncing.models import ReaderAnnotation
    comics = next(x for x in libraries.shared() if x.name == "Comics").id
    ub.session.query(ub.LibraryBook).filter(ub.LibraryBook.library_id == comics,
                                            ub.LibraryBook.book_id == book("Issue 2")).one().state = "removed"
    ub.session.query(ub.Bookmark).filter(ub.Bookmark.book_id == book("Night Radio")).one().bookmark_key = "time:90"
    ub.session.query(ub.ReaderReview).filter(ub.ReaderReview.user_id == user("mia").id).one().text = "Even better now"
    ub.session.commit()
    count = [ub.Shelf, ub.BookShelf, ub.MagicShelf, ub.User, ub.Library, ub.ReadBook, ub.Bookmark, ub.LibraryBook, ReaderAnnotation, ub.ReaderReview]
    before = [ub.session.query(table).count() for table in count] + library_rows("SELECT COUNT(*) FROM data")
    assert upload(admin_client).status_code == 201
    assert start(admin_client, folder).status_code == 202
    state = admin_client.get(URL).get_json()
    assert state["phase"] == "done", state["error"]
    assert state["report"]["books_known"] == 9 and "books_added" not in state["report"]
    assert before == [ub.session.query(table).count() for table in count] + library_rows("SELECT COUNT(*) FROM data")
    ub.session.expire_all()
    assert ub.session.query(ub.Bookmark).filter(ub.Bookmark.book_id == book("Night Radio")).one().bookmark_key == "time:90"
    assert ub.session.query(ub.ReaderReview).filter(ub.ReaderReview.user_id == user("mia").id).one().text == "Even better now"
    assert ub.session.query(ub.LibraryBook).filter(ub.LibraryBook.library_id == comics,
                                                   ub.LibraryBook.book_id == book("Issue 2")).one().state == "removed"


def test_people_left_behind_or_joined(admin_client, clean, folder):
    from cps import ub
    upload(admin_client)
    assert start(admin_client, folder, mia=user("reader").id, leo="skip").status_code == 202
    assert ub.session.query(ub.User).filter(ub.User.name.in_(["mia", "leo"])).count() == 0
    login(admin_client.application.test_client(), "reader")     # keeps the password it had
    assert ub.session.query(ub.Bookmark).filter(ub.Bookmark.user_id == user("reader").id).count() == 4
    report = admin_client.get(URL).get_json()["report"]
    assert report["accounts_skipped"] == 1 and "accounts_added" not in report


def test_books_cwa_has_already(admin_client, clean, folder):
    """Copied in by hand before: found by contents, whatever the title says by now."""
    from cps.migration import importer
    source = folder / "books/Cora Vale/Quiet Engines/Quiet Engines.epub"
    known = importer._writer().add_books([{"path": str(source), "title": "Another title", "authors": ["X"]},
                                          {"path": str(folder / "books/Ada North/The Salt Bridge/The Salt Bridge.epub"),
                                           "title": "The Salt Bridge", "authors": ["Ada North"]}], automerge="new_record")
    upload(admin_client)
    found = admin_client.post(URL + "/check", json={"folder": str(folder)}).get_json()
    assert (found["new"], found["known"]) == (7, 2)
    start(admin_client, folder)
    report = admin_client.get(URL).get_json()["report"]
    assert report["books_added"] == 7 and report["formats_added"] == 1     # the PDF beside the EPUB
    formats = library_rows("SELECT format FROM data WHERE book = ? ORDER BY format", known[0]["book_id"])
    assert formats == [("EPUB",), ("PDF",)]


def test_a_book_deleted_from_the_library_is_not_here(admin_client, clean, folder):
    """calibre leaves the KOReader checksums of a book it deletes."""
    from cps import config
    from cps.migration import store
    from cps.progress_syncing.models import ensure_calibre_db_tables
    upload(admin_client)
    checksums = set(re.findall(r'"([0-9a-f]{32})"', Path(store.folder(), "source.json").read_text()))
    assert checksums
    with closing(sqlite3.connect(os.path.join(config.config_calibre_dir, "metadata.db"))) as con, con:
        ensure_calibre_db_tables(con)
        con.executemany("INSERT INTO book_format_checksums (book, format, checksum) VALUES (999999, 'EPUB', ?)",
                        [(checksum,) for checksum in checksums])
    found = admin_client.post(URL + "/check", json={"folder": str(folder)}).get_json()
    assert (found["new"], found["known"]) == (9, 0)


def test_start_refuses_what_makes_no_sense(admin_client, clean, folder):
    upload(admin_client)
    for people in (None, {}, {"1": {"account": 9999}, "2": {"account": "new"}, "3": {"account": "new"}}):
        resp = admin_client.post(URL + "/start", json={"folder": str(folder), "people": people})
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "invalid_people"


def test_a_move_cut_off_by_a_restart_can_go_on(admin_client, clean, folder):
    from cps.migration import store
    upload(admin_client)
    store.save_state(phase=store.RUNNING, folder=str(folder), people={})
    state = admin_client.get(URL).get_json()
    assert state["phase"] == "failed" and state["error"]["code"] == "interrupted" and state["people"]
    assert start(admin_client, folder).status_code == 202
    assert admin_client.get(URL).get_json()["phase"] == "done"


def test_a_book_grimmory_could_not_read(admin_client, clean, folder):
    """A second XML declaration is enough for Grimmory to have neither title nor author, only a
    file name. The EPUB itself knows better."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(_epub("The Real Title"))) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "c.opf":
                data = b'<?xml version="1.0" encoding="utf-8"?>\n' + data.replace(b"</metadata>", b"<dc:creator>Cora Vale</dc:creator></metadata>")
            new.writestr(name, data)
    (folder / "books/Cora Vale/Bad Metadata/scan0001.epub").write_bytes(out.getvalue())
    dump = DUMP.read_text(encoding="utf-8")
    title = next(line for line in dump.splitlines() if line.startswith("(6,'The Paper Orchard'"))
    dump = dump.replace(title, title.replace("'The Paper Orchard'", "NULL"))
    upload(admin_client, dump.replace("\n(6,8,0);", "\n(99,8,0);").encode())     # its author
    assert start(admin_client, folder).status_code == 202
    assert library_rows("SELECT a.name FROM authors a JOIN books_authors_link l ON l.author = a.id WHERE l.book = ?",
                        book("The Real Title")) == [("Cora Vale",)]


def test_a_kepub_beside_the_epub(admin_client, clean, folder):
    """calibre keeps one there and Grimmory says nothing about it."""
    (folder / "books/Ada North/The Salt Bridge/The Salt Bridge.kepub").write_bytes(b"a kepub")
    upload(admin_client)
    assert start(admin_client, folder).status_code == 202
    formats = library_rows("SELECT d.format FROM data d JOIN books b ON b.id = d.book JOIN books_authors_link l ON "
                           "l.book = b.id JOIN authors a ON a.id = l.author WHERE a.name = 'Ada North' ORDER BY 1")
    assert formats == [("EPUB",), ("EPUB",), ("KEPUB",)]
    before = library_rows("SELECT COUNT(*) FROM data")
    start(admin_client, folder)
    assert library_rows("SELECT COUNT(*) FROM data") == before


def test_a_place_only_a_kobo_knows(admin_client, clean, folder, api_app):
    """Grimmory keeps the chapter's file and how far into it, without a CFI."""
    dump = DUMP.read_text(encoding="utf-8")
    row = "(5,3,2,'epubcfi(/6/4!/4/6/1:0)','c2.xhtml',20,'2026-12-26 11:54:54',NULL,NULL)"
    assert row in dump
    upload(admin_client, dump.replace(row, "(5,3,2,NULL,'c2.xhtml',40,'2026-12-26 11:54:54',NULL,50)").encode())
    assert start(admin_client, folder).status_code == 202
    client = api_app.test_client()
    login(client, "leo", "Leo#12345")
    opened = client.get("/api/v1/books/{}/reader?format=EPUB".format(book("The Glass Harbour"))).get_json()["start"]
    assert opened["cfi"].startswith("epubcfi(/6/4") and opened["cfi"] != "epubcfi(/6/4!/4/2/1:0)"


def test_the_shelf_for_the_kobo(admin_client, clean, folder):
    """Grimmory sends a Kobo the books of the shelf it calls Kobo and no others."""
    from cps import ub
    dump = DUMP.read_text(encoding="utf-8")
    assert "(4,2,'Beach reads'" in dump
    upload(admin_client, dump.replace("(4,2,'Beach reads'", "(4,2,'Kobo'").encode())
    assert start(admin_client, folder).status_code == 202
    shelves = ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == user("mia").id)
    assert {s.name for s in shelves if s.kobo_sync} == {"Kobo"}
    assert (user("mia").kobo_only_shelves_sync, user("leo").kobo_only_shelves_sync) == (1, 0)


def test_reading_time_and_bookmarks(moved, api_app):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation, ReadingSession
    row = ub.session.query(ReadingSession).filter(ReadingSession.user_id == user("mia").id).one()
    assert (row.book_id, row.source, row.seconds, str(row.started), row.start_percent, row.end_percent) == (
        book("The Glass Harbour"), "web", 1800, "2026-12-20 20:00:00", 20, 41.5)
    mark = ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.kind == "bookmark").one()
    assert (mark.cfi, mark.text, mark.book_id) == ("epubcfi(/6/6!/4/12/1:0)", "Where I was", book("The Glass Harbour"))
    assert (moved["sessions"], moved["bookmarks"], moved["left_out"]["bookmarks"]) == (1, 1, 1)   # one in a PDF
    assert "reading_sessions" not in moved["left_out"]
    client = api_app.test_client()
    login(client, "mia", "Mia#12345")
    assert client.get("/api/v1/reading-stats").get_json()["total_seconds"] == 1800


def test_reading_time_that_koreader_brought_already(admin_client, clean, folder):
    """Somebody who has set KOReader up again before the second move has its history here."""
    from datetime import datetime
    from cps import ub
    from cps.progress_syncing.models import ReadingSession
    upload(admin_client)
    start(admin_client, folder)
    ub.session.query(ReadingSession).delete()
    ub.session.add(ReadingSession(user_id=user("mia").id, book_id=book("The Glass Harbour"), source="koreader", key="a" * 32 + ":1798228200",
                                  started=datetime(2026, 12, 20, 20, 10), ended=datetime(2026, 12, 20, 20, 40), seconds=1700))
    ub.session.commit()
    upload(admin_client)
    start(admin_client, folder)
    assert [s.source for s in ub.session.query(ReadingSession)] == ["koreader"]


def test_a_page_number_is_from_an_e_reader(tmp_path):
    from cps.migration.grimmory import read
    dump = tmp_path / "dump.sql"
    text = open(DUMP, encoding="utf-8").read()
    assert "21.5,'a','b'" in text
    dump.write_text(text.replace("21.5,'a','b'", "21.5,'84','120'"), encoding="utf-8")
    assert [s.source for s in read(str(dump)).sessions] == ["koreader"]


def test_adult_or_child_is_the_admins_choice(admin_client, clean, folder):
    """Leo saw one library there and mia all of them."""
    from cps import ub
    upload(admin_client)
    people = {p["id"]: {"account": p["account"], "child": p["name"] != "leo"} for p in admin_client.get(URL).get_json()["people"]}
    assert admin_client.post(URL + "/start", json={"folder": str(folder), "people": people}).status_code < 300
    accounts = {a["name"]: a["child"] for a in admin_client.get(URL).get_json()["report"]["accounts"]}
    assert accounts == {"admin": False, "mia": True, "leo": False}
    seen = {i for (i,) in ub.session.query(ub.LibraryAccess.library_id).filter(ub.LibraryAccess.user_id == user("mia").id)}
    assert seen == {i for (i,) in ub.session.query(ub.Library.id).filter(ub.Library.owner_id.is_(None))} and len(seen) == 2


def test_a_child_gets_the_only_library(admin_client, clean, folder):
    from cps.migration import importer, model
    source = model.Source(app="grimmory", libraries=[model.Library(id="1", name="All")], users=[model.User(id="7", name="kim")])
    run = lambda child: importer._Run(source, str(folder), {"7": {"account": "new", "child": child}}, None, lambda share: None, lambda: False)
    adults = run(False)
    adults.make_libraries()
    assert adults.libraries == {}
    children = run(True)
    children.make_libraries()
    assert set(children.libraries) == {"1"}


def test_a_shelf_of_books_being_read_leaves_out_given_up_ones():
    """A book given up halfway still has its place, so CWA counts it as being read."""
    from cps.migration import grimmory, model
    shelves = [model.Shelf(id=name, user="2", name=name, books=[]) for name in ("Paused", "Abandoned", "Won't read")]
    reading = [{"book_id": str(n), "read_status": state} for n, state in enumerate(("READING", "PAUSED", "ABANDONED", "WONT_READ"))]
    rules = grimmory._Rules("2", shelves, {}, reading, {str(n) for n in range(4)})
    left_out = lambda *states: {r["value"] for r in rules._readStatus("includes_any", states, None)["rules"] if r["operator"] == "not_equal"}
    on = lambda *names: {grimmory._on_shelf(name, True)["value"] for name in names}
    assert left_out("READING") == on("Paused", "Abandoned", "Won't read")
    # Asked for as well, they are matched by their own shelf.
    both = rules._readStatus("includes_any", ("READING", "ABANDONED"), None)
    assert both["condition"] == "OR" and len(both["rules"]) == 2
    assert {r["value"] for r in both["rules"][0]["rules"] if r["operator"] == "not_equal"} == on("Paused", "Won't read")


def test_no_checksums_are_asked_for_without_koreader_sync(admin_client, clean, folder, monkeypatch):
    """Their table is only there with the sync on, so asking for them filled the log with errors."""
    from cps import ub
    from cps.progress_syncing import web_reader
    from cps.progress_syncing.checksums import manager
    asked = []
    monkeypatch.setattr(manager, "get_checksum_history", lambda *args: asked.append(args) or [])
    monkeypatch.setattr(web_reader, "is_koreader_sync_enabled", lambda: False)
    mark = ub.KoboBookmark(progress_percent=40.0)
    web_reader._cfi_of_percentage(user("admin").id, 1, "none.epub", mark)
    assert asked == []
    monkeypatch.setattr(web_reader, "is_koreader_sync_enabled", lambda: True)
    web_reader._cfi_of_percentage(user("admin").id, 1, "none.epub", mark)
    assert len(asked) == 1
