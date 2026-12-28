# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A library on Google Drive: reading, editing, converting and deleting its books, against the
stand-in for Drive's API in fake_drive.py."""

import io
import os
import shutil
from datetime import datetime, timezone

import pytest

import fake_drive

JPEG = b"\xff\xd8drive cover"


@pytest.fixture
def drive(api_app, monkeypatch, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import scoped_session, sessionmaker
    from cps import config, gdriveutils
    engine = create_engine("sqlite:///{}".format(tmp_path / "gdrive.db"))
    gdriveutils.Base.metadata.create_all(engine)
    monkeypatch.setattr(gdriveutils, "session", scoped_session(sessionmaker(autoflush=False, bind=engine)))
    monkeypatch.setattr(gdriveutils, "_uploaded_db_note", lambda: str(tmp_path / "uploaded.md5"))
    fake = fake_drive.FakeDrive()
    fake.add("Books", fake.root, fake_drive.FOLDER)
    instance = gdriveutils.Gdrive
    monkeypatch.setattr(instance, "_instance", type("Signed", (), {"drive": fake_drive.connect(fake)})(),
                        raising=False)
    monkeypatch.setattr(gdriveutils, "is_gdrive_ready", lambda: True)
    monkeypatch.setattr(config, "config_use_google_drive", True)
    monkeypatch.setattr(config, "config_google_drive_folder", "Books")
    # The upload after an edit empties the local folder; keep it away from the other tests' files.
    kept = str(tmp_path / "kept")
    os.makedirs(kept)
    for name in os.listdir(config.config_calibre_dir):
        if os.path.isdir(os.path.join(config.config_calibre_dir, name)):
            shutil.move(os.path.join(config.config_calibre_dir, name), os.path.join(kept, name))
    yield fake
    gdriveutils.session.remove()
    engine.dispose()
    for name in os.listdir(kept):
        shutil.move(os.path.join(kept, name), os.path.join(config.config_calibre_dir, name))


@pytest.fixture
def make_book(api_app, drive):
    from sqlalchemy import func
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    s = calibre_db.session
    made = []

    def make(title, author, author_sort=None, folder=None, content=b"epub"):
        now = datetime.now(timezone.utc)
        last, _, first = author.rpartition(" ")
        sort = "{}, {}".format(first, last)
        book = db.Books(title, title, author_sort or sort, now, datetime(2000, 1, 1), 1.0, now, "x/x", 1, [], [])
        s.add(book)
        s.flush()
        book.path = "{}/{} ({})".format(folder or author, title, book.id)
        book.authors.append(s.query(db.Authors).filter(func.lower(db.Authors.name) == author.lower()).first()
                            or db.Authors(author, sort))
        book.languages.append(s.query(db.Languages).filter(db.Languages.lang_code == "eng").one())
        s.add(db.Data(book.id, "EPUB", len(content), title))
        s.commit()
        drive.put("Books/{}/{}.epub".format(book.path, title), content)
        drive.put("Books/{}/cover.jpg".format(book.path), JPEG)
        made.append(book.id)
        return book.id

    yield make
    s.rollback()
    for book_id in made:
        book = s.query(db.Books).filter(db.Books.id == book_id).first()
        if book:
            book.authors, book.languages, book.tags, book.series = [], [], [], []
            s.flush()
            for table in (db.Data, db.Comments, db.Identifiers):
                s.query(table).filter(table.book == book_id).delete()
            s.query(db.Books).filter(db.Books.id == book_id).delete()
            s.commit()
            s.expire_all()


def _files(drive, book_id):
    """The names of a book's files on Drive, looked up where the library says they are."""
    from cps import calibre_db, db
    calibre_db.session.expire_all()
    book = calibre_db.session.query(db.Books).filter(db.Books.id == book_id).one()
    start = "Books/{}/".format(book.path)
    names = sorted(p[len(start):] for p in drive.tree() if p.startswith(start))
    assert all(d.name + "." + d.format.lower() in names for d in book.data), (book.path, sorted(drive.tree()))
    return names


def _patch(client, book_id, **fields):
    resp = client.patch("/api/v1/books/{}".format(book_id), json=fields)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def test_cover_and_download_come_from_drive(admin_client, drive, make_book):
    content = bytes(range(256)) * 10000     # more than one piece
    book_id = make_book("It's a \"Drive\" Book", "Dora O'Drive", content=content)
    assert admin_client.get("/cover/{}/og".format(book_id)).data == JPEG
    assert admin_client.get("/show/{}/epub".format(book_id)).data == content
    assert admin_client.get("/download/{}/epub/x.epub".format(book_id)).data == content


def test_a_new_title_and_author_move_the_book_on_drive(admin_client, drive, make_book):
    book_id = make_book("Drive Title", "Dora Drive")
    other = make_book("Drive Other", "Dora Drive")
    _patch(admin_client, book_id, title="Drive Title Two")
    assert _files(drive, book_id) == ["Drive Title Two - Dora Drive.epub", "cover.jpg"]
    _patch(admin_client, book_id, authors=["Nina New"])
    assert _files(drive, book_id) == ["Drive Title Two - Nina New.epub", "cover.jpg"]
    assert _files(drive, other) == ["Drive Other.epub", "cover.jpg"]
    _patch(admin_client, other, authors=["Nina New"])
    assert _files(drive, other) == ["Drive Other - Nina New.epub", "cover.jpg"]
    assert not [p for p in drive.tree() if "Dora" in p]
    assert drive.tree()["Books/metadata.db"].startswith(b"SQLite format 3")


def test_a_new_spelling_of_the_author_keeps_every_book(admin_client, drive, make_book):
    edited = make_book("Drive One", "carla case")
    alike = make_book("Drive Two", "carla case")
    by_hand = make_book("Drive Three", "carla case", author_sort="Case-Smith, C.")
    _patch(admin_client, edited, authors=["Carla Case"])
    assert _files(drive, edited) == ["Drive One - Carla Case.epub", "cover.jpg"]
    assert _files(drive, alike) == ["Drive Two - Carla Case.epub", "cover.jpg"]
    assert _files(drive, by_hand) == ["Drive Three - Carla Case.epub", "cover.jpg"]
    assert not [p for p in drive.tree() if "carla" in p]


def test_a_folder_in_the_old_spelling_is_not_deleted_with_the_book(admin_client, drive, make_book):
    """The author already has the new spelling, and only the folder of the only book has not."""
    book_id = make_book("Drive Alone", "Olga Old", folder="olga old")
    _patch(admin_client, book_id, title="Drive Alone Two")
    assert _files(drive, book_id) == ["Drive Alone Two - Olga Old.epub", "cover.jpg"]


def test_an_edit_leaves_no_job_that_must_fail(admin_client, drive, make_book, monkeypatch):
    """The worker rewrites files in the library folder, and this library has none there."""
    from cps import editbooks
    logs = []
    monkeypatch.setattr(editbooks, "_write_metadata_change_log", lambda *a: logs.append(a))
    _patch(admin_client, make_book("Drive Log", "Lena Log"), tags=["Drive tag"], series="Drive series")
    assert logs == []


def test_a_new_cover_goes_to_drive(admin_client, drive, make_book):
    from PIL import Image
    book_id = make_book("Drive Cover", "Cora Cover")
    picture = io.BytesIO()
    Image.new("RGB", (60, 90), "red").save(picture, "JPEG")
    resp = admin_client.post("/api/v1/books/{}/cover".format(book_id),
                             data={"cover": (io.BytesIO(picture.getvalue()), "red.jpg")})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    covers = [c for p, c in drive.tree().items() if p.endswith("cover.jpg")]
    assert len(covers) == 1 and covers[0] != JPEG


def test_deleting_moves_the_book_to_the_bin(admin_client, drive, make_book):
    book_id = make_book("Drive Gone", "Gina Gone")
    make_book("Drive Stays", "Gina Gone")
    assert admin_client.delete("/api/v1/books/{}".format(book_id)).status_code == 204
    assert [p for p in drive.tree() if p.endswith(".epub")] \
        == [p for p in drive.tree() if "Drive Stays" in p and p.endswith(".epub")] != []


def _on_drive(drive, sql):
    """What a calibre that opens the library from Google Drive reads."""
    import sqlite3
    import tempfile
    from contextlib import closing
    assert [p for p in drive.tree() if p.startswith("Books/metadata.db")] == ["Books/metadata.db"]
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "metadata.db")
        with open(path, "wb") as f:
            f.write(drive.tree()["Books/metadata.db"])
        with closing(sqlite3.connect(path)) as con:
            assert con.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            return [row[0] for row in con.execute(sql)]


