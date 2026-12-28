# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which books the duplicate scan deletes on its own, with real files and the real app."""

import os
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from conftest import _add_user, login, user_id

pytestmark = pytest.mark.unit

AUTHOR = "Dupe Author"
NOW = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def settings(api_app):
    """Automatic removal on, keeping the oldest copy. settings(name=value) changes more."""
    from cwa_db import CWA_DB
    names = ("duplicate_detection_enabled", "duplicate_auto_resolve_enabled", "duplicate_auto_resolve_strategy",
             "duplicate_scan_enabled", "duplicate_scan_frequency", "duplicate_detection_author",
             "duplicate_detection_language",
             "duplicate_auto_resolve_cooldown_minutes", "duplicate_notifications_enabled")
    before = {name: CWA_DB().cwa_settings[name] for name in names}

    def change(**values):
        CWA_DB().update_cwa_settings(values)
    change(duplicate_detection_enabled=1, duplicate_auto_resolve_enabled=1, duplicate_auto_resolve_strategy="oldest",
           duplicate_scan_enabled=1, duplicate_scan_frequency="after_import",
           duplicate_auto_resolve_cooldown_minutes=0, duplicate_detection_language=1)
    yield change
    change(**before)


@pytest.fixture
def make_book(api_app):
    """make_book(title, ...) -> id. Each book is a day newer than the one before."""
    from cps import calibre_db, config, db, ub
    calibre_db.create_functions(config)
    created = []

    def named(session, model, column, value, *args):
        return session.query(model).filter(column == value).first() or model(value, *args)

    def make(title, formats=("EPUB",), author=AUTHOR, lang="eng", series=None, index=1.0, tags=(), files=True):
        calibre_db.ensure_session()
        session = calibre_db.session
        added = NOW + timedelta(days=len(created))
        book = db.Books(title, title, author, added, datetime(2000, 1, 1), index, added,
                        "placeholder/placeholder", None, [], [])
        session.add(book)
        session.flush()
        book.path = "{}/book ({})".format(author, book.id)
        book.authors.append(named(session, db.Authors, db.Authors.name, author, author))
        if lang:
            book.languages.append(named(session, db.Languages, db.Languages.lang_code, lang))
        if series:
            book.series.append(named(session, db.Series, db.Series.name, series, series))
        for tag in tags:
            book.tags.append(named(session, db.Tags, db.Tags.name, tag))
        for fmt in formats:
            session.add(db.Data(book.id, fmt, 10, "book"))
        session.commit()
        folder = os.path.join(config.get_book_path(), book.path)
        if files:
            os.makedirs(folder)
            for fmt in formats:
                with open(os.path.join(folder, "book." + fmt.lower()), "wb") as f:
                    f.write("{} {}".format(fmt, book.id).encode())
        created.append((book.id, folder))
        return book.id

    yield make
    calibre_db.ensure_session()
    calibre_db.session.rollback()
    ub.session.rollback()
    ub.session.query(ub.DismissedDuplicateGroup).delete()
    ub.session.commit()
    from cps import editbooks
    for book_id, folder in created:
        book = calibre_db.get_book(book_id)
        if book:
            editbooks.delete_whole_book(book_id, book)
            calibre_db.session.commit()
        shutil.rmtree(folder, ignore_errors=True)
    index()


def index():
    from cps.duplicate_index import get_duplicate_groups_from_index, rebuild_duplicate_index
    from cwa_db import CWA_DB
    db = CWA_DB()
    meta = rebuild_duplicate_index(db.cwa_settings)
    groups = get_duplicate_groups_from_index(db.cwa_settings, include_dismissed=True)
    db.update_duplicate_cache(groups, len(groups), meta["max_book_id"])


def scan(**kwargs):
    from cps.tasks.duplicate_scan import TaskDuplicateScan
    task = TaskDuplicateScan(**{"trigger_type": "scheduled", **kwargs})
    task.run(None)
    assert not getattr(task, "error", None), task.error
    return task


