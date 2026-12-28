# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What CWA may download with nobody watching, and when it looks (cps/services)."""

import importlib.util
import sys
import types
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SERVICES = Path(__file__).resolve().parents[2] / "cps" / "services"


def _load(name, package):
    spec = importlib.util.spec_from_file_location("{}.{}".format(package, name), SERVICES / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_pkg = types.ModuleType("wanted_under_test")
_pkg.__path__ = [str(SERVICES)]
sys.modules["wanted_under_test"] = _pkg
m = _load("wanted_match", "wanted_under_test")
d = _load("release_dates", "wanted_under_test")

BOOK = {"title": "A Court of Forgotten Melody", "authors": ["Sarah J. Maas"], "language": "eng",
        "isbns": ["9781639733316"], "series": "A Court of Thorns and Roses", "series_index": "6"}
MESSIAH = {"title": "Dune Messiah", "authors": ["Frank Herbert"], "language": None, "isbns": [],
           "series": "Dune", "series_index": "2"}


@pytest.mark.parametrize("title, authors, isbns, index, grade", [
    ("A Court of Forgotten Melody", ["Sarah J. Maas"], [], None, m.SURE),
    ("A Court of Forgotten Melody: A Novel", ["Maas, Sarah J."], [], "6", m.SURE),
    ("A Court of Forgotten Melody (A Court of Thorns and Roses, Book 6)", ["Sarah J. Maas"], [], None, m.SURE),
    ("Something else entirely", [], ["978-1-63973-331-6"], None, m.SURE),
    ("A Court of Forgotten Melody", [], [], None, m.UNSURE),
    ("A Court of Forgotten Melody and Song", ["Sarah J. Maas"], [], None, m.UNSURE),
    ("A Court of Forgotten Melody", ["Jane Doe"], [], None, m.NO),
    ("A Court of Forgotten Melody", ["Sarah J. Maas"], [], "5", m.NO),
    ("A Court of Forgotten Melody (Book 5)", ["Sarah J. Maas"], [], None, m.NO),
    ("Summary of A Court of Forgotten Melody", ["Sarah J. Maas"], [], None, m.NO),
    ("A Court of Forgotten Melody: Sampler", ["Sarah J. Maas"], ["9781639733316"], None, m.NO),
    ("A Court of Silver Flames", ["Sarah J. Maas"], [], None, m.NO),
])
def test_described_book(title, authors, isbns, index, grade):
    assert m.grade_book(BOOK, title, authors, isbns, index)[0] == grade


@pytest.mark.parametrize("name, grade", [
    ("Sarah J Maas - A Court of Forgotten Melody (2027) (retail) (epub)", m.SURE),
    ("A.Court.of.Forgotten.Melody.by.Sarah.J.Maas.ENGLISH.EPUB", m.SURE),
    ("Maas, Sarah J - [A Court of Thorns and Roses 06] - A Court of Forgotten Melody.epub", m.SURE),
    ("A Court of Forgotten Melody EPUB", m.UNSURE),
    ("Sarah J Maas - A Court of Forgotten Melody - Fan Edition Leak", m.UNSURE),
    ("Sarah J Maas - A Court of Thorns and Roses 05 - A Court of Forgotten Melody", m.NO),
    ("Sarah J Maas - A Court of Thorns and Roses Box Set incl A Court of Forgotten Melody", m.NO),
    ("Sarah J Maas - A Court of Silver Flames epub", m.NO),
])
def test_release_name(name, grade):
    assert m.grade_release(BOOK, name)[0] == grade


def test_a_title_inside_another_title():
    dune = {"title": "Dune", "authors": ["Frank Herbert"], "language": None, "isbns": []}
    assert m.grade_release(dune, "Frank Herbert - Children of Dune epub")[0] == m.UNSURE
    assert m.grade_release(dune, "Frank Herbert - Dune epub")[0] == m.SURE
    assert m.grade_book(dune, "Children of Dune", ["Frank Herbert"])[0] == m.NO
    assert m.grade_book(dune, "Dune: The Deluxe Hardback", ["Frank Herbert"])[0] == m.UNSURE
    assert m.grade_book(MESSIAH, "Dune", ["Frank Herbert"])[0] == m.NO
    assert m.grade_book(dune, "Dune (Book 2)", ["Frank Herbert"])[0] == m.UNSURE


@pytest.mark.parametrize("title, author, name, grade", [
    ("Emma", "Jane Austen", "Emma by Jane Austen.epub", m.SURE),
    ("Emma", "Jane Austen", "Deep Water by Emma Bamford EPUB", m.NO),
    ("Emma", "Jane Austen", "Emma EPUB", m.UNSURE),
    ("War and Peace", "Leo Tolstoy", "War and Peace - Leo Tolstoi epub", m.UNSURE),
    ("Der Vorleser", "Bernhard Schlink", "Der Vorleser - Bernhard Schlink (epub version)", m.SURE),
    ("Daisy Jones & The Six", "Taylor Jenkins Reid", "Daisy Jones and The Six by Taylor Jenkins Reid EPUB", m.SURE),
])
def test_names_a_real_source_gave(title, author, name, grade):
    assert m.grade_release({"title": title, "authors": [author], "language": "eng", "isbns": []}, name)[0] == grade


def test_a_name_that_is_also_a_language():
    woods = {"title": "In the Woods", "authors": ["Tana French"], "language": "eng"}
    assert m.language_in_name(woods, "In the Woods by Tana French EPUB") is None
    assert m.language_in_name(woods, "In the Woods by Tana French German EPUB") == "deu"
    assert m.language_in_name(BOOK, "A Court of Forgotten Melody French EPUB") == "fra"
    both = m.language_in_name(BOOK, "A Court of Forgotten Melody German English EPUB")
    assert m.grade_language(BOOK, both)[0] == m.UNSURE


def test_language_and_format():
    assert m.grade_language(BOOK, "eng")[0] == m.SURE
    assert m.grade_language(BOOK, "deu")[0] == m.NO
    assert m.grade_language(BOOK, None)[0] == m.SURE  # English
    assert m.grade_language(dict(BOOK, language="deu"), None)[0] == m.UNSURE
    assert m.grade_language(MESSIAH, None)[0] == m.SURE  # any language will do
    assert m.grade_formats(["EPUB", "xyz"], {"epub"})[0] == m.SURE
    assert m.grade_formats([], {"epub"})[0] == m.UNSURE
    assert m.grade_formats(["exe"], {"epub"})[0] == m.NO


def test_other_scripts():
    book = {"title": "Мастер и Маргарита", "authors": ["Михаил Булгаков"], "language": None, "isbns": []}
    assert m.grade_book(book, "Мастер и Маргарита", ["Булгаков, Михаил"])[0] == m.SURE
    assert m.grade_book(book, "Белая гвардия", ["Михаил Булгаков"])[0] == m.NO


def test_isbn10_is_the_same_as_isbn13():
    assert m.isbn("0-306-40615-2") == m.isbn("9780306406157") == "9780306406157"
    assert m.isbn("nope") is None


def test_a_format_is_no_volume_number():
    book = {"title": "The Way of Kings", "authors": ["Brandon Sanderson"], "series": "The Stormlight Archive",
            "series_index": 1, "language": None, "isbns": []}
    assert m.grade_release(book, "The Way of Kings by Brandon Sanderson AZW3")[0] == m.SURE
    assert m.numbers("Words of Radiance 2 fb2") == {"2"}


def test_a_graphic_novel_is_another_book():
    graphic = {"title": "The Hobbit: A Graphic Novel", "authors": ["J. R. R. Tolkien"], "language": None}
    assert m.grade_release(graphic, "J. R. R. Tolkien - The Hobbit.epub")[0] == m.NO
    assert m.title_words("Piranesi: A Fantasy Novel") == ["piranesi"]


# ---- the file for a book somebody clicked on; most names are from a real Shelfmark ----

def _asked(title, author, **extra):
    return dict({"title": title, "authors": [author], "language": None}, **extra)


PERSUASION = _asked("Persuasion", "Jane Austen")
TIME_MACHINE = _asked("The Time Machine", "H. G. Wells")
FRANKENSTEIN = _asked("Frankenstein", "Mary Shelley")
DRACULA = _asked("Dracula", "Bram Stoker")
PRIDE = _asked("Pride and Prejudice", "Jane Austen")
DUNE = _asked("Dune", "Frank Herbert", series="Dune", series_index=1)
HOBBIT = _asked("The Hobbit, or There and Back Again", "J.R.R. Tolkien", series="Middle Earth", series_index=1)
SAPIENS = _asked("Sapiens: A Brief History of Humankind", "Yuval Noah Harari")


@pytest.mark.parametrize("book, name", [
    (TIME_MACHINE, "The Time Machine by H G Wells [republicV]"),
    (TIME_MACHINE, "HG Wells - The Time Machine.epub"),
    (_asked("A Study in Scarlet", "Arthur Conan Doyle", series="Sherlock Holmes", series_index=1),
     "A Study in Scarlet by Sir Arthur Conan Doyle"),
    (FRANKENSTEIN, "Frankenstein by Mary Shelley EPUB"),
    (FRANKENSTEIN, "Frankenstein - Mary Wollstonecraft Shelley-viny"),
    (FRANKENSTEIN, "ebook - Mary Shelley - Frankenstein, or the Modern Prometheus.zi"),
    (DRACULA, "Dracula - Bram Stoker [EN EPUB MOBI] [ebook] [ps]"),
    (DRACULA, "Bram Stoker Dracula 2013 RETAiL ePUB eBOOK-OBTUSE"),
    (DRACULA, "Bram Stoker\\'s Dracula [PDF]"),
    (DRACULA, "dracula by bram stroker.epub"),
    (PRIDE, "Jane Austen - Pride and Prejudice (Penguin Classics) (epub,mobi)"),
    (PRIDE, "Pride and Prejudice by Jane Austen eBooK -LegalTorrents"),
    (DUNE, "Dune by Frank Herbert EPUB"),
    (DUNE, "Dune Chronicles 01 - Dune - Frank Herbert.epub"),
    (HOBBIT, "J. R. R. Tolkien - The Hobbit.fb2"),
    (HOBBIT, "Hobbit_ Or There and Back Again, The - J. R. R. Tolkien-viny"),
    (_asked("The Fellowship of the Ring", "J.R.R. Tolkien", series="The Lord of the Rings", series_index=1),
     "Fellowship of the Ring, The - J. R. R. Tolkien-viny"),
    (_asked("1984", "George Orwell"), "George Orwell - 1984 [PDF]"),
    (SAPIENS, "Sapiens: A Brief History of Humankind by Yuval Noah Harari EPUB"),
    (_asked("Atomic Habits", "James Clear", subtitle="An Easy & Proven Way to Build Good Habits"),
     "Atomic Habits: An Easy and Proven Way to Build Good Habits by James Clear EPUB"),
    (_asked("Catch-22", "Joseph Heller"), "Joseph Heller - Catch-22"),
    (_asked("The Handmaid's Tale", "Margaret Atwood"), "Margaret Atwood - The Handmaids Tale (epub)"),
    (_asked("Der Vorleser", "Bernhard Schlink"), "Der Vorleser - Bernhard Schlink (epub version)"),
])
def test_the_file_is_the_book(book, name):
    assert m.pick_grade(book, name) == m.FITS


@pytest.mark.parametrize("book, name", [
    (TIME_MACHINE, "the time machine"),  # no author
    (PRIDE, "Pride And Prejudice EPUB"),
    (SAPIENS, "Sapiens - Yuval Noah Harari.epub"),  # no subtitle
    (DUNE, "Frank Herbert Dune [ebook][spanish]"),
    (FRANKENSTEIN, "Frankenstein - Mary Shelley pt br"),
])
def test_the_file_will_do_when_nothing_fits_better(book, name):
    assert m.pick_grade(book, name) == m.WEAK


@pytest.mark.parametrize("book, name", [
    (PERSUASION, "Influence: The Psychology of Persuasion by Robert Cialdini EPUB"),
    (PERSUASION, "Persuasion-viny"),
    (TIME_MACHINE, "2 novels - The Time Machine/The Invisible Man - H.G Wells (epub"),
    (TIME_MACHINE, "Timelines: Stories Inspired by H.G. Wells' The Time Machine EPUB"),
    (FRANKENSTEIN, "Frankenstein Remade - Marly Shelley"),
    (DRACULA, "Curse of Dracula by Kathryn Ann Kingsley EPUB"),
    (DRACULA, "Bram Stoker - Dracula: Graphic Novel [eBook] PDF"),
    (HOBBIT, "Sir. J.R.R. Tolkien The Hobbit (comic strips)"),
    (DUNE, "Dune Messiah by Frank Herbert EPUB"),
    (DUNE, "Frank Herbert Children Of Dune 2008 RETAiL eBOOK-DiSTRiBUTiON"),
    (DUNE, "Frank Herbert - Dune 1: God Emperor of Dune"),
    (DUNE, "Dune series by Brian Herbert EPUB"),
    (DUNE, "Frank Herbert - Dune II [ebook]"),
    (HOBBIT, "Exploring J.R.R. Tolkien's The Hobbit by Corey Olsen ePUB eBOOK-"),
    (_asked("The Hobbit: A Graphic Novel", "J. R. R. Tolkien"), "J. R. R. Tolkien - The Hobbit.fb2"),
    (_asked("1984", "George Orwell"),
     "Ministry of Truth: A Biography of George Orwell's 1984 by Dorian Lynskey EPUB"),
    (SAPIENS, "Sapiens and Homo Deus by Yuval Noah Harari (.epub)"),
    (_asked("Dune: Messiah", "Frank Herbert"), "Dune - Frank Herbert.epub"),
    (dict(DUNE, language="eng"), "Frank Herbert Dune [ebook][spanish]"),
])
def test_the_file_could_be_another_book(book, name):
    assert m.pick_grade(book, name) == m.NO


def test_an_author_given_beside_the_name():
    assert m.pick_grade(DUNE, "Dune", ["Herbert, Frank"]) == m.FITS
    assert m.pick_grade(DUNE, "Dune", ["Somebody Else"]) == m.NO


# ---- release dates --------------------------------------------------------------------

def _record(when, provider="itunes", **extra):
    parsed, rough = d.parse(when)
    return dict({"title": BOOK["title"], "authors": BOOK["authors"], "date": parsed, "rough": rough, "isbns": [],
                 "cover": None, "series": None, "series_index": None, "language": None, "provider": provider,
                 "provider_name": provider, "provider_id": "1"}, **extra)


def test_dates_are_read():
    assert d.parse("2027-01-12T08:00:00Z") == (date(2027, 1, 12), False)
    assert d.parse("2027") == (date(2027, 1, 1), True)
    assert d.parse("2027-01-01") == (date(2027, 1, 1), True)
    assert d.parse("2027-03") == (date(2027, 3, 1), False)
    assert d.parse("") == d.parse(None) == d.parse("2027-13-40") == (None, False)


def test_which_date_wins():
    # A new edition of an old book isn't an upcoming book.
    (book,) = d.group([_record("2027-02-24"), _record("2021-05-05", "hardcover")])
    assert book["date"] == date(2021, 5, 5)
    # An exact date beats "some time that year", and two providers can mean 1 January.
    (book,) = d.group([_record("2027-01-01", "ibdb"), _record("2027-01-12")])
    assert (book["date"], book["rough"]) == (date(2027, 1, 12), False)
    (book,) = d.group([_record("2027-01-01", "ibdb"), _record("2027-01-01")])
    assert (book["date"], book["rough"]) == (date(2027, 1, 1), False)


def test_other_books_and_languages_do_not_set_the_date():
    records = [_record("2027-01-12"), _record("2026-01-05", title="A Court of Silver Flames"),
               _record("2026-12-01", language="deu")]
    assert d.for_book(BOOK, records)[:3] == (date(2027, 1, 12), False, "itunes")
    assert d.for_book(BOOK, [])[:3] == (None, False, None)


def _wanted(when=None, source="itunes", rough=0, created="2026-12-20T10:00:00Z"):
    return {"release_date": when, "date_rough": rough, "date_source": source, "created_at": created}


def test_daily_for_two_weeks_then_weekly():
    wanted = _wanted("2027-01-12")
    now = datetime(2026, 12, 23, 9).astimezone()
    assert d.first_try(wanted, now) == datetime(2027, 1, 12, 6).astimezone()
    tries, moment = 0, d.first_try(wanted, now)
    while moment < datetime(2028, 1, 12, 6).astimezone():
        tries, moment = tries + 1, d.next_try(wanted, moment)
    assert tries == 65  # 14 daily ones, the 15th day, then one a week


def test_books_without_a_date():
    now = datetime(2026, 12, 23, 9).astimezone()
    unknown, out = _wanted(source=None), _wanted(source=d.OUT, created="2026-12-23T07:00:00Z")
    assert d.first_try(unknown, now) == now
    assert d.next_try(unknown, now) == datetime(2026, 12, 30, 6).astimezone()
    assert d.next_check(unknown, now) == now + timedelta(days=7)
    assert d.next_try(out, now) == datetime(2026, 12, 24, 6).astimezone()
    assert d.next_check(out, now) is None


def test_when_the_date_is_checked_again():
    now = datetime(2026, 12, 23, 9).astimezone()
    assert d.next_check(_wanted("2027-06-01"), now) == now + timedelta(days=7)
    assert d.next_check(_wanted("2027-01-09"), now) == now + timedelta(days=3)  # 14 days before it
    assert d.next_check(_wanted("2026-12-30"), now) == now + timedelta(days=1)
    assert d.next_check(_wanted("2026-12-23"), now) is None
    assert d.next_check(_wanted("2027-06-01", source=d.TYPED), now) is None
    assert d.next_check(_wanted("2027-01-01", rough=1), now) == now + timedelta(days=7)