def test_the_uploaded_library_has_the_newest_edit(admin_client, drive, make_book):
    drive.put("Books/metadata.db-wal", b"left by an older version")
    book_id = make_book("Drive Fresh", "Fay Fresh")
    _patch(admin_client, book_id, title="Drive Fresh Two")
    assert "Drive Fresh Two" in _on_drive(drive, "SELECT title FROM books")


def test_a_change_on_drive_is_taken_over_and_our_own_is_not(admin_client, client, drive, make_book, monkeypatch):
    import sqlite3
    import tempfile
    from contextlib import closing
    from cps import calibre_db, config, db, gdriveutils
    book_id = make_book("Drive Watch", "Wanda Watch")
    _patch(admin_client, book_id, title="Drive Watch Two")
    monkeypatch.setattr(config, "config_google_drive_watch_changes_response", {"id": "x"})
    monkeypatch.setattr(calibre_db, "reconnect_db", lambda *a: None)
    on_drive = next(f for f in drive.files.values() if f.title == "metadata.db")
    monkeypatch.setattr(gdriveutils, "getChangeById", lambda *a: {"deleted": False, "file": drive._out(on_drive)})
    downloads, download = [], gdriveutils.downloadFile
    monkeypatch.setattr(gdriveutils, "downloadFile", lambda *a: downloads.append(a) or download(*a))

    def notify():
        client.post("/gdrive/watch/callback", json={"id": "1"}, headers={
            "X-Goog-Channel-Token": "target=calibreweb-watch_files", "X-Goog-Resource-State": "change"})
        calibre_db.session.expire_all()
        calibre_db.session.rollback()
        return calibre_db.session.query(db.Books).filter(db.Books.id == book_id).one().author_sort

    notify()
    assert downloads == []

    with tempfile.TemporaryDirectory() as folder:       # an edit in calibre on another computer
        path = os.path.join(folder, "metadata.db")
        with open(path, "wb") as f:
            f.write(on_drive.content)
        with closing(sqlite3.connect(path)) as con:
            con.execute("DROP TRIGGER IF EXISTS books_update_trg")
            con.execute("UPDATE books SET author_sort = 'From Calibre' WHERE id = ?", (book_id,))
            con.commit()
        with open(path, "rb") as f:
            on_drive.content = f.read()
    assert notify() == "From Calibre"
    assert len(downloads) == 1