def left(*book_ids):
    from cps import calibre_db, db
    calibre_db.ensure_session()
    calibre_db.session.expire_all()
    return {i for (i,) in calibre_db.session.query(db.Books.id).filter(db.Books.id.in_(book_ids))}


def listed(client):
    items = client.get("/api/v1/duplicates").get_json()["items"]
    return {frozenset(b["id"] for b in item["books"]): item for item in items}


def test_a_plain_duplicate_is_resolved_and_backed_up(settings, make_book):
    from cps import paths
    old, new = make_book("Plain"), make_book("Plain")
    scan()
    assert left(old, new) == {old}
    backups = paths.processed_books_dir("duplicate_resolutions")
    found = [os.path.join(root, f) for root, _, files in os.walk(backups) for f in files if f"book_{new}" in root]
    assert sorted(os.path.basename(f) for f in found) == [
        "book.epub", "cwa_libraries.json", "metadata.opf"]


def test_spelling_differences_are_found(settings, make_book, admin_client):
    a, b = make_book("Don\u2019t Look: Now", author="J. R. R. Dupe"), make_book("Don't look now", author="J.R.R. Dupe")
    index()
    assert frozenset([a, b]) in listed(admin_client)


def test_dismissed_groups_are_never_touched(settings, make_book, admin_client):
    old, new = make_book("Dismissed"), make_book("Dismissed")
    index()
    group = listed(admin_client)[frozenset([old, new])]
    assert admin_client.post("/api/v1/duplicates/{}/dismiss".format(group["group_hash"])).status_code == 200
    scan()
    assert left(old, new) == {old, new}
    # a newer copy written another way doesn't undo the dismissal
    third = make_book("Dismissed!")
    scan(full_scan=False, trigger_type="after_import", book_ids=[third])
    assert left(old, new, third) == {old, new, third}


def test_nothing_happens_while_detection_is_off(settings, make_book, admin_client):
    old, new = make_book("Off"), make_book("Off")
    settings(duplicate_detection_enabled=0)
    scan()
    assert left(old, new) == {old, new}
    assert listed(admin_client) == {}


def test_books_without_a_title_are_not_copies(settings, make_book):
    books = [make_book("Unknown", author="Unknown") for _ in range(3)]
    scan()
    assert left(*books) == set(books)


def test_volumes_and_audiobooks_are_not_copies(settings, make_book):
    books = [make_book("Saga", series="Saga", index=1.0), make_book("Saga", series="Saga", index=2.0),
             make_book("Read and heard", ("EPUB",)), make_book("Read and heard", ("M4B",))]
    scan()
    assert left(*books) == set(books)


def test_unsure_matches_are_listed_but_kept(settings, make_book, admin_client):
    a, b = make_book("Which language"), make_book("Which language", lang=None)
    c, d = make_book("Whose", author="Unknown"), make_book("Whose", author="Unknown")
    scan()
    assert left(a, b, c, d) == {a, b, c, d}
    groups = listed(admin_client)
    assert groups[frozenset([a, b])]["doubt"] == "unknown_language"
    assert groups[frozenset([c, d])]["doubt"] == "unknown_author"


def test_nothing_is_deleted_when_the_author_is_not_compared(settings, make_book):
    settings(duplicate_detection_author=0)
    a, b = make_book("Poems", author="Dupe One"), make_book("Poems", author="Dupe Two")
    scan()
    assert left(a, b) == {a, b}


def _fire_queued_scan(monkeypatch):
    from cps import cwa_functions
    tasks = []
    monkeypatch.setattr(cwa_functions.WorkerThread, "add", lambda user, task, hidden=False: tasks.append(task))
    cwa_functions._duplicate_scan_timer.cancel()
    cwa_functions._duplicate_scan_timer.function()
    tasks[0].run(None)


def test_an_edit_lists_its_duplicate_and_deletes_nothing(settings, make_book, admin_client, monkeypatch):
    old, fixed = make_book("Right Title"), make_book("Wrong Title")
    index()
    resp = admin_client.patch("/api/v1/books/{}".format(fixed), json={"title": "Right Title"})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    _fire_queued_scan(monkeypatch)
    assert left(old, fixed) == {old, fixed}
    assert frozenset([old, fixed]) in listed(admin_client)


