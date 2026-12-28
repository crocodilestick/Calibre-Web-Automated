# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Automatic fetching's rules: grades, a second opinion, filling gaps, the provider walk."""

from types import SimpleNamespace as NS

import pytest

from cps import metadata_match as mm

pytestmark = pytest.mark.unit

ALL = set(mm.FIELDS)
SAPIENS = mm.Book(title="Sapiens", authors=["Yuval Noah Harari"])


def about(text):
    """A description long enough to count as one."""
    return text + ": a history of everyone who ever lived."


def rec(title, authors=("Yuval Noah Harari",), **fields):
    base = dict(description=None, publisher=None, tags=[], series=None, series_index=None, publishedDate=None,
                rating=0, identifiers={}, cover="/static/generic_cover.svg", languages=[])
    return NS(title=title, authors=list(authors), **{**base, **fields})


class Provider:
    def __init__(self, name, *results, provides=None, answers=True):
        self.__name__, self.__id__ = name, name.lower()
        self.results, self.answers, self.queries = list(results), answers, []
        if provides is not None:
            self.provides = frozenset(provides)


def search(provider, query):
    provider.queries.append(query)
    return (provider.results, True) if provider.answers else ([], False)


def gather(book, *providers, missing=ALL, enabled=ALL, replace=False, **kw):
    return mm.gather(book, set(missing), set(enabled), providers, search, replace=replace, **kw)


# ── grades ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ours,theirs,expected", [
    ("Sapiens", "Sapiens", mm.SURE),
    ("Sapiens", "Sapiens: A Brief History of Humankind", mm.POSSIBLE),
    ("Sapiens: A Brief History of Humankind", "Sapiens", mm.POSSIBLE),
    ("Sapiens", "Sapiens: Summary and Analysis", None),
    ("Sapiens", "Sapiens: A Graphic History, Volume 1", None),
    ("Sapiens: A Graphic History", "Sapiens: A Brief History of Humankind", None),
    ("Sapiens", "Homo Deus", None),
    ("Sapiens", "Sapiens (2 of 3)", None),
    ("Sapiens (1 of 3)", "Sapiens (Part 2 of 3)", None),
    ("Sapiens (2 of 3)", "Sapiens (Part 2 of 3)", mm.SURE),
    ("Sapiens", "Sapiens (Dramatized Adaptation)", None),
    ("Sapiens", "Sapiens (Penguin Classics)", mm.SURE),
])
def test_grades(ours, theirs, expected):
    book = mm.Book(title=ours, authors=["Yuval Noah Harari"])
    assert mm.grade(book, rec(theirs)) == expected


def test_several_different_subtitles_are_no_answer():
    book = mm.Book(title="Mistborn", authors=["Brandon Sanderson"])
    results = [rec("Mistborn: The Final Empire", ["Brandon Sanderson"]),
               rec("Mistborn: Secret History", ["Brandon Sanderson"])]
    assert mm.best_match(results, book) is None
    assert mm.best_match(results[:1], book)[0] == mm.POSSIBLE


def test_another_language_is_another_book_unless_the_isbn_matches():
    book = mm.Book(title="Dune", authors=["Frank Herbert"], isbn="9780441013593", languages=frozenset(["eng"]))
    codes = {"French": {"fra"}, "English": {"eng"}}

    def languages_of(result):
        return codes.get((result.languages or [None])[0])
    french = rec("Dune", ["Frank Herbert"], languages=["French"])
    assert mm.grade(book, french, languages_of) is None
    assert mm.grade(book, rec("Dune", ["Frank Herbert"]), languages_of) == mm.SURE
    french.identifiers = {"isbn": "0441013597"}
    assert mm.grade(book, french, languages_of) == mm.SURE


def test_the_fullest_of_equal_matches_is_used():
    bare, full = rec("Sapiens"), rec("Sapiens", description=about("About us"), publisher="Harper")
    assert mm.best_match([bare, full], SAPIENS)[1] is full


# ── queries ───────────────────────────────────────────────────────────────

def test_isbn_is_searched_first_then_title_and_first_author():
    book = mm.Book(title="Sapiens: A Brief History (Unabridged)", authors=["Harari, Yuval Noah", "Someone Else"],
                   isbn="978-0-06-231609-7")
    assert book.queries() == ["9780062316097", "Sapiens: A Brief History Yuval Noah Harari",
                              "Sapiens Yuval Noah Harari"]


