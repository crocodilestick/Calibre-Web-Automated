# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Books that hold another book's metadata: finding them by their file, repairing, undoing."""

import os
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape

import pytest

from conftest import login

URL = "/api/v1/admin/metadata/repair"
CONTAINER = ('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             '<rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')


def epub(path, title, authors, extra=""):
    creators = "".join(f"<dc:creator>{escape(a)}</dc:creator>" for a in authors)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("c.opf", '\n<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
                   '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">'
                   f"<dc:title>{escape(title)}</dc:title>{creators}{extra}</metadata></package>")
    return str(path)


def snapshot(**values):
    return {"title": "", "authors": [], "description": "", "cover": False, "publisher": "", "published_date": "",
            "series": None, "tags": [], "rating": None, "identifiers": {}, **values}


@pytest.fixture
def check(api_app, tmp_path):
    from cps.services import metadata_repair as repair

    def run(now, title, authors, extra=""):
        found = repair.plan(snapshot(**now), repair.read_file(epub(tmp_path / "b.epub", title, authors, extra)))
        return found and (found.reasons, {c["field"]: c["after"] for c in found.changes})
    return run


def test_the_first_result_of_another_book(check):
    reasons, after = check(
        {"title": "SOS HOTEL: On the Road", "authors": ["Jack Kerouac"], "published_date": "1976-12-28",
         "description": "Jack Kerouac's classic", "tags": ["Mine"], "rating": 8,
         "identifiers": {"kobo": "on-the-road-the-original-scroll-2", "mobi-asin": "B0", "hardcover-slug": "sos-hotel-on-the-road"}},
        "SOS HOTEL: On the Road", ["Vex, Adam", "Ariana Nash"], "<dc:date>2025-02-27T00:00:00+00:00</dc:date>")
    assert reasons == ["author", "match"]
    assert after == {"authors": ["Adam Vex", "Ariana Nash"], "published_date": "2025-02-27", "description": "",
                     "identifiers": {"mobi-asin": "B0", "hardcover-slug": "sos-hotel-on-the-road"}}


def test_another_book_by_the_same_author(check):
    reasons, after = check(
        {"title": "SOS HOTEL: Sleep With Us", "authors": ["Ariana Nash"], "series": {"name": "Silk and Steel", "index": "0.5"},
         "identifiers": {"kobo": "sealed-with-a-kiss-54"}},
        "SOS HOTEL: Sleep With Us", ["Adam Vex", "Ariana Nash"])
    assert reasons == ["match"]
    assert after == {"authors": ["Adam Vex", "Ariana Nash"], "series": None, "identifiers": {}}


def test_ids_looked_up_under_a_wrong_title_go_too(check):
    _reasons, after = check(
        {"title": "Good Guy", "authors": ["Kate Meader"],
         "identifiers": {"kobo": "good-guy-a-romance", "hardcover-id": "835882", "hardcover-slug": "good-guy",
                         "itunes": "1", "isbn": "978"}},
        "Shots on Net (SCU Hockey Book 1)", ["J.J. Mulder"])
    assert after["title"] == "Shots on Net (SCU Hockey Book 1)" and after["identifiers"] == {"isbn": "978"}
    assert after["series"] == {"name": "SCU Hockey", "index": "1.0"}


def test_the_folder_knows_when_the_file_was_overwritten_too(api_app):
    from cps.services import metadata_repair as repair
    now = snapshot(title="Blade of Thieves", authors=["Jonathan Moeller"], series={"name": "Blades of Ruin", "index": "1.0"},
                   identifiers={"kobo": "blade-of-thieves-1", "isbn": "978"})
    file = repair.FileMetadata(title="Blade of Thieves", authors=["Jonathan Moeller"], published_date="2026-06-29")
    found = repair.plan(now, file, repair.folder_of("Hayden Hall/Crossing Blades (498)"))
    assert found.reasons == ["folder", "title", "match"]
    assert {c["field"]: c["after"] for c in found.changes} == {
        "title": "Crossing Blades", "authors": ["Hayden Hall"], "series": None, "identifiers": {"isbn": "978"}}


@pytest.mark.parametrize("author, folder", [
    ("J.J. Mulder", "Mulder, J.J_/Save the Game (1)"), ("Benjamin Alire Sáenz", "Benjamin Alire Saenz/Save the Game (1)"),
    ("Лев Толстой", "Lev Tolstoi/Save the Game (1)"), ("Jo Nesbø", "Jo Nesbo/Save the Game (1)"),
    ("Anne Rice", "Unknown/Save the Game (1)"), ("Anne Rice", ""),
])
def test_folders_that_are_fine(api_app, author, folder):
    from cps.services import metadata_repair as repair
    file = repair.FileMetadata(title="Save the Game", authors=[author])
    assert repair.plan(snapshot(title="Save the Game", authors=[author]), file, repair.folder_of(folder)) is None


def test_the_number_in_the_title_corrects_the_same_series(check):
    now = {"title": "Playing Deep (Miami Piranhas Book 5)", "authors": ["Beth Bolden"], "identifiers": {"kobo": "playing-dirty-58"}}
    _reasons, after = check({**now, "series": {"name": "Miami Piranhas", "index": "1.0"}}, now["title"], now["authors"])
    assert after["series"] == {"name": "Miami Piranhas", "index": "5.0"}
    _reasons, after = check({**now, "series": {"name": "Miami Piranhas", "index": "5.0"}}, now["title"], now["authors"])
    assert "series" not in after


@pytest.mark.parametrize("now, title, authors", [
    ({"title": "The Devils", "authors": ["Joe Abercrombie"]}, "The Devils: A Novel", ["Abercrombie, Joe"]),
    ({"title": "Heroes", "authors": ["Stephen Fry"], "identifiers": {"kobo": "heroes-82"}},
     "Heroes: The Greek Myths Reimagined", ["Stephen Fry"]),
    ({"title": "I'm Your Guy", "authors": ["Sarina Bowen"], "identifiers": {"kobo": "i-m-your-guy-3"}},
     "I'm Your Guy", ["Sarina Bowen"]),
    ({"title": "The Vampire Lestat", "authors": ["Anne Rice"]}, "Unknown", ["Unknown"]),
    ({"title": "Dune", "authors": ["Frank Herbert"]}, "Dune", []),
])
def test_books_that_are_fine(check, now, title, authors):
    assert check(now, title, authors) is None


def test_a_hand_written_description_survives_an_author_mismatch(check):
    """Nothing points to a fetch here, so what the file can't replace stays."""
    _reasons, after = check({"title": "Quiet", "authors": ["Real Name"], "description": "My notes"}, "Quiet", ["Scanner Bot"])
    assert after == {"authors": ["Scanner Bot"]}


def test_a_broken_file_is_no_verdict(api_app, tmp_path):
    from cps.services import metadata_repair as repair
    (tmp_path / "x.epub").write_bytes(b"not a zip")
    assert repair.read_file(str(tmp_path / "x.epub")) is None
    assert repair.read_file(str(tmp_path / "missing.epub")) is None


@pytest.fixture
def wrong_book(api_app):
    """A book of Adam Vex's under Jack Kerouac's name, as 4.x left them."""
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    session, now = calibre_db.session, datetime.now(timezone.utc)
    book = db.Books("Hotel On the Road", "Hotel On the Road", "Kerouac, Jack", now, datetime(1976, 12, 28), 3.0, now,
                    "x/y", None, [], [])
    session.add(book)
    session.flush()
    book.path = f"Jack Kerouac/Hotel On the Road ({book.id})"
    book.authors.append(db.Authors("Jack Kerouac", "Kerouac, Jack"))
    book.series.append(db.Series("Wrong Series", "Wrong Series"))
    book.comments.append(db.Comments("A classic of freedom", book.id))
    book.data.append(db.Data(book.id, "EPUB", 10, "Hotel"))
    book.identifiers.append(db.Identifiers("the-original-scroll-2", "kobo", book.id))
    session.commit()
    folder = os.path.join(config.get_book_path(), book.path)
    os.makedirs(folder)
    epub(os.path.join(folder, "Hotel.epub"), "Hotel On the Road", ["Adam Vex"], "<dc:publisher>Vex Press</dc:publisher>")
    book_id = book.id
    yield book_id
    calibre_db.session.rollback()
    cleanup = api_app.test_client()
    login(cleanup, "admin")
    cleanup.delete(f"/api/v1/books/{book_id}")


def _now(book_id):
    from cps import calibre_db
    from cps.services import metadata_history as history
    calibre_db.session.rollback()
    calibre_db.session.expire_all()
    return history.snapshot(calibre_db.get_book(book_id))


def _found(client):
    items, after = {}, 0
    while after is not None:
        part = client.get(f"{URL}?after={after}").get_json()
        items.update({i["book_id"]: i for i in part["items"]})
        after = part["next"]
    return items


def test_repair_and_undo(admin_client, wrong_book):
    from cps.services import metadata_history as history
    before = _now(wrong_book)
    assert _found(admin_client)[wrong_book]["reasons"] == ["author", "match"]
    resp = admin_client.post(URL, json={"ids": [wrong_book]}).get_json()
    assert resp == {"done": [wrong_book], "failed": [], "looking_up": False}
    after = _now(wrong_book)
    assert after["authors"] == ["Adam Vex"] and after["publisher"] == "Vex Press"
    assert not after["series"] and not after["description"] and not after["published_date"] and not after["identifiers"]
    assert wrong_book not in _found(admin_client)
    # What it emptied is the gap run's to fill, and the Review page doesn't take it for a fetch.
    assert wrong_book in history.books_with_gaps({"description"})
    assert history.attempts([wrong_book]) == {}

    fetch = admin_client.get(f"/api/v1/books/{wrong_book}/metadata-fetch").get_json()["fetch"]
    assert fetch["providers"] == ["Book file"]
    assert admin_client.post(f"/api/v1/books/{wrong_book}/metadata-fetch/undo",
                             json={"id": fetch["id"]}).get_json() == {"kept": []}
    assert _now(wrong_book) == before


def test_a_book_marked_as_correct_stays_off_the_list(api_app, admin_client, wrong_book):
    from cps import calibre_db, config
    reader = api_app.test_client()
    login(reader, "reader")
    kept = URL + "/kept"
    assert reader.post(kept, json={"id": wrong_book}).status_code == 403
    assert reader.delete(kept).status_code == 403
    for bad in ({}, {"id": "x"}, {"id": None}, []):
        assert admin_client.post(kept, json=bad).status_code == 400
    assert admin_client.post(kept, json={"id": 999999}).status_code == 404
    assert admin_client.delete(kept + "?id=x").status_code == 400

    assert admin_client.post(kept, json={"id": wrong_book}).get_json() == {"kept": 1}
    assert wrong_book not in _found(admin_client)
    assert admin_client.get(f"{URL}?after={wrong_book - 1}").get_json()["kept"] == 1
    assert admin_client.delete(f"{kept}?id={wrong_book}").get_json() == {"kept": 1}
    assert wrong_book in _found(admin_client)

    admin_client.post(kept, json={"id": wrong_book})
    calibre_db.session.rollback()
    calibre_db.create_functions(config)
    calibre_db.get_book(wrong_book).title = "Hotel On Fire"       # something changed it again
    calibre_db.session.commit()
    assert wrong_book in _found(admin_client)
    admin_client.delete(kept)


def test_a_repair_from_the_folder_lasts_while_the_file_is_still_wrong(admin_client, wrong_book):
    from cps import calibre_db, config
    path = os.path.join(config.get_book_path(), calibre_db.get_book(wrong_book).path)
    right = os.path.join(config.get_book_path(), f"Adam Vex/Hotel On the Road ({wrong_book})")
    os.makedirs(os.path.dirname(right), exist_ok=True)
    os.rename(path, right)
    calibre_db.get_book(wrong_book).path = os.path.relpath(right, config.get_book_path())
    calibre_db.session.commit()
    epub(os.path.join(right, "Hotel.epub"), "Hotel On the Road", ["Jack Kerouac"])
    assert _found(admin_client)[wrong_book]["reasons"] == ["folder", "match"]
    assert admin_client.post(URL, json={"ids": [wrong_book]}).get_json()["done"] == [wrong_book]
    assert _now(wrong_book)["authors"] == ["Adam Vex"]
    assert wrong_book not in _found(admin_client)
    fetch = admin_client.get(f"/api/v1/books/{wrong_book}/metadata-fetch").get_json()["fetch"]
    admin_client.post(f"/api/v1/books/{wrong_book}/metadata-fetch/undo", json={"id": fetch["id"]})
    assert _now(wrong_book)["authors"] == ["Jack Kerouac"]


def test_the_import_backup_is_the_last_witness(admin_client, wrong_book, tmp_path, monkeypatch):
    """The book, its file and its folder all say Jack Kerouac."""
    from cps import calibre_db, config, paths
    book = calibre_db.get_book(wrong_book)
    day = book.timestamp.strftime("%Y-%m-%d")
    calibre_db.create_functions(config)
    for identifier in list(book.identifiers):
        calibre_db.session.delete(identifier)
    calibre_db.session.commit()

    def with_page(path, author, page):
        epub(path, "Hotel On the Road", [author])
        with zipfile.ZipFile(path, "a") as z:
            z.writestr("1.xhtml", page)
        return path
    with_page(os.path.join(config.get_book_path(), calibre_db.get_book(wrong_book).path, "Hotel.epub"),
              "Jack Kerouac", "<html><head><title>x</title></head><body>the text&#160;of <b>the</b> book</body></html>")
    monkeypatch.setattr(paths, "processed_books_dir", lambda *parts: os.path.join(str(tmp_path), *parts))
    os.makedirs(tmp_path / "imported")

    def backup(page):
        with zipfile.ZipFile(tmp_path / "imported" / f"{day}-imported.zip", "w") as z:
            z.write(with_page(str(tmp_path / "b.epub"), "Adam Vex", page), "x/Adam Vex - Hotel On the Road.epub")
    assert wrong_book not in _found(admin_client)
    backup("another book's text")
    assert wrong_book not in _found(admin_client)
    backup("the text of the book")
    assert _found(admin_client)[wrong_book]["reasons"] == ["original"]
    library_file = os.path.join(config.get_book_path(), calibre_db.get_book(wrong_book).path, "Hotel.epub")
    with_page(library_file, "Jack Kerouac", "the text of the book, by Adam Vex and Jack Kerouac")
    backup("the text of the book, by Adam Vex and Jack Kerouac")
    assert wrong_book not in _found(admin_client)
    with_page(library_file, "Jack Kerouac", "the text of the book")
    backup("the text of the book")
    assert admin_client.post(URL, json={"ids": [wrong_book]}).get_json()["done"] == [wrong_book]
    after = _now(wrong_book)
    assert after["authors"] == ["Adam Vex"] and not after["series"] and not after["description"]
    assert wrong_book not in _found(admin_client)


def test_the_lookup_is_queued_for_the_repaired_books(admin_client, wrong_book):
    from cps.services import task_jobs
    assert admin_client.post(URL, json={"ids": [wrong_book, 999999], "lookup": True}).get_json()["failed"][0]["id"] == 999999
    job = task_jobs.store().list(kind="metadata_repair", limit=1)[0]
    assert job.payload == {"book_ids": [wrong_book]}
    task_jobs.store().request_cancel(job.id)


def test_a_new_cover_is_part_of_the_lookup(admin_client, wrong_book):
    from cps.services import task_jobs
    assert "cover_url" in _found(admin_client)[wrong_book]
    for bad in ([999999], ["x"], "x"):
        assert admin_client.post(URL, json={"ids": [wrong_book], "lookup": True, "covers": bad}).status_code == 400
    admin_client.post(URL, json={"ids": [wrong_book], "lookup": True, "covers": [wrong_book]})
    job = task_jobs.store().list(kind="metadata_repair", limit=1)[0]
    assert job.payload == {"book_ids": [wrong_book], "covers": [wrong_book]}
    task_jobs.store().request_cancel(job.id)


def test_only_admins(reader_client):
    assert reader_client.get(URL).status_code == 403
    assert reader_client.post(URL, json={"ids": [1]}).status_code == 403


def test_bad_ids(admin_client):
    for body in ({}, {"ids": []}, {"ids": ["1"]}, {"ids": list(range(1, 60))}, []):
        assert admin_client.post(URL, json=body).status_code == 400
