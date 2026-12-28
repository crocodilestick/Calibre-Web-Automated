# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's reader: GET /books/:id/reader and PUT /books/:id/reader/position."""

import pytest

from cps import ub

from conftest import login, user_id

pytestmark = pytest.mark.unit

CFI = "epubcfi(/6/8!/4/2,/2/1:0,/2/1:12)"


@pytest.fixture
def clean_bookmarks(api_app):
    yield
    ub.session.query(ub.Bookmark).delete()
    # Saving a place also writes the Kobo reading state; later tests read it as progress.
    ub.session.query(ub.KoboBookmark).delete()
    ub.session.query(ub.KoboReadingState).delete()
    ub.session.commit()


def test_open_picks_the_epub_and_starts_fresh(admin_client, clean_bookmarks):
    body = admin_client.get("/api/v1/books/2/reader").get_json()
    assert body["format"] == "EPUB"
    assert body["formats"] == ["EPUB", "PDF"]
    assert body["file_url"] == "/show/2/epub/book.epub"
    assert body["kind"] == "flow"
    assert body["start"] == {"source": "none"}
    assert body["can_save"] is True
    assert body["authors"] == ["Frank Herbert"]


def test_saved_place_comes_back_as_the_start(admin_client, clean_bookmarks):
    resp = admin_client.put("/api/v1/books/1/reader/position", json={"format": "epub", "cfi": CFI, "fraction": 0.25})
    assert resp.status_code == 204
    start = admin_client.get("/api/v1/books/1/reader").get_json()["start"]
    assert (start["cfi"], start["source"], start["others"]) == (CFI, "web", [])
    assert "device" not in start  # the browser's own place: "this browser"
    assert start["at"]
    mark = ub.session.query(ub.Bookmark).filter_by(user_id=user_id(ub, "admin"), book_id=1).one()
    assert (mark.format, mark.bookmark_key) == ("EPUB", CFI)
    assert mark.last_modified is not None


def test_saving_replaces_the_previous_place(admin_client, clean_bookmarks):
    for cfi in (CFI, "epubcfi(/6/10!/4/2/1:0)"):
        admin_client.put("/api/v1/books/1/reader/position", json={"format": "EPUB", "cfi": cfi})
    rows = ub.session.query(ub.Bookmark).filter_by(user_id=user_id(ub, "admin"), book_id=1).all()
    assert [r.bookmark_key for r in rows] == ["epubcfi(/6/10!/4/2/1:0)"]


def test_places_are_per_user(client, clean_bookmarks):
    login(client, "admin")
    client.put("/api/v1/books/1/reader/position", json={"format": "EPUB", "cfi": CFI})
    client.post("/api/v1/auth/logout")
    login(client, "reader")
    assert client.get("/api/v1/books/1/reader").get_json()["start"] == {"source": "none"}


@pytest.mark.parametrize("body, code", [
    ({"format": "EPUB", "cfi": "javascript:alert(1)"}, "invalid_cfi"),
    ({"format": "EPUB"}, "invalid_cfi"),
    ({"format": "EPUB", "cfi": "epubcfi(" + "/2" * 3000 + ")"}, "invalid_cfi"),
    ({"format": "EPUB", "cfi": CFI, "fraction": 1.5}, "invalid_fraction"),
    ({"format": "EPUB", "cfi": CFI, "fraction": "half"}, "invalid_fraction"),
    ({"format": "EPUB", "cfi": CFI, "fraction": True}, "invalid_fraction"),
])
def test_bad_positions_are_refused(admin_client, clean_bookmarks, body, code):
    resp = admin_client.put("/api/v1/books/1/reader/position", json=body)
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == code
    assert ub.session.query(ub.Bookmark).count() == 0


