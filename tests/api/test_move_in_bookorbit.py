# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin/move-in with what a real BookOrbit held (tests/fixtures/migration/bookorbit.sql).
test_move_in.py covers the importer itself; this covers what only BookOrbit brings."""

import pytest

from conftest import login
from test_move_in import JPEG, URL, _epub, book, clean, library_rows, start, upload, user  # noqa: F401
from test_move_in import Path

pytestmark = pytest.mark.unit
DUMP = Path(__file__).parents[1] / "fixtures" / "migration" / "bookorbit.sql"
ALICE = "Alice in Wonderland (my edit)"
CAROL = "A Christmas Carol in Prose; Being a Ghost Story of Christmas"

FILES = ("other/Manual/Manual.pdf", "other/Zine/Zine 01.cbz", "other/Audio Tale/01.mp3", "other/Audio Tale/02.mp3",
         "fiction/Arthur Conan Doyle/Sherlock Holmes/sherlock_holmes.epub",
         "fiction/Franz Kafka/Metamorphosis/metamorphosis.epub",
         "fiction/Jane Austen/Pride and Prejudice/pride_and_prejudice.epub",
         "fiction/Lewis Carroll/Alice/alice.epub", "fiction/Lewis Carroll/Alice/alice.mobi",
         "fiction/Charles Dickens/A Christmas Carol/christmas_carol.epub")


@pytest.fixture
def folder(tmp_path):
    """BookOrbit's books and data folders as they are mounted for the move."""
    root = tmp_path / "cwa-move"
    for name in FILES:
        path = root / "books" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_epub(path.stem) if name.endswith(".epub") else name.encode() * 400)
    for book_id in (1, 2, 3, 5, 6, 7, 8):
        cover = root / "data" / "covers" / str(book_id) / "ebook" / "cover_extracted.jpg"
        cover.parent.mkdir(parents=True)
        cover.write_bytes(JPEG)
        (cover.parent / "thumbnail.jpg").write_bytes(b"small")
    return root


@pytest.fixture
def moved(admin_client, clean, folder):  # noqa: F811
    resp = upload(admin_client, DUMP.read_bytes(), "bookorbit.sql")
    assert resp.status_code == 201 and resp.get_json()["app"] == "bookorbit", resp.get_data(as_text=True)
    found = admin_client.post(URL + "/check", json={"folder": str(folder)}).get_json()
    assert (found["new"], found["missing"], found["covers_found"], found["spare_files"]) == (8, 0, 7, 1)
    assert start(admin_client, folder).status_code == 202
    state = admin_client.get(URL).get_json()
    assert state["phase"] == "done", state["error"]
    return state["report"]


def test_books(moved):
    assert moved["books_added"] == 8 and moved["formats_added"] == 1 and "books_failed" not in moved
    alice = book(ALICE)
    assert library_rows("SELECT a.name FROM authors a JOIN books_authors_link l ON l.author = a.id "
                        "WHERE l.book = ? ORDER BY l.id", alice) == [("Lewis Carroll",), ("John Tenniel",)]
    assert library_rows("SELECT format FROM data WHERE book = ? ORDER BY format", alice) == [("EPUB",), ("MOBI",)]
    assert library_rows("SELECT l.lang_code FROM languages l JOIN books_languages_link b ON b.lang_code = l.id "
                        "WHERE b.book = ?", alice) == [("eng",)]
    assert ("Horror; adult",) in library_rows("SELECT t.name FROM tags t JOIN books_tags_link l ON l.tag = t.id "
                                              "WHERE l.book = ?", book(CAROL))


def test_a_restricted_account_sees_what_it_saw(moved, api_app):
    from cps import ub
    maria = user("maria")
    assert maria.is_child and (maria.allowed_tags, maria.denied_tags) == ("Fantasy", "Horror; adult")
    maria.password = user("reader").password     # the fixture has no real hash
    ub.session.commit()
    client = api_app.test_client()
    login(client, "maria")
    titles = {b["title"] for b in client.get("/api/v1/books?per_page=100").get_json()["items"]}
    assert titles == {ALICE}