def test_an_edit_does_not_hide_an_import_from_the_scan(settings, make_book, monkeypatch):
    from cps import cwa_functions, editbooks
    old, other = make_book("Imported Twice"), make_book("Some Other")
    index()
    new = make_book("Imported Twice")
    cwa_functions.queue_debounced_duplicate_scan()  # as ingest does, without naming books
    editbooks._queue_duplicate_scan_after_change([other])
    _fire_queued_scan(monkeypatch)
    assert left(old, other, new) == {old, other}


def test_first_import_after_an_upgrade_leaves_older_books_alone(settings, make_book):
    """The index of an older version is rebuilt then; only what was imported is resolved."""
    from cwa_db import CWA_DB
    old, twin, kept = make_book("Old Pair"), make_book("Old Pair"), make_book("New Pair")
    index()
    new = make_book("New Pair")
    db = CWA_DB()
    db.cur.execute("UPDATE cwa_duplicate_book_keys SET criteria_fingerprint = 'v1'")
    db.con.commit()
    scan(full_scan=False, trigger_type="after_import")
    assert left(old, twin, kept, new) == {old, twin, kept}


def test_a_copy_without_files_is_not_the_one_kept(settings, make_book):
    empty, missing, good = (make_book("Files", formats=()), make_book("Files", files=False), make_book("Files"))
    task = scan()
    assert good in left(empty, missing, good)
    # what can't be backed up stays, for a person to look at
    assert missing in left(missing), task.message


@pytest.fixture
def two_readers(api_app):
    from cps import ub
    names = ["dupe_reader", "dupe_reader2"]
    for name in names:
        if not ub.session.query(ub.User).filter(ub.User.name == name).first():
            _add_user(ub, name)
    return [user_id(ub, name) for name in names]


def _read(user, book, status, percent):
    from cps import ub
    row = ub.ReadBook(user_id=user, book_id=book, read_status=status)
    state = ub.KoboReadingState(user_id=user, book_id=book)
    state.current_bookmark = ub.KoboBookmark(progress_percent=percent)
    row.kobo_reading_state = state
    ub.session.add(row)
    ub.session.commit()


def _standing(user, book):
    from cps import ub
    ub.session.expire_all()
    rows = ub.session.query(ub.ReadBook).filter_by(user_id=user, book_id=book).all()
    states = ub.session.query(ub.KoboReadingState).filter_by(user_id=user, book_id=book).all()
    assert len(rows) <= 1 and len(states) <= 1
    return rows and (rows[0].read_status, rows[0].kobo_reading_state.current_bookmark.progress_percent)