def test_pdf_place_is_a_page(admin_client, clean_bookmarks):
    body = admin_client.get("/api/v1/books/4/reader").get_json()
    assert (body["format"], body["kind"], body["file_url"]) == ("PDF", "page", "/read/4/pdf?viewer=1")
    assert body["can_download"] is True
    save = lambda place: admin_client.put("/api/v1/books/4/reader/position",
                                          json={"format": "pdf", "cfi": place, "fraction": 0.5}).status_code
    assert save("page:12") == 204
    assert admin_client.get("/api/v1/books/4/reader").get_json()["start"]["cfi"] == "page:12"
    assert [save(p) for p in ("page:0", "page:", "time:3", CFI)] == [400] * 4


def test_missing_format_and_book(admin_client):
    assert admin_client.get("/api/v1/books/1/reader?format=kepub").get_json()["error"]["code"] == "format_not_found"
    assert admin_client.get("/api/v1/books/999/reader").status_code == 404


def test_hidden_book_is_not_found(reader_client):
    # "reader" has the Private tag denied, which hides Secret Diary.
    assert reader_client.get("/api/v1/books/5/reader").status_code == 404
    assert reader_client.put("/api/v1/books/5/reader/position",
                             json={"format": "EPUB", "cfi": CFI}).status_code == 404


def test_without_the_viewer_role_reading_is_forbidden(client, api_app):
    from cps import constants
    user = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    saved = user.role
    user.role = constants.ROLE_DOWNLOAD
    ub.session.commit()
    try:
        login(client, "reader")
        assert client.get("/api/v1/books/1/reader").status_code == 403
    finally:
        user.role = saved
        ub.session.commit()


def test_signed_out_is_401(client):
    assert client.get("/api/v1/books/1/reader").status_code == 401
    assert client.put("/api/v1/books/1/reader/position", json={"format": "EPUB", "cfi": CFI}).status_code == 401


# ---- places from other devices ----------------------------------------------

@pytest.fixture
def kosync_on(api_app, monkeypatch):
    from cps.progress_syncing import web_reader
    from cps.progress_syncing.models import KOSyncProgress
    monkeypatch.setattr(web_reader, "is_koreader_sync_enabled", lambda: True)
    yield KOSyncProgress
    ub.session.query(KOSyncProgress).delete()
    ub.session.commit()


def _device_place(model, user, when, device="Readest (Android)", pct=17.6):
    ub.session.add(model(user_id=user, document="1", progress="/body/DocFragment[999]/body/p[1]/text().0",
                         percentage=pct, device=device, device_id="dev-1", timestamp=when))
    ub.session.commit()


def test_newer_device_place_wins_and_names_the_app(admin_client, clean_bookmarks, kosync_on):
    from datetime import datetime, timedelta, timezone
    admin_client.put("/api/v1/books/1/reader/position", json={"format": "EPUB", "cfi": CFI, "fraction": 0.01})
    _device_place(kosync_on, user_id(ub, "admin"), datetime.now(timezone.utc) + timedelta(minutes=5))
    start = admin_client.get("/api/v1/books/1/reader").get_json()["start"]
    assert start["source"] == "koreader"
    assert start["device"] == "Readest (Android)"
    assert start["percentage"] == 17.6
    assert start["fraction"] == pytest.approx(0.176)
    assert [o["source"] for o in start["others"]] == ["web"]
    assert start["others"][0]["cfi"] == CFI


def test_older_device_place_is_offered_after_the_browser_place(admin_client, clean_bookmarks, kosync_on):
    from datetime import datetime, timedelta, timezone
    _device_place(kosync_on, user_id(ub, "admin"), datetime.now(timezone.utc) - timedelta(hours=2), device="")
    admin_client.put("/api/v1/books/1/reader/position", json={"format": "EPUB", "cfi": CFI})
    start = admin_client.get("/api/v1/books/1/reader").get_json()["start"]
    assert start["source"] == "web"
    (other,) = start["others"]
    assert other["source"] == "koreader"
    assert "device" not in other  # no name sent: the reader says "KOReader"


# ---- MOBI, AZW3, FB2 and CBZ ------------------------------------------------