def test_reading(moved):
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    marks = {(m.user_id, m.book_id, m.format): m.bookmark_key for m in ub.session.query(ub.Bookmark)}
    admin, maria = user("jackadmin").id, user("maria").id
    assert marks[admin, book(ALICE), "EPUB"] == "epubcfi(/6/6!/4/2/8/7:68)"
    assert marks[admin, book("Audio Tale"), "MP3"] == "time:30"
    assert marks[maria, book("Manual"), "PDF"] == "page:1" and marks[maria, book("Zine 01"), "CBZ"] == "epubcfi(/6/4!)"
    assert ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.user_id == admin, ReaderAnnotation.kind == "highlight").count() == 3
    assert ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.kind == "bookmark").one().text == "Rabbit hole"
    assert ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.user_id == maria).one().note == "maria note"
    reviews = {(r.user_id, r.book_id): (r.rating, r.text, r.shared) for r in ub.session.query(ub.ReaderReview)}
    assert reviews == {(admin, book(ALICE)): (10, "Read to the kids", False), (admin, book(CAROL)): (9, "", False),
                       (maria, book(CAROL)): (9, "", False)}
    assert (moved["ratings"], moved["reviews"], moved["left_out"]["journal_entries"]) == (3, 1, 1)
    shelves = {s.name for s in ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == admin)}
    assert shelves == {"jack favourites", "Want to read", "On hold", "Abandoned"}


def test_reading_that_only_a_device_has_told_of(admin_client, clean, folder):  # noqa: F811
    """A KOReader highlight and a Kobo's place that BookOrbit never turned into a CFI."""
    from cps import ub
    from cps.progress_syncing.models import ReaderAnnotation
    dump = DUMP.read_text(encoding="utf-8")
    ends = "/body/DocFragment[3]/body/p[2]/text().0", "/body/DocFragment[3]/body/p[2]/text().11"
    place = "\t2\t12.5\t{}\t\\N\t\\N\t2026-12-26 12:00:00.158+00\t{}\t"
    for old, new in (
            ("1\t1\t1\t\\N\tcfi\tepubcfi(/6/6!/4/2/8,/7:68,/7:98)\t\\N", "1\t1\t1\t7\txpointer\t{}\t{}".format(*ends)),
            ("2\t2\t2\t\\N\tcfi\tepubcfi(/6/6!/4/2/8,/7:68,/7:98)\t\\N",
             "2\t2\t2\t7\txpointer\t{}\t{}".format(*(end.replace("[3]", "[99]") for end in ends))),
            (place.format("epubcfi(/6/6!/4/2/8/7:68)", "\\N\t\\N\t\\N\t\\N"),
             place.format("\\N", "c2.xhtml\tKoboSpan\tkobo.8.1\t50"))):
        assert dump.count(old) == 1
        dump = dump.replace(old, new)
    for _ in range(2):      # a second run adds nothing
        assert upload(admin_client, dump.encode(), "bookorbit.sql").status_code == 201
        assert start(admin_client, folder).status_code == 202
        state = admin_client.get(URL).get_json()
        assert state["phase"] == "done", state["error"]
        admin, maria = user("jackadmin").id, user("maria").id
        marks = ub.session.query(ReaderAnnotation).filter(ReaderAnnotation.book_id == book(ALICE), ReaderAnnotation.kind == "highlight").all()
        assert sorted((m.user_id, m.cfi) for m in marks) == [
            (admin, "epubcfi(/6/6!/4/4,/1:0,/1:11)"), (admin, "epubcfi(/6/8!/4/2,/1:0,/1:9)")]
        # maria's names a chapter that the book doesn't have
        assert ("highlight", "for it flashed across her mind") in [(p["what"], p["about"]) for p in state["report"]["listed"]], state["report"]["listed"]
        mark = ub.session.query(ub.Bookmark).filter(ub.Bookmark.user_id == maria, ub.Bookmark.book_id == book(ALICE)).one()
        assert mark.bookmark_key.startswith("epubcfi(/6/4!/4/16")   # half of the second chapter's 14 paragraphs


def test_a_kobo_keeps_getting_only_what_was_marked(admin_client, clean, folder):  # noqa: F811
    from cps import config, ub
    lines = DUMP.read_text().split("\n")
    dickens = next(n for n, line in enumerate(lines) if line.startswith("1\t1\tDickens\t"))
    lines[dickens] = lines[dickens].replace("+00\tf\t2/3", "+00\tt\t2/3")      # sync_to_kobo
    shelf = next(n for n, line in enumerate(lines) if line.startswith("1\t1\tjack favourites\t"))
    lines[shelf] = lines[shelf].replace("\\N\tt\t0", "\\N\tf\t0")
    config.config_kobo_sync_magic_shelves = False
    try:
        assert upload(admin_client, "\n".join(lines).encode(), "bookorbit.sql").status_code == 201
        assert start(admin_client, folder).status_code == 202
        marked = ub.session.query(ub.MagicShelf).filter(ub.MagicShelf.kobo_sync).all()
        assert [shelf.name for shelf in marked] == ["Dickens"]
        assert user("jackadmin").kobo_only_shelves_sync == 1
        assert config.config_kobo_sync_magic_shelves     # off by default, and then the mark does nothing
    finally:
        config.config_kobo_sync_magic_shelves = False
        config.save()