@pytest.mark.parametrize("how", ["automatic", "merge"])
def test_shelves_progress_and_highlights_go_to_the_copy_that_stays(settings, make_book, two_readers, admin_client, how):
    from cps import calibre_db, ub
    from cps.progress_syncing.document_links import linked_book
    from cps.progress_syncing.models import BookFormatChecksum, ReaderAnnotation
    from cps.progress_syncing.models import ensure_checksum_table
    ensure_checksum_table(calibre_db.session.connection())
    calibre_db.session.rollback()
    first, second = two_readers
    old, new = make_book("Read Copy"), make_book("Read Copy")
    shelf, both = ub.Shelf(name="Dupes", user_id=first), ub.Shelf(name="Both", user_id=first)
    ub.session.add_all([shelf, both])
    ub.session.commit()
    shelf.books.append(ub.BookShelf(book_id=new, order=1))
    both.books.append(ub.BookShelf(book_id=old, order=1))
    both.books.append(ub.BookShelf(book_id=new, order=2))
    ub.session.add(ReaderAnnotation(user_id=first, book_id=new, cfi="epubcfi(/6/2)", text="a line"))
    ub.session.commit()
    _read(first, new, ub.ReadBook.STATUS_IN_PROGRESS, 40.0)   # only the copy that goes
    _read(second, old, ub.ReadBook.STATUS_IN_PROGRESS, 80.0)  # further in the copy that stays
    _read(second, new, ub.ReadBook.STATUS_IN_PROGRESS, 10.0)
    calibre_db.session.add(BookFormatChecksum(new, "EPUB", "c" * 31 + how[0]))
    calibre_db.session.commit()
    shelf_ids = shelf.id, both.id
    try:
        if how == "automatic":
            scan()
        else:
            resp = admin_client.post("/api/v1/books/merge", json={"target_id": old, "source_ids": [new]})
            assert resp.status_code == 200 and not resp.get_json()["failed"], resp.get_data(as_text=True)
        assert left(old, new) == {old}
        on = ub.session.query(ub.BookShelf.shelf, ub.BookShelf.book_id).filter(ub.BookShelf.shelf.in_(shelf_ids)).all()
        assert sorted(tuple(r) for r in on) == sorted((s, old) for s in shelf_ids)
        assert _standing(first, old) == (ub.ReadBook.STATUS_IN_PROGRESS, 40.0)
        assert _standing(second, old) == (ub.ReadBook.STATUS_IN_PROGRESS, 80.0)
        assert ub.session.query(ReaderAnnotation).filter_by(book_id=old, text="a line").count() == 1
        assert linked_book("c" * 31 + how[0]) == (old, "EPUB")
    finally:
        ub.session.rollback()
        ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.text == "a line").delete()
        ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf.in_(shelf_ids)).delete()
        ub.session.query(ub.Shelf).filter(ub.Shelf.id.in_(shelf_ids)).delete()
        ub.session.commit()


@pytest.fixture
def kids_library(api_app):
    from cps import ub
    library = ub.Library(name="Kids of dupes")
    ub.session.add(library)
    ub.session.commit()
    library_id = library.id
    yield library_id
    ub.session.rollback()
    ub.session.query(ub.LibraryBook).filter(ub.LibraryBook.library_id == library_id).delete()
    ub.session.query(ub.Library).filter(ub.Library.id == library_id).delete()
    ub.session.commit()


def put_in_library(library_id, book_id):
    from cps import calibre_db, ub
    ub.session.add(ub.LibraryBook(library_id=library_id, book_id=book_id, book_uuid=calibre_db.get_book(book_id).uuid,
                                  state="added", via="web", at="2026-01-01T00:00:00Z"))
    ub.session.commit()


def in_library(library_id):
    from cps import ub
    ub.session.expire_all()
    return {b for (b,) in ub.session.query(ub.LibraryBook.book_id).filter_by(library_id=library_id, state="added")}


def test_the_copy_that_stays_joins_the_libraries_of_the_other(settings, make_book, kids_library):
    old, new = make_book("Shared"), make_book("Shared")
    put_in_library(kids_library, new)
    scan()
    assert left(old, new) == {old}
    assert in_library(kids_library) == {old}


def test_a_failed_merge_leaves_both_books_as_they_were(settings, make_book):
    from cps import calibre_db
    broken, target = make_book("Broken Merge", ("PDF", "MOBI")), make_book("Broken Merge")
    folder = os.path.join(__import__("cps").config.get_book_path(), calibre_db.get_book(broken).path)
    os.remove(os.path.join(folder, "book.mobi"))
    good, good_target = make_book("Good Merge", ("PDF",)), make_book("Good Merge")
    settings(duplicate_auto_resolve_strategy="merge")
    scan()
    assert left(broken, target, good, good_target) == {broken, target, good_target}
    assert {d.format for d in calibre_db.get_book(target).data} == {"EPUB"}
    assert {d.format for d in calibre_db.get_book(good_target).data} == {"EPUB", "PDF"}