@pytest.fixture
def format_books(api_app):
    """make(title, {FORMAT: bytes}) -> id of a disposable book with real files."""
    import reader_books
    made = []

    def make(title, files):
        made.append(reader_books.make_book(title, files))
        return made[-1]

    yield make
    for book_id in made:
        reader_books.remove_book(book_id)


@pytest.mark.parametrize("fmt", ["MOBI", "AZW3", "FB2", "CBZ"])
def test_other_ebook_formats_open_in_the_web_reader(admin_client, format_books, fmt):
    import reader_books
    data = reader_books.BUILDERS[fmt]()
    book_id = format_books("Only " + fmt, {fmt: data})
    resp = admin_client.get("/api/v1/books/{}/reader".format(book_id))
    assert resp.status_code == 200
    body = resp.get_json()
    ext = fmt.lower()
    assert (body["format"], body["formats"]) == (fmt, [fmt])
    # foliate tells FB2 and CBZ apart by the file name, so the URL must end in the extension.
    assert body["file_url"] == "/show/{}/{}/book.{}".format(book_id, ext, ext)
    served = admin_client.get(body["file_url"])
    assert served.status_code == 200
    assert served.data == data


def test_the_best_format_is_picked_and_the_rest_can_be_asked_for(admin_client, format_books):
    import reader_books
    book_id = format_books("Many Formats", {"CBZ": reader_books.cbz_bytes(1), "MOBI": reader_books.mobi_bytes(),
                                            "PDF": b"%PDF-1.4", "AZW3": reader_books.azw3_bytes()})
    body = admin_client.get("/api/v1/books/{}/reader".format(book_id)).get_json()
    assert body["format"] == "AZW3"
    assert body["formats"] == ["AZW3", "MOBI", "CBZ", "PDF"]
    assert admin_client.get("/api/v1/books/{}/reader?format=mobi".format(book_id)).get_json()["format"] == "MOBI"
    assert admin_client.get("/api/v1/books/{}/reader?format=pdf".format(book_id)).get_json()["kind"] == "page"


def test_a_format_nothing_reads_is_refused(admin_client, format_books):
    book_id = format_books("Only DOCX", {"DOCX": b"PK"})
    resp = admin_client.get("/api/v1/books/{}/reader".format(book_id))
    assert (resp.status_code, resp.get_json()["error"]["code"]) == (422, "unsupported_format")


@pytest.mark.parametrize("fmt", ["CBR", "CBT", "CB7"])
def test_comic_archives_come_as_a_cbz(admin_client, format_books, fmt):
    import io
    import shutil
    import zipfile
    import reader_books
    if fmt == "CBR" and not (shutil.which("unrar") or shutil.which("unar")):
        pytest.skip("needs unrar or unar")
    book_id = format_books("Comic " + fmt, {fmt: getattr(reader_books, fmt.lower() + "_bytes")(12)})
    url = admin_client.get("/api/v1/books/{}/reader".format(book_id)).get_json()["file_url"]
    assert url.endswith("/{}/book.cbz".format(fmt.lower()))
    served = admin_client.get(url)
    assert served.status_code == 200, served.get_data(as_text=True)
    with zipfile.ZipFile(io.BytesIO(served.data)) as pages:
        assert pages.namelist() == ["{:05d}.png".format(n) for n in range(1, 13)]
        assert [pages.read(n) for n in pages.namelist()] == [data for __, data in reader_books._pages(12)]
    assert admin_client.get(url, headers={"If-None-Match": served.headers["ETag"]}).status_code == 304


def test_a_broken_comic_archive_says_so(admin_client, format_books):
    book_id = format_books("Broken CBR", {"CBR": b"nothing like an archive"})
    resp = admin_client.get("/api/v1/books/{}/reader/file/cbr/book.cbz".format(book_id))
    assert (resp.status_code, resp.get_json()["error"]["code"]) == (422, "unreadable_file")