def test_a_book_without_title_or_isbn_is_not_searched():
    p = Provider("A", rec("Anything"))
    assert mm.Book(title="Unknown", authors=["Unknown"]).queries() == []
    assert gather(mm.Book(title="Unknown"), p).picks == [] and p.queries == []


def test_searching_stops_at_the_first_sure_match():
    p = Provider("A", rec("Sapiens: A Brief History", description=about("d")))
    gather(mm.Book(title="Sapiens: A Brief History", authors=["Yuval Noah Harari"], isbn="9780062316097"), p)
    assert p.queries == ["9780062316097"]


# ── walking the providers ─────────────────────────────────────────────────

def test_lower_providers_fill_what_the_first_one_lacks():
    first = Provider("First", rec("Sapiens", description=about("First words"), publisher="Harper"))
    second = Provider("Second", rec("Sapiens", description=about("Second words"), tags=["History"], rating=4.5))
    found = gather(SAPIENS, first, second)
    values, sources = mm.merge(found.usable, ALL, ALL)
    assert values["description"] == about("First words") and sources["description"] == "First"
    assert values["tags"] == ["History"] and sources["tags"] == "Second"


def test_no_provider_is_asked_once_nothing_is_missing():
    first = Provider("First", rec("Sapiens", description=about("d")))
    second = Provider("Second", rec("Sapiens", description=about("d2")))
    found = gather(SAPIENS, first, second, missing={"description"})
    assert found.asked == ["First"] and second.queries == []


def test_a_provider_without_the_missing_fields_is_skipped():
    skipped = Provider("Skipped", rec("Sapiens"), provides={"cover", "description"})
    asked = Provider("Asked", rec("Sapiens", series="Homo", series_index=1), provides={"series"})
    found = gather(SAPIENS, skipped, asked, missing={"series"})
    assert found.asked == ["Asked"]
    assert mm.merge(found.usable, {"series"}, ALL)[0]["series"] == ("Homo", 1)


def test_one_possible_match_is_not_used_and_two_agreeing_ones_are():
    long_title = "Sapiens: A Brief History of Humankind"
    one, two = Provider("One", rec(long_title, description=about("d"))), Provider("Two", rec(long_title, tags=["History"]))
    alone = gather(SAPIENS, one)
    assert len(alone.picks) == 1 and alone.usable == []
    both = gather(SAPIENS, one, two)
    assert [p.name for p in both.usable] == ["One", "Two"]


def test_possible_matches_naming_different_books_do_not_back_each_other():
    one = Provider("One", rec("Sapiens: A Brief History"))
    two = Provider("Two", rec("Sapiens: The Cartoon Version"))
    assert gather(SAPIENS, one, two).usable == []


def test_a_provider_that_does_not_answer_is_reported():
    down, up = Provider("Down", answers=False), Provider("Up", rec("Sapiens", description=about("d")))
    found = gather(SAPIENS, down, up)
    assert found.down == ["Down"] and [p.name for p in found.usable] == ["Up"]
    assert len(down.queries) == 1


# ── merging ───────────────────────────────────────────────────────────────

def _picks(*records):
    return [mm.Pick(str(i), f"P{i}", mm.SURE, r) for i, r in enumerate(records)]


def test_fill_leaves_existing_fields_out():
    values, _ = mm.merge(_picks(rec("Sapiens", description=about("d"), publisher="Harper")), {"publisher"}, ALL)
    assert values == {"publisher": "Harper"}


def test_replace_overwrites_from_the_first_match_only():
    first = rec("Sapiens", description=about("new"))
    second = rec("Sapiens", description=about("other"), publisher="Harper", publishedDate="2015-02-10")
    values, sources = mm.merge(_picks(first, second), {"published_date"}, ALL, replace=True)
    assert values["description"] == about("new")
    assert "publisher" not in values            # the book has one and the first match didn't
    assert values["published_date"] == "2015-02-10" and sources["published_date"] == "P1"


def test_switched_off_fields_are_never_taken():
    values, _ = mm.merge(_picks(rec("Sapiens", description=about("d"), rating=4)), ALL, ALL - {"rating"})
    assert "rating" not in values and "description" in values


def test_tags_come_from_one_provider_and_identifiers_from_all():
    values, _ = mm.merge(_picks(rec("Sapiens", tags=["History"], identifiers={"isbn": "1", "a": "x"}),
                                rec("Sapiens", tags=["history of man"], identifiers={"isbn": "2", "b": "y"})),
                         set(), ALL)
    assert values["tags"] == ["History"]
    assert values["identifiers"] == {"isbn": "1", "a": "x", "b": "y"}