def test_requests_and_web_stories_follow_the_copy_that_stays(settings, make_book, admin_client):
    import cwa_external_downloads as requests
    import cwa_web_stories as stories
    old, new = make_book("Asked For"), make_book("Asked For")
    with requests._connect() as con:
        con.execute("INSERT INTO cwa_external_downloads (client_ref, source, user_id, source_id, state, book_id,"
                    " created_at, updated_at) VALUES ('dupe-ref', 'src', 1, 'x', ?, ?, '', '')", (requests.IN_LIBRARY, new))
    story = stories.add("https://example.org/s/1", user_id=1)
    stories.update(story["id"], book_id=new, book_uuid="gone")
    try:
        resp = admin_client.post("/api/v1/books/merge", json={"target_id": old, "source_ids": [new]})
        assert not resp.get_json()["failed"], resp.get_data(as_text=True)
        assert requests.get_by_ref("dupe-ref")["book_id"] == old
        assert (stories.get(story["id"])["book_id"], stories.get(story["id"])["book_uuid"]) == (old, None)
    finally:
        stories.remove(story["id"])
        with requests._connect() as con:
            con.execute("DELETE FROM cwa_external_downloads WHERE client_ref = 'dupe-ref'")


def test_the_book_of_a_followed_story_is_the_one_kept(settings, make_book):
    import cwa_web_stories as stories
    old, new = make_book("Serial"), make_book("Serial")
    story = stories.add("https://example.org/s/2", user_id=1)
    stories.update(story["id"], book_id=new)
    try:
        scan()  # keeps the oldest otherwise
        assert left(old, new) == {new}
    finally:
        stories.remove(story["id"])


def test_a_title_found_online_after_the_scan_is_compared_too(settings, make_book):
    from cps import calibre_db, db
    from cps.services import metadata_history as history
    old, new = make_book("Real Title"), make_book("scan_0001")
    scan()
    assert left(old, new) == {old, new}
    calibre_db.ensure_session()
    calibre_db.session.query(db.Books).filter(db.Books.id == new).update({"title": "Real Title"})
    calibre_db.session.commit()
    history.record(new, "", "scan_0001", "import", history.APPLIED)
    scan(full_scan=False, trigger_type="after_import", include_new=True)
    assert left(old, new) == {old}


def test_dismissals_can_be_undone_later_and_removals_are_listed(settings, make_book, admin_client):
    settings(duplicate_auto_resolve_enabled=0)
    old, new = make_book("Second Thoughts"), make_book("Second Thoughts")
    scan()

    def listed():
        body = admin_client.get("/api/v1/duplicates?per_page=100").get_json()
        return body, [g for g in body["items"] if g["title"] == "Second Thoughts"]

    def badge():
        return admin_client.get("/api/v1/admin/review/summary").get_json()["duplicates"]
    group = listed()[1][0]["group_hash"]
    before = badge()
    assert before >= 1
    settings(duplicate_notifications_enabled=0)
    assert badge() == 0
    settings(duplicate_notifications_enabled=1)
    admin_client.post("/api/v1/duplicates/{}/dismiss".format(group))
    body, groups = listed()
    assert not groups and "Second Thoughts" in {d["title"] for d in body["dismissed"]} and badge() == before - 1
    admin_client.delete("/api/v1/duplicates/{}/dismiss".format(group))
    body, groups = listed()
    assert groups and "Second Thoughts" not in {d["title"] for d in body["dismissed"]}

    resp = admin_client.post("/api/v1/duplicates/resolve",
                             json={"strategy": "oldest", "dry_run": False, "group_hashes": [group]})
    assert resp.get_json()["success"], resp.get_data(as_text=True)
    last = listed()[0]["removed"][0]
    assert (last["title"], last["kept_id"], last["deleted"], last["automatic"]) == ("Second Thoughts", old, 1, False)
    assert os.path.isdir(os.path.join(last["backup"], "book_{}".format(new)))


class FakeWriter:
    """Stands in for calibredb: adds the book a backup's metadata.opf names, without its audio."""

    def __init__(self, make_book, broken=False):
        self.make_book, self.broken, self.formats, self.removed = make_book, broken, [], []

    def add_folder(self, folder, timeout):
        from types import SimpleNamespace
        from lxml import etree
        self.opf = etree.parse(os.path.join(folder, "metadata.opf"))
        title = self.opf.findtext(".//{http://purl.org/dc/elements/1.1/}title")
        return SimpleNamespace(book_ids=[self.make_book(title)])

    def add_format(self, book_id, path, timeout):
        if self.broken:
            raise OSError("disk full")
        self.formats.append(os.path.basename(path))

    def remove_books(self, book_ids):
        self.removed += book_ids