def test_text_becomes_paragraphs_and_chapters(admin_client, format_books):
    import xml.etree.ElementTree as ET
    import reader_books
    book_id = format_books("Text & Co", {"TXT": reader_books.txt_bytes()})
    body = admin_client.get("/api/v1/books/{}/reader".format(book_id)).get_json()
    tree = ET.fromstring(admin_client.get(body["file_url"]).data)
    ns = {"f": "http://www.gribuser.ru/xml/fictionbook/2.0"}
    assert tree.findtext(".//f:book-title", namespaces=ns) == "Text & Co"
    sections = tree.findall("./f:body/f:section", ns)
    assert [s.findtext("f:title/f:p", namespaces=ns) for s in sections] == ["Chapter 1", "Chapter 2: Later"]
    paragraphs = [p.text for p in sections[0].findall("f:p", ns)]
    # the wrapped lines are one paragraph again, in the right encoding
    assert len(paragraphs) == 12 and paragraphs[0].count("caf\u00e9") == 3 and paragraphs[0].endswith("The end of it.")


@pytest.mark.parametrize("data, lines", [
    (b"\xef\xbb\xbfOne\nTwo\n", ["One", "Two"]),
    ("Eins & <Zwei>\x07".encode("utf-16"), ["Eins & <Zwei>"]),
    (b"", []),
])
def test_odd_texts(data, lines):
    import xml.etree.ElementTree as ET
    from cps.reader_files import text_to_fb2
    tree = ET.fromstring(text_to_fb2(data, "T"))
    assert [p.text for p in tree.iter("{http://www.gribuser.ru/xml/fictionbook/2.0}p") if p.text] == lines


def test_audio_place_is_a_time(admin_client, format_books, clean_bookmarks):
    book_id = format_books("Audio", {"MP3": b"ID3"})
    url = "/api/v1/books/{}/reader".format(book_id)
    body = admin_client.get(url).get_json()
    assert (body["kind"], body["file_url"]) == ("audio", "/show/{}/mp3/book.mp3".format(book_id))
    assert admin_client.put(url + "/position", json={"format": "mp3", "cfi": "time:73.5", "fraction": 0.1}).status_code == 204
    assert admin_client.get(url).get_json()["start"]["cfi"] == "time:73.5"
    # CWA 4 kept bare seconds
    mark = ub.session.query(ub.Bookmark).filter_by(book_id=book_id).one()
    mark.bookmark_key = "120"
    ub.session.commit()
    assert admin_client.get(url).get_json()["start"]["cfi"] == "time:120.0"


def test_an_old_comic_page_number_is_not_a_place(admin_client, format_books, clean_bookmarks):
    import reader_books
    book_id = format_books("Old CBZ", {"CBZ": reader_books.cbz_bytes(1)})
    ub.session.add(ub.Bookmark(user_id=user_id(ub, "admin"), book_id=book_id, format="CBZ", bookmark_key="2"))
    ub.session.commit()
    assert admin_client.get("/api/v1/books/{}/reader".format(book_id)).get_json()["start"] == {"source": "none"}


@pytest.mark.parametrize("fmt", ["MOBI", "AZW3"])
def test_drm_protected_kindle_files_are_refused(admin_client, format_books, fmt):
    import reader_books
    book_id = format_books("Locked " + fmt, {fmt: reader_books.with_drm(reader_books.BUILDERS[fmt]())})
    resp = admin_client.get("/api/v1/books/{}/reader".format(book_id))
    assert resp.status_code == 422
    assert resp.get_json()["error"]["code"] == "drm_protected"
    assert "DRM" in resp.get_json()["error"]["message"]


def test_drm_check_leaves_odd_files_to_the_reader(tmp_path):
    from cps.api.reader import _mobi_encrypted
    short = tmp_path / "short.mobi"
    short.write_bytes(b"BOOKMOBI")
    assert _mobi_encrypted(str(short)) is False
    assert _mobi_encrypted(str(tmp_path / "missing.mobi")) is False