def test_placeholder_values_are_not_offered():
    assert "description" not in mm.offered(rec("Sapiens", description="<p>Rare Book</p>"))
    assert mm.offered(rec("  ", ["-no-name-"], description=" ", rating=0, series="", series_index=1)) == {}


@pytest.mark.parametrize("title,languages,expected", [
    ("Redshirts (Spanish Edition)", ["eng"], None),
    ("Redshirts (Spanish Edition)", [], None),          # its description is in Spanish
    ("Redshirts (Spanish Edition)", ["spa"], mm.SURE),
    ("Redshirts (English Edition)", [], mm.SURE),
    ("Redshirts (French Language Edition)", ["fra"], mm.SURE),
    ("Redshirts (Deluxe Edition)", ["eng"], mm.SURE),
])
def test_language_editions(title, languages, expected):
    book = mm.Book(title="Redshirts", authors=["John Scalzi"], languages=frozenset(languages))
    assert mm.grade(book, rec(title, ["John Scalzi"])) == expected


@pytest.mark.parametrize("title,authors,expected", [
    ("Madame Bovary - Gustave Flaubert", ["Gustave Flaubert"], mm.SURE),
    ("Madame Bovary By Gustave Flaubert", ["Gustave Flaubert", "Daily Books"], None),     # a study guide
    ("Emma - Gustave Flaubert", ["Gustave Flaubert"], None),
])
def test_author_name_in_the_title(title, authors, expected):
    assert mm.grade(mm.Book(title="Madame Bovary", authors=["Gustave Flaubert"]), rec(title, authors)) == expected


def test_the_original_wins_over_an_adaptation():
    adapted = rec("The Brothers Karamazov", ["David Fishelson", "Fyodor Dostoyevsky"])
    original = rec("The Brothers Karamazov (Classics)", ["Fyodor Dostoyevsky"])
    book = mm.Book(title="The Brothers Karamazov", authors=["Fyodor Dostoyevsky"])
    assert mm.best_match([adapted, original], book)[1] is original


def test_a_title_that_ends_with_its_series_and_number_is_the_same_book():
    book = mm.Book("SOS HOTEL: Your Final Resting Place", ["Adam Vex", "Ariana Nash"])
    title = "SOS Hotel: Your Final Resting Place: SOS Hotel, Book 7"
    found = rec(title, ("Adam Vex", "Michael Lesley"), series="SOS Hotel", series_index=7)
    assert mm.grade(book, found) == mm.SURE
    assert mm.grade(book, rec(title, ("Adam Vex",), series="Another Series")) is None
    assert mm.grade(book, rec(title, ("Someone Else",), series="SOS Hotel")) is None
    # The series' name alone is no title.
    assert mm.grade(mm.Book("SOS Hotel", ["Adam Vex"]), found) is None


# ── readers and other titles, as Hardcover reports them ───────────────────

def pick(title, author, *results):
    match = mm.best_match(results, mm.Book(title=title, authors=[author]))
    return match and (match[0], match[1].title, match[1].readers)


def test_the_book_people_read_beats_a_fuller_duplicate():
    """Hardcover's Pride and Prejudice has no series; a children's edition with 4 readers does."""
    austen = ("Jane Austen",)
    assert pick("Pride and Prejudice", "Jane Austen",
                rec("Pride and Prejudice", austen, readers=4, series="Great Illustrated Classics",
                    description=about("For children"), tags=["Classics"]),
                rec("Pride and Prejudice", austen, readers=9142)) == (mm.SURE, "Pride and Prejudice", 9142)


@pytest.mark.parametrize("ours,theirs,author", [
    ("The Hobbit", "The Hobbit, or There and Back Again", "J.R.R. Tolkien"),
    ("The Final Empire", "Mistborn: The Final Empire", "Brandon Sanderson"),
    ("Mythos", "Mythos: The Greek Myths Retold", "Stephen Fry"),
])
def test_a_shorter_title_the_provider_lists_too(ours, theirs, author):
    result = rec(theirs, (author,), readers=9000, other_titles=["Something Else", ours])
    assert pick(ours, author, result) == (mm.SURE, theirs, 9000)
    assert pick(ours, author, rec(ours, (author,), readers=3), result)[2] == 9000, "not the near-empty duplicate"
    assert pick(ours, author, rec(ours, (author,), readers=1500), result)[2] == 1500, "its own title comes first"
    result.readers = 4
    assert (pick(ours, author, result) or (None,))[0] != mm.SURE
    result.readers, result.other_titles = 9000, []
    assert (pick(ours, author, result) or (None,))[0] != mm.SURE


