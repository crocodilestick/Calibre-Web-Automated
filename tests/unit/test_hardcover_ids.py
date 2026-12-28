# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Which Hardcover result the ID lookup takes for a book, and how a run looks from other web workers."""

import pytest

from cps import metadata_match as matching
from cps.metadata_provider.hardcover import Hardcover
from cps.services import hardcover_ids
from cps.services.Metadata import MetaRecord

pytestmark = pytest.mark.unit


def _rank(title, author, *results, isbn=None, series=None, index=None, other_titles=()):
    book = matching.Book(title=title, authors=[author], isbn=isbn)
    records = [MetaRecord(id=rid, title=name, authors=[by], url="", source=None, readers=readers, series=series,
                          other_titles=list(other_titles),
                          series_index=position, identifiers=ids)
               for rid, name, by, readers, position, ids in results]
    return hardcover_ids.rank(book, records, lambda r: Hardcover.calculate_confidence_score(
        r, title, [author], query_isbn=isbn, query_series=series, query_series_index=index))


def test_a_hyphen_does_not_hide_the_book_people_read():
    best = _rank("Moby-Dick", "Herman Melville", ("copy", "Moby-Dick", "Herman Melville", 7, None, {}),
                 ("real", "Moby Dick", "Herman Melville", 4160, None, {}))[0]
    assert best.result.id == "real" and best.score >= 0.95


def test_a_popular_first_volume_does_not_win():
    ranked = _rank("One Piece, Vol. 12", "Eiichiro Oda", ("v1", "One Piece, Vol. 1", "Eiichiro Oda", 9000, 1, {}),
                   ("v12", "One Piece, Vol. 12", "Eiichiro Oda", 300, 12, {}), series="One Piece", index=12)
    assert ranked[0].result.id == "v12" and ranked[0].grade == matching.SURE
    assert ranked[1].grade is None and ranked[1].score <= 0.5 and ranked[1].reason.startswith("Another volume")


@pytest.mark.parametrize("ours, theirs, author", [
    ("Harry Potter and the Chamber of Secrets", "Harry Potter and the Goblet of Fire", "J.K. Rowling"),
    ("Foundation and Empire", "Foundation and Earth", "Isaac Asimov"),
    ("Henry V", "Henry VI", "William Shakespeare"),
    ("Ready Player One", "Ready Player Two", "Ernest Cline"),
    ("The Final Empire", "The Final Empire (1 of 3)", "Brandon Sanderson"),
])
def test_a_sibling_alone_is_never_sure(ours, theirs, author):
    best = _rank(ours, author, ("sibling", theirs, author, 5000, 4, {}), series="Series", index=2)[0]
    assert best.grade is None and best.score <= 0.5


def test_the_same_isbn_is_enough_with_a_longer_title():
    best = _rank("Sapiens", "Yuval Noah Harari",
                 ("e", "Sapiens: A Brief History of Humankind", "Yuval Noah Harari", 90, None, {"isbn": "9780143111580"}),
                 isbn="978-0-14-311158-0")[0]
    assert best.grade == matching.SURE and best.score == 1.0


@pytest.mark.parametrize("ours, theirs", [("Mistborn: The Well of Ascension", "Mistborn Trilogy"), ("Us (Him #2)", "Him"),
                                          ("Coming In From the Cold", "The New Guy")])
def test_a_wrong_isbn_in_the_file_is_not_believed(ours, theirs):
    best = _rank(ours, "Same Author", ("wrong", theirs, "Same Author", 9000, None, {"isbn": "9780143111580"}),
                 isbn="9780143111580")[0]
    assert best.grade is None and best.reason.startswith("Same ISBN, but")


def test_an_isbn_on_a_near_empty_duplicate():
    ranked = _rank("Irresponsible Puckboy", "Eden Finley",
                   ("copy", "Irresponsible Puckboy", "Eden Finley", 1, None, {"isbn": "9780143111580"}), isbn="9780143111580")
    assert not hardcover_ids.settled(ranked)          # so the title is searched as well
    ranked = _rank("Irresponsible Puckboy", "Eden Finley",
                   ("copy", "Irresponsible Puckboy", "Eden Finley", 1, None, {"isbn": "9780143111580"}),
                   ("real", "Irresponsible Puckboy", "Eden Finley", 106, None, {}), isbn="9780143111580")
    assert ranked[0].result.id == "real" and hardcover_ids.settled(ranked)


def test_a_translated_title():
    best = _rank("Der Prozess", "Franz Kafka", ("trial", "The Trial", "Franz Kafka", 5000, None, {}),
                 other_titles=["El proceso", "Der Prozess"])[0]
    assert best.grade == matching.SURE and best.score >= 0.95
    best = _rank("Saga, Volume 2", "Brian K. Vaughan", ("set", "Saga Deluxe", "Brian K. Vaughan", 5000, None, {}),
                 other_titles=["Saga, Volume 2"])[0]
    assert best.grade is None


@pytest.mark.parametrize("ours, theirs", [("Saga, Volume 2", "Saga, Vol. 2"), ("Death Note, Vol. 10", "Death Note, Vol. 10: Deletion"),
                                          ("Berserk, Volume 3", "Berserk, Vol. 3")])
def test_one_volume_written_two_ways(ours, theirs):
    best = _rank(ours, "An Author", ("v", theirs, "An Author", 300, None, {}))[0]
    assert best.grade == matching.SURE and best.score >= 0.95