def test_a_background_process_finds_the_files_without_the_folder_cache(admin_client, drive, make_book, monkeypatch):
    from cps import gdriveutils
    make_book("Drive Worker", "Will Worker")
    with monkeypatch.context() as m:
        m.setattr(gdriveutils, "session", None)
        path = next(p for p in drive.tree() if "Drive Worker" in p and p.endswith(".epub"))
        _, author, folder, name = path.split("/")
        assert gdriveutils.getFileFromEbooksFolder(author + "/" + folder, name)["title"] == name
        assert gdriveutils.getFileFromEbooksFolder("No One/" + folder, name) is None


def test_fetched_metadata_moves_the_book(admin_client, drive, make_book):
    from types import SimpleNamespace
    from cps import calibre_db, metadata_helper
    book_id = make_book("Drive Fetch", "Fred Fetch")
    found = SimpleNamespace(title="Drive Fetch: A Novel", authors=["Fred Fetch", "Second Name"], description=None,
                            publisher="Drive House")
    assert metadata_helper._apply_metadata_to_book(calibre_db.get_book(book_id), found, calibre_db, smart=False,
                                                   settings={})
    assert "cover.jpg" in _files(drive, book_id)
    assert any("Drive Fetch_ A Novel" in p for p in drive.tree())


def test_converting_a_book_adds_the_new_format(api_app, drive, make_book, monkeypatch):
    from cps import config, helper
    from cps.tasks import convert
    book_id = make_book("Drive Convert", "Cleo Convert")

    def to_mobi(self, file_path, output, old, new, has_cover):
        assert open(file_path + old, "rb").read() == b"epub"
        with open(output, "wb") as f:
            f.write(b"mobi")
        return 0, None
    monkeypatch.setattr(convert.TaskConvert, "_convert_calibre", to_mobi)
    monkeypatch.setattr(type(config), "config_converterpath", property(lambda self: __file__))
    tasks = []
    monkeypatch.setattr(helper.WorkerThread, "add", lambda user, task, hidden=False: tasks.append(task))
    with api_app.test_request_context():
        assert helper.convert_book_format(book_id, config.get_book_path(), "EPUB", "MOBI", "admin") is None
        tasks[0].start(None)
    assert tasks[0].error is None, tasks[0].error
    assert _files(drive, book_id) == ["Drive Convert.epub", "Drive Convert.mobi", "cover.jpg"]
    assert not os.path.exists(os.path.join(config.config_calibre_dir, "Cleo Convert"))