def removed_entry(client, title):
    return next(r for r in client.get("/api/v1/duplicates").get_json()["removed"] if r["title"] == title)


def restore(client, entry):
    return client.post("/api/v1/duplicates/removed/{}/restore".format(entry["id"]))


def test_a_removed_copy_is_restored_and_not_removed_again(settings, make_book, admin_client, monkeypatch):
    from cps import duplicate_restore
    old, new = make_book("Put Back"), make_book("Put Back", formats=("EPUB", "M4B"), tags=("Mine",))
    scan()
    assert left(old, new) == {old}
    writer = FakeWriter(make_book)
    monkeypatch.setattr(duplicate_restore, "_writer", lambda: writer)
    resp = restore(admin_client, removed_entry(admin_client, "Put Back"))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    back = resp.get_json()["restored"][0]
    assert writer.formats == ["book.m4b"]  # the one calibre passed over
    assert "Mine" in [e.text for e in writer.opf.iter("{http://purl.org/dc/elements/1.1/}subject")]
    entry = removed_entry(admin_client, "Put Back")
    assert entry["backup"] is None and entry["restored"] == [back]
    assert restore(admin_client, entry).status_code == 409
    body = admin_client.get("/api/v1/duplicates").get_json()
    assert "Put Back" in {d["title"] for d in body["dismissed"]}
    scan()
    assert left(old, back) == {old, back}


def test_a_failed_restore_changes_nothing(settings, make_book, admin_client, monkeypatch):
    from cps import duplicate_restore, ub
    make_book("Half Back"), make_book("Half Back", formats=("EPUB", "M4B"))
    scan()
    writer = FakeWriter(make_book, broken=True)
    monkeypatch.setattr(duplicate_restore, "_writer", lambda: writer)
    entry = removed_entry(admin_client, "Half Back")
    assert restore(admin_client, entry).status_code == 500
    assert len(writer.removed) == 1  # the book that got only some of its files
    assert removed_entry(admin_client, "Half Back")["backup"] == entry["backup"]
    assert ub.session.query(ub.DismissedDuplicateGroup).count() == 0


def test_restoring_is_for_admins(admin_client, api_app):
    assert admin_client.post("/api/v1/duplicates/removed/999999/restore").status_code == 404
    assert api_app.test_client().post("/api/v1/duplicates/removed/1/restore").status_code in (401, 403)


@pytest.mark.parametrize("noted", [True, False])
def test_a_restored_copy_returns_to_its_libraries_only(settings, make_book, admin_client, monkeypatch, kids_library, noted):
    from cps import duplicate_restore, ub
    old, new = make_book("Home Again"), make_book("Home Again")
    put_in_library(kids_library, new)
    scan()
    entry = removed_entry(admin_client, "Home Again")
    if not noted:  # a backup from before libraries were noted: those of the kept book
        os.remove(os.path.join(entry["backup"], "book_{}".format(new), duplicate_restore.LIBRARIES_FILE))
    monkeypatch.setattr(duplicate_restore, "_writer", lambda: FakeWriter(make_book))
    resp = restore(admin_client, entry)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    back = resp.get_json()["restored"][0]
    assert in_library(kids_library) == {old, back}
    # recorded, so it isn't taken for a loose book and handed to everybody
    assert ub.session.query(ub.BookAdded).filter_by(book_id=back).count() == 1


def rename(book_id, title):
    """As the calibre desktop app does it: nothing tells CWA."""
    from cps import calibre_db, db
    calibre_db.ensure_session()
    calibre_db.session.query(db.Books).filter(db.Books.id == book_id).update({"title": title})
    calibre_db.session.commit()