@pytest.mark.parametrize("ours,theirs,author,listed", [
    ("Der Prozess", "The Trial", "Franz Kafka", "Der Prozess"),               # its description is English
    ("Dune", "Dune Messiah", "Frank Herbert", "Dune"),
    ("The Final Empire", "Mistborn Trilogy: The Final Empire", "Brandon Sanderson", "The Final Empire"),
    ("Saga, Vol. 1", "Saga, Vol. 1: Deluxe", "Brian K. Vaughan", "Saga, Vol. 1"),
    ("The Trial", "The Trial / The Castle", "Franz Kafka", "The Trial"),
    ("The Hobbit", "The Hobbit, or There and Back Again", "Somebody Else", "The Hobbit"),
])
def test_another_title_is_not_enough(ours, theirs, author, listed):
    wrote = "J.R.R. Tolkien" if author == "Somebody Else" else author
    match = pick(ours, author, rec(theirs, (wrote,), readers=9000, other_titles=[listed]))
    assert match is None or match[0] != mm.SURE


def test_two_popular_books_with_the_same_other_title():
    books = [rec(f"Mistborn: {t}", ("Brandon Sanderson",), readers=n, other_titles=["Mistborn"])
             for t, n in (("The Final Empire", 9000), ("The Well of Ascension", 7000))]
    assert pick("Mistborn", "Brandon Sanderson", *books) is None
    books[1].readers = 60       # nearly everyone reads the first
    assert pick("Mistborn", "Brandon Sanderson", *books)[2] == 9000


def test_a_match_by_another_title_is_used_alone():
    found = gather(mm.Book(title="The Hobbit", authors=["J.R.R. Tolkien"]), Provider("Hardcover", rec(
        "The Hobbit, or There and Back Again", ("J.R.R. Tolkien",), readers=9000, other_titles=["The Hobbit"],
        description=about("Bilbo"))))
    assert [(p.grade, p.reason) for p in found.usable] == [(mm.SURE, "title_author")]


def test_the_main_entry_names_a_translator_too():
    dostoevsky = "Fyodor Dostoevsky"
    main = rec("Crime and Punishment", (dostoevsky, "David McDuff"), readers=8227)
    assert pick("Crime and Punishment", dostoevsky, rec("Crime and Punishment", (dostoevsky,), readers=7), main)[2] == 8227
    assert pick("Crime and Punishment", dostoevsky, rec("Crime and Punishment", (dostoevsky,), readers=90), main)[2] == 8227
    # an adaptation that is read a lot is still an adaptation
    assert pick("Crime and Punishment", dostoevsky, main, rec("Crime and Punishment", (dostoevsky,), readers=5000))[2] == 5000


def test_the_title_alone_is_asked_last_where_that_helps():
    season = mm.Book(title="The Fifth Season", authors=["N.K. Jemisin"])
    book = rec("The Fifth Season", ("N. K. Jemisin",), readers=7385, description=about("Orogenes"))

    def ask(provider, query):
        provider.queries.append(query)
        return ([book] if query == "The Fifth Season" else []), True
    hardcover, other = Provider("Hardcover"), Provider("Other")
    hardcover.title_alone = True
    found = mm.gather(season, ALL, ALL, [other, hardcover], ask)
    assert other.queries == ["The Fifth Season N.K. Jemisin"]
    assert hardcover.queries == ["The Fifth Season N.K. Jemisin", "The Fifth Season"]
    assert [(p.name, p.grade) for p in found.usable] == [("Hardcover", mm.SURE)]


def test_no_answer_to_the_title_alone_is_worth_another_try():
    hardcover = Provider("Hardcover")
    hardcover.title_alone = True
    found = mm.gather(SAPIENS, ALL, ALL, [hardcover], lambda provider, query: ([], query != "Sapiens"))
    assert found.down == ["Hardcover"] and not found.usable


@pytest.mark.parametrize("ours,theirs,same", [
    ("Fyodor Dostoyevsky", "Fyodor Dostoevsky", True),
    ("Dostoyevsky, Fyodor", "Fyodor Dostoevsky", True),
    ("Anna Dostoyevskaya", "Fyodor Dostoevsky", False),
    ("John Marsh", "John March", False),
    ("Mark Johnston", "Mark Johnson", False),
    ("Dostoyevsky", "Fyodor Dostoevsky", False),
])
def test_a_long_surname_spelled_two_ways(ours, theirs, same):
    assert mm.authors_agree([ours], [theirs]) is same