def test_places_in_other_formats_are_kept_per_format_and_stay_off_koreader(admin_client, format_books, kosync_on):
    import reader_books
    book_id = format_books("Saved FB2", {"FB2": reader_books.fb2_bytes(), "CBZ": reader_books.cbz_bytes(2)})
    fb2_place, cbz_place = "epubcfi(/6/4!/4/2/1:0)", "epubcfi(/6/2!/4)"
    assert admin_client.put("/api/v1/books/{}/reader/position".format(book_id),
                            json={"format": "fb2", "cfi": fb2_place, "fraction": 0.4}).status_code == 204
    assert admin_client.put("/api/v1/books/{}/reader/position".format(book_id),
                            json={"format": "cbz", "cfi": cbz_place, "fraction": 0.5}).status_code == 204
    fb2 = admin_client.get("/api/v1/books/{}/reader?format=fb2".format(book_id)).get_json()["start"]
    cbz = admin_client.get("/api/v1/books/{}/reader?format=cbz".format(book_id)).get_json()["start"]
    assert (fb2["cfi"], fb2["source"]) == (fb2_place, "web")
    assert (cbz["cfi"], cbz["source"]) == (cbz_place, "web")
    # The read status follows the newest save; KOReader never gets a place for these files.
    read = ub.session.query(ub.ReadBook).filter_by(user_id=user_id(ub, "admin"), book_id=book_id).one()
    assert read.read_status == ub.ReadBook.STATUS_IN_PROGRESS
    assert ub.session.query(kosync_on).filter(kosync_on.document == str(book_id)).count() == 0


def test_a_place_from_another_file_of_the_book_is_not_the_kobos(admin_client, format_books, kosync_on):
    """Reading saves the percentage on the Kobo bookmark too; who wrote it is what the reader says."""
    from datetime import datetime, timedelta, timezone
    import reader_books
    book_id = format_books("Two files", {"FB2": reader_books.fb2_bytes(), "CBZ": reader_books.cbz_bytes(2)})
    url = "/api/v1/books/{}/reader".format(book_id)
    admin_client.put(url + "/position", json={"format": "fb2", "cfi": "epubcfi(/6/4!/4/2/1:0)", "fraction": 0.4})
    start = admin_client.get(url + "?format=cbz").get_json()["start"]
    assert (start["source"], start["fraction"]) == ("web", pytest.approx(0.4))
    # The Kobo reads on.
    state = ub.session.query(ub.KoboReadingState).filter_by(user_id=user_id(ub, "admin"), book_id=book_id).one()
    state.current_bookmark.progress_percent = 60
    later = datetime.now(timezone.utc) + timedelta(minutes=5)
    state.current_bookmark.last_modified = later
    ub.session.commit()
    assert admin_client.get(url + "?format=cbz").get_json()["start"]["source"] == "kobo"
    # Or KOReader did, which stamps both.
    ub.session.query(ub.KoboBookmark).filter_by(id=state.current_bookmark.id).update({"last_modified": later})
    ub.session.add(kosync_on(user_id=user_id(ub, "admin"), document=str(book_id), progress="x", percentage=60,
                             device="Boox", device_id="dev-1", timestamp=later))
    ub.session.commit()
    start = admin_client.get(url + "?format=cbz").get_json()["start"]
    assert (start["source"], start["device"]) == ("koreader", "Boox")


def test_opening_a_pdf_counts_as_one_read(admin_client, api_app, monkeypatch, format_books):
    import cwa_db
    import reader_books
    logged = []
    monkeypatch.setattr(cwa_db.CWA_DB, "log_activity", lambda self, **kw: logged.append(kw["event_type"]))
    book_id = format_books("One read", {"PDF": reader_books.text_pdf_bytes(1)})
    body = admin_client.get("/api/v1/books/{}/reader".format(book_id)).get_json()
    assert admin_client.get(body["file_url"]).status_code == 200
    assert logged == ["READ"]
    assert body["user_id"] == user_id(ub, "admin")