def test_a_book_renamed_since_the_last_scan_is_not_a_copy_any_more(settings, make_book, admin_client):
    first, second = make_book("Atlas"), make_book("Atlas")
    index()
    rename(second, "Atlas of Birds")
    assert not any({first, second} & ids for ids in listed(admin_client))
    third = make_book("Atlas")
    scan(full_scan=False, trigger_type="after_import", book_ids=[third])
    assert left(first, second, third) == {first, second}


def test_a_book_changed_while_others_are_resolved_is_left_alone(settings, make_book, monkeypatch):
    from cps import duplicates
    a, b, c, d = (make_book(title) for title in ("Slow One", "Slow One", "Slow Two", "Slow Two"))
    index()
    real = duplicates.duplicate_restore.write_metadata

    def renamed_meanwhile(book, folder):
        if book.id == b:
            rename(d, "Something Else")
        return real(book, folder)
    monkeypatch.setattr(duplicates.duplicate_restore, "write_metadata", renamed_meanwhile)
    scan()
    assert left(a, b, c, d) == {a, c, d}


def test_two_resolutions_never_delete_each_others_kept_copy(settings, make_book, monkeypatch):
    """A click on Resolve while a scan resolves, each keeping another copy."""
    import threading
    from cps import duplicates
    from cps.duplicate_index import get_duplicate_groups_from_index
    from cwa_db import CWA_DB
    old, new = make_book("Race"), make_book("Race")
    index()
    real = duplicates.duplicate_restore.write_metadata
    both, results = threading.Barrier(2), []

    def together(book, folder):
        try:
            both.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass
        return real(book, folder)
    monkeypatch.setattr(duplicates.duplicate_restore, "write_metadata", together)

    def resolve(strategy):
        groups = [g for g in get_duplicate_groups_from_index(CWA_DB().cwa_settings) if g["title"] == "Race"]
        results.append(duplicates.auto_resolve_duplicates(strategy=strategy, duplicate_groups=groups))
    threads = [threading.Thread(target=resolve, args=(s,)) for s in ("oldest", "newest")]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(r["deleted_count"] for r in results) == [0, 1] and not any(r["errors"] for r in results)
    assert len(left(old, new)) == 1


def test_the_same_title_in_two_series_is_left_for_a_person(settings, make_book, admin_client):
    a, b = make_book("Volume 1", series="Ranma"), make_book("Volume 1", series="Inuyasha")
    scan()
    assert left(a, b) == {a, b}
    assert listed(admin_client)[frozenset([a, b])]["doubt"] == "other_series"


def test_a_comic_and_the_novel_are_left_for_a_person(settings, make_book, admin_client):
    a, b = make_book("Coraline", ("EPUB",)), make_book("Coraline", ("CBZ",))
    scan()
    assert left(a, b) == {a, b}
    assert listed(admin_client)[frozenset([a, b])]["doubt"] == "comic_and_text"


@pytest.mark.parametrize("author", ["Unbekannt", "Inconnu", "Various", "Anonymous"])
def test_no_real_author_in_any_language(settings, make_book, admin_client, author):
    a, b = make_book("Report", author=author), make_book("Report", author=author)
    scan()
    assert left(a, b) == {a, b}
    assert listed(admin_client)[frozenset([a, b])]["doubt"] == "unknown_author"


def test_resolving_all_by_hand_skips_the_unsure_groups(settings, make_book, admin_client):
    settings(duplicate_auto_resolve_enabled=0)
    a, b = make_book("Sure Thing"), make_book("Sure Thing")
    c, d = make_book("Not Sure"), make_book("Not Sure", lang=None)
    scan()
    body = {"strategy": "oldest", "dry_run": False}
    resp = admin_client.post("/api/v1/duplicates/resolve", json=body)
    assert resp.get_json()["success"], resp.get_data(as_text=True)
    assert left(a, b, c, d) == {a, c, d}
    group = listed(admin_client)[frozenset([c, d])]["group_hash"]
    admin_client.post("/api/v1/duplicates/resolve", json=dict(body, group_hashes=[group]))
    assert left(c, d) == {c}