def test_scopes_about_shelves_and_people(admin_client, clean, folder):  # noqa: F811
    """A rule on a collection finds the shelf it became, and what only its owner did stays with the owner."""
    from cps import ub
    row = '{}\t1\t{}\tstar\t{{"type": "group", "join": "AND", "rules": [{{"type": "rule", "field": "{}", "operator": "{}", "value": {}}}]}}' \
          '\t[]\tt\t0\t2026-12-26 12:00:00+00\t2026-12-26 12:00:00+00\tf\t2/3'
    scopes = [row.format(*scope) for scope in (
        (20, "On the shelf", "collection", "includesAny", '["jack favourites"]'),
        (21, "Good ones", "rating", "gte", "4"),
        (22, "Given up", "readStatus", "includesAny", '["abandoned"]'),
        (23, "German", "language", "includesAny", '["de"]'),
        (24, "Fry reads", "narrator", "includesAny", '["Stephen Fry"]'))]
    lines = DUMP.read_text().split("\n")
    at = next(n for n, line in enumerate(lines) if line.startswith("COPY public.smart_scopes "))
    lines[at + 1:at + 1] = scopes
    assert upload(admin_client, "\n".join(lines).encode(), "bookorbit.sql").status_code == 201
    assert start(admin_client, folder).status_code == 202
    jack = user("jackadmin").id
    made = {m.name: m for m in ub.session.query(ub.MagicShelf).filter(ub.MagicShelf.user_id == jack)}
    shelves = {s.name: s for s in ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == jack)}
    assert {name for name, m in made.items() if m.is_public} == {"On the shelf", "German"}
    assert {"Good ones", "Given up"} <= set(made) and "Fry reads" not in made
    assert made["German"].rules["rules"][0]["value"] == ["deu"]
    assert made["On the shelf"].rules["rules"][0]["value"] == shelves["jack favourites"].id
    assert made["Given up"].rules["rules"][0]["value"] == shelves["Abandoned"].id and not shelves["Abandoned"].is_public
    on = {b.book_id for b in shelves["jack favourites"].books}
    found = admin_client.get("/api/v1/magic-shelves/{}/books".format(made["On the shelf"].id)).get_json()["books"]["items"]
    assert on and {b["id"] for b in found} == on
    report = admin_client.get(URL).get_json()["report"]
    assert report["left_shelves"] == [{"name": "Fry reads", "person": "jackadmin", "rule": "narrator"}]


def test_a_kobo_adds_only_the_minutes_after_the_move(admin_client, clean, folder):  # noqa: F811
    """Its first total counts from what came over, also for a book with no place or status."""
    from cps import ub
    columns = "COPY public.reading_sessions (id, user_id, book_id, source, started_at, ended_at, duration_seconds, progress_delta, end_progress"
    text = DUMP.read_text(encoding="utf-8")
    start_at = text.index("COPY public.reading_sessions (")
    end_at = text.index("\\.\n", start_at)
    row = "\t2026-12-20 10:00:00+00\t2026-12-20 10:40:00+00\t2400\t\\N\t\\N\n"
    rows = "".join("{}\t1\t{}\tkobo{}".format(n, book_id, row) for n, book_id in enumerate((3, 3, 6)))
    text = text[:start_at] + columns + ") FROM stdin;\n" + rows + text[end_at:]
    assert upload(admin_client, text.encode(), "bookorbit.sql").status_code == 201
    assert start(admin_client, folder).status_code == 202
    assert admin_client.get(URL).get_json()["report"]["sessions"] == 3
    jack = user("jackadmin").id
    minutes = {s.book_id: s.statistics.spent_reading_minutes for s in ub.session.query(ub.KoboReadingState).filter(
        ub.KoboReadingState.user_id == jack) if s.statistics.spent_reading_minutes}
    assert minutes == {book("Metamorphosis"): 80, book(ALICE): 40}


def test_the_move_waits_for_a_page_that_asks_how_far_it_is(tmp_path, monkeypatch):
    import threading
    from cps.migration import store
    monkeypatch.setattr(store, "_path", lambda name: str(tmp_path / name))
    asked, let_go = threading.Event(), threading.Event()

    def ask():
        with store.only_one():
            asked.set()
            let_go.wait(5)
    page = threading.Thread(target=ask)
    page.start()
    assert asked.wait(5)
    with store.only_one() as free:
        assert not free
    threading.Timer(0.2, let_go.set).start()
    with store.only_one(patience=5) as free:
        assert free
    page.join()
