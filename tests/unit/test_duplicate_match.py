# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What counts as a copy of the same book (cps/duplicate_match.py)."""

from types import SimpleNamespace

import pytest

from cps.duplicate_match import doubt, has_no_title, match_author, match_title, split_copies

pytestmark = pytest.mark.unit

CRITERIA = {"title": True, "author": True, "language": True, "series": False, "publisher": False, "format": False}


def book(book_id, lang="eng", series=None, index=1.0, formats=("EPUB",), author="Frank Herbert"):
    return SimpleNamespace(
        id=book_id, series_index=index,
        authors=[SimpleNamespace(name=author)] if author else [],
        languages=[SimpleNamespace(lang_code=code) for code in ([lang] if isinstance(lang, str) else lang or [])],
        series=[SimpleNamespace(name=series)] if series else [],
        data=[SimpleNamespace(format=fmt) for fmt in formats])


def ids(groups):
    return sorted(sorted(b.id for b in group) for group in groups)


@pytest.mark.parametrize("one, other", [
    ("Don\u2019t Look Now", "Don't look now"),
    ("Spider-Man: Blue", "Spider Man  Blue"),
    ("Les Misérables", "Les Miserables"),
    ("Pride & Prejudice", "Pride and Prejudice"),
    ("Wow!", "Wow"),
    ("soft\u00adhyphen", "Softhyphen"),
])
def test_titles_that_are_the_same(one, other):
    assert match_title(one) == match_title(other)


@pytest.mark.parametrize("one, other", [
    ("Dune", "Dune Messiah"),
    ("Saga, Vol. 1", "Saga, Vol. 2"),
    ("Programming in C++", "Programming in C"),
    ("Programming in C#", "Programming in C"),
    ("мой", "мои"),
    ("がく", "かく"),
    ("?", "!"),
])
def test_titles_that_are_not(one, other):
    assert match_title(one) != match_title(other)


def test_what_a_person_should_look_at():
    one, other = book(1, series="Ranma"), book(2, series="Inuyasha")
    assert doubt([one, other], CRITERIA) == "other_series"
    assert doubt([book(1, series="Ranma"), book(2)], CRITERIA) is None
    assert doubt([book(1), book(2, formats=("CBZ",))], CRITERIA) == "comic_and_text"
    assert doubt([book(1, formats=("CBR",)), book(2, formats=("CBZ", "EPUB")), book(3, formats=())], CRITERIA) is None
    assert doubt([book(1, author="Unbekannt"), book(2, author="Unbekannt")], CRITERIA) == "unknown_author"
    assert has_no_title("Inconnu") and has_no_title("未知")


def test_other_isbns_are_other_editions():
    def edition(book_id, *isbns):
        found = book(book_id)
        found.identifiers = [SimpleNamespace(type="isbn", val=isbn) for isbn in isbns]
        return found
    dune, short, other = "9780441013593", "0-441-01359-7", "978-0-441-17271-9"
    assert doubt([edition(1, dune), edition(2, other)], CRITERIA) == "other_edition"
    assert doubt([edition(1, dune), edition(2, short)], CRITERIA) is None
    assert doubt([edition(1, dune), edition(2, other, dune), edition(3), edition(4, "n/a")], CRITERIA) is None


def test_author_in_front_of_the_title():
    assert match_title("Homer, The Iliad", "Homer") == match_title("Homer - The Iliad", "Homer") == "the iliad"
    assert match_title("Emma Brown", "Emma") == "emma brown"


def test_authors():
    assert len({match_author(n) for n in ("J.R.R. Tolkien", "J. R. R. Tolkien", "JRR Tolkien",
                                          "Tolkien| J. R. R.")}) == 1
    assert match_author("Emily Brontë") == match_author("Emily Bronte")
    assert match_author("Martin Luther King| Jr.") == "martin luther king jr"
    assert match_author("Emily Brontë") != match_author("Anne Brontë")
    assert match_author("Unknown") == match_author("") == match_author(None) == "unknown"


def test_no_title():
    assert has_no_title("Unknown") and has_no_title(None) and has_no_title(" untitled ")
    assert not has_no_title("The Unknown")


def test_volumes_of_a_series_are_not_copies():
    assert split_copies([book(1, series="Saga", index=1), book(2, series="Saga", index=2)]) == []
    # two copies of volume 1, one of volume 2
    assert ids(split_copies([book(1, series="Saga", index=1), book(2, series="saga", index=1),
                             book(3, series="Saga", index=2)])) == [[1, 2]]
    assert ids(split_copies([book(1, series="Dune", index=1), book(2)])) == [[1, 2]]
    # numbered in different series: nothing says these differ
    assert ids(split_copies([book(1, series="Discworld", index=3), book(2, series="Witches", index=1)])) == [[1, 2]]


def test_an_audiobook_is_not_a_copy_of_the_ebook():
    assert split_copies([book(1, formats=["M4B"]), book(2, formats=["EPUB"])]) == []
    assert ids(split_copies([book(1, formats=["M4B"]), book(2, formats=["mp3"])])) == [[1, 2]]
    assert ids(split_copies([book(1, formats=["EPUB", "MP3"]), book(2, formats=["PDF"])])) == [[1, 2]]


def test_languages():
    assert split_copies([book(1, "eng"), book(2, "deu")]) == []
    assert ids(split_copies([book(1, "eng"), book(2, "deu")], by_language=False)) == [[1, 2]]
    assert ids(split_copies([book(1, ["fra", "eng"]), book(2, ["eng", "fra"])])) == [[1, 2]]
    # no language: listed with the one that has it, but not when it could be either of two
    assert ids(split_copies([book(1, "eng"), book(2, None), book(3, "und")])) == [[1, 2, 3]]
    assert ids(split_copies([book(1, "eng"), book(2, "deu"), book(3, None)])) == []


def test_doubt():
    assert doubt([book(1), book(2)], CRITERIA) is None
    assert doubt([book(1), book(2, None)], CRITERIA) == "unknown_language"
    assert doubt([book(1), book(2, None)], {**CRITERIA, "language": False}) is None
    assert doubt([book(1, None), book(2, None)], CRITERIA) is None
    assert doubt([book(1, author=None), book(2, author="Unknown")], CRITERIA) == "unknown_author"
    assert doubt([book(1), book(2)], {**CRITERIA, "author": False}) == "loose_criteria"