def test_a_surname_spelled_two_ways():
    best = _rank("The Idiot", "Fyodor Dostoyevsky", ("i", "The Idiot", "Fyodor Dostoevsky", 9000, None, {}))[0]
    assert best.grade == matching.SURE and best.score >= 0.85


def test_the_title_is_searched_before_title_and_author():
    book = matching.Book(title="Dune (Penguin Galaxy)", authors=["Frank Herbert"], isbn="9780143111580")
    assert hardcover_ids.queries(book) == ["9780143111580", "Dune", "Dune Frank Herbert"]
    assert hardcover_ids.queries(matching.Book(title="Berserk, Volume 3"))[:2] == ["Berserk, Volume 3", "Berserk, Vol. 3"]


def _titled(title, author, *results):
    """results: (id, title, readers, other titles)."""
    book = matching.Book(title=title, authors=[author])
    return hardcover_ids.rank(book, [
        MetaRecord(id=rid, title=name, authors=[author], url="", source=None, readers=readers, other_titles=list(others))
        for rid, name, readers, others in results], lambda r: Hardcover.calculate_confidence_score(r, title, [author]))


def test_the_book_with_a_subtitle_beats_a_collection_and_an_adaptation():
    best = _titled("Mythos", "Stephen Fry", ("set", "Mythos / Heroes", 20, ["Mythos"]),
                   ("real", "Mythos: The Greek Myths Retold", 2426, ["Mythos"]))[0]
    assert best.result.id == "real" and best.grade == matching.SURE and best.score >= 0.95
    best = _titled("Sapiens", "Yuval Noah Harari", ("comic", "The Birth of Humankind", 300, ["Sapiens"]),
                   ("real", "Sapiens: A Brief History of Humankind", 9000, ["Sapiens"]))[0]
    assert best.result.id == "real" and best.grade == matching.SURE
    assert _titled("Mythos", "Stephen Fry", ("set", "Mythos / Heroes", 20, ["Mythos"]))[0].grade is None


def test_a_translated_title_on_two_books_is_for_an_admin():
    german = "Harry Potter und der Gefangene von Askaban"
    ranked = _titled(german, "J.K. Rowling", ("one", "Harry Potter and the Sorcerer's Stone", 20000, [german]),
                     ("three", "Harry Potter and the Prisoner of Azkaban", 15000, [german]))
    assert {c.grade for c in ranked} == {matching.POSSIBLE}


def test_an_isbn_adds_the_edition_to_the_title_match():
    book = matching.Book(title="Heroes", authors=["Stephen Fry"], isbn="9780143111580")
    records = [MetaRecord(id="7", title=title, authors=["Stephen Fry"], url="", source=None, readers=900, identifiers=ids)
               for title, ids in (("Mortals and Monsters", {"hardcover-id": "7", "hardcover-edition": "70", "isbn": "9780143111580"}),
                                  ("Heroes", {"hardcover-id": "7"}))]
    ranked = hardcover_ids.rank(book, records, lambda r: (0.95, ""))
    assert len(ranked) == 1 and ranked[0].grade == matching.SURE
    assert ranked[0].result.identifiers["hardcover-edition"] == "70"


@pytest.mark.parametrize("ours, theirs", [("Mistborn: The Hero of Ages", "The Hero of Ages"),
                                          ("Heartstopper: Volume One", "Heartstopper #1: A Graphic Novel")])
def test_an_isbn_vouches_for_part_of_a_title(ours, theirs):
    assert _rank(ours, "An Author", ("e", theirs, "An Author", 90, None, {"isbn": "9780143111580"}),
                 isbn="9780143111580")[0].grade == matching.SURE


def test_nonsense_is_not_worth_a_review():
    book = matching.Book(title="Der Process", authors=["Franz Kafka"])
    ranked = hardcover_ids.rank(book, [MetaRecord(id="x", title="UX Design Process", authors=["Someone Else"], url="",
                                                  source=None)], lambda r: (0.4, ""))
    assert not hardcover_ids.worth_a_look(book, ranked)


def test_a_name_written_the_other_way_round():
    assert _rank("Ball Lightning", "Cixin Liu", ("b", "Ball Lightning", "Liu Cixin", 5, None, {}))[0].score == 0.95


def test_other_books_are_not_worth_a_review():
    book = matching.Book(title="My Family Recipes", authors=["Aunt Vera"])
    ranked = _rank("My Family Recipes", "Aunt Vera", ("x", "The Hobbit", "J.R.R. Tolkien", 90000, None, {}))
    assert not hardcover_ids.worth_a_look(book, ranked)


def test_one_run_at_a_time_and_a_dead_one_shows(monkeypatch, tmp_path):
    monkeypatch.setattr(hardcover_ids.generation, "shared_dir", lambda: str(tmp_path))
    first, second = hardcover_ids.RunLock(), hardcover_ids.RunLock()
    assert not hardcover_ids.running() and first.acquire()
    assert hardcover_ids.running() and not second.acquire()
    first.release()
    assert not hardcover_ids.running() and second.acquire()
    second.release()
    hardcover_ids.request_stop()
    assert hardcover_ids.stop_requested()
    hardcover_ids.clear_stop()
    assert not hardcover_ids.stop_requested()