def test_the_copy_that_stays_shows_for_who_had_hidden_it(settings, make_book, two_readers):
    from cps import ub
    first, second = two_readers
    old, new = make_book("Hidden Copy"), make_book("Hidden Copy")
    ub.session.add_all([ub.ArchivedBook(user_id=first, book_id=old, is_archived=True),
                        ub.ArchivedBook(user_id=second, book_id=old, is_archived=True),
                        ub.ArchivedBook(user_id=second, book_id=new, is_archived=True)])
    ub.session.commit()
    scan()
    assert left(old, new) == {old}
    ub.session.expire_all()
    hidden = {u for (u,) in ub.session.query(ub.ArchivedBook.user_id).filter_by(book_id=old, is_archived=True)}
    assert hidden == {second}


def test_an_empty_file_is_not_the_copy_kept(settings, make_book):
    from cps import calibre_db, config
    empty, good = make_book("Zero"), make_book("Zero")
    with open(os.path.join(config.get_book_path(), calibre_db.get_book(empty).path, "book.epub"), "w"):
        pass
    scan()
    assert left(empty, good) == {good}


def test_removing_a_copy_never_empties_a_folder_another_book_uses(settings, make_book):
    from cps import calibre_db, config, db
    a, b = make_book("One Folder"), make_book("One Folder")
    path = calibre_db.get_book(a).path
    calibre_db.session.query(db.Books).filter(db.Books.id == b).update({"path": path})
    calibre_db.session.commit()
    scan()
    assert left(a, b) == {a}
    assert os.path.isfile(os.path.join(config.get_book_path(), path, "book.epub"))


@pytest.mark.parametrize("how", ["automatic", "by hand"])
def test_a_merge_fills_in_a_file_that_is_gone(settings, make_book, admin_client, how):
    """The target lists an EPUB whose file is missing: the only one left is the source's."""
    from cps import calibre_db, config
    source, target = make_book("Gone File"), make_book("Gone File", ("EPUB", "PDF"))
    folder = os.path.join(config.get_book_path(), calibre_db.get_book(target).path)
    os.remove(os.path.join(folder, "book.epub"))
    if how == "automatic":
        settings(duplicate_auto_resolve_strategy="merge")
        scan()
    else:
        resp = admin_client.post("/api/v1/books/merge", json={"target_id": target, "source_ids": [source]})
        assert not resp.get_json()["failed"], resp.get_data(as_text=True)
    assert left(source, target) == {target}
    book = calibre_db.get_book(target)
    assert sorted(d.format for d in book.data) == ["EPUB", "PDF"]
    epub = next(d for d in book.data if d.format == "EPUB")
    with open(os.path.join(folder, epub.name + ".epub"), "rb") as f:
        assert f.read() == "EPUB {}".format(source).encode()


def test_a_dismissal_survives_a_new_title_on_every_copy(settings, make_book, admin_client):
    a, b = make_book("Old Name"), make_book("Old Name")
    index()
    group = listed(admin_client)[frozenset([a, b])]["group_hash"]
    admin_client.post("/api/v1/duplicates/{}/dismiss".format(group))
    rename(a, "New Name"), rename(b, "New Name")
    scan()
    assert left(a, b) == {a, b}


def test_older_removals_can_be_asked_for(settings, make_book, admin_client):
    from cwa_db import CWA_DB
    for n in range(25):
        CWA_DB().log_duplicate_resolution("f" * 32, "Older {}".format(n), "A", 1, [999000 + n], "newest", "automatic")
    first = admin_client.get("/api/v1/duplicates").get_json()
    assert len(first["removed"]) == 20 and first["removed_total"] >= 25
    more = admin_client.get("/api/v1/duplicates/removed?limit=1000").get_json()
    assert len(more["items"]) == more["total"] == first["removed_total"]
    db = CWA_DB()
    db.cur.execute("DELETE FROM cwa_duplicate_resolutions WHERE group_title LIKE 'Older %'")
    db.con.commit()
