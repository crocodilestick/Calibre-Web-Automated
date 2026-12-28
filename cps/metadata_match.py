# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which provider result is this book, and what to take from it.

Automatic fetching (cps/metadata_helper.py) asks the providers one after another, in
the order set in Settings. Each result gets a grade:

* SURE: the same title and an author's surname in common, or the same ISBN.
* POSSIBLE: the same main title with a subtitle on one side only, or no author to
  compare. Used only when a second provider names the same book.
* no grade: another book, and never used.

``gather`` walks the providers and stops once nothing is missing. ``merge`` then takes
each missing field from the first provider that has it.

Only the standard library is imported here, so the rules can be tested and tried
without a library, a network or the web app.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Callable, List, Optional

SURE = "sure"
POSSIBLE = "possible"

MIN_DESCRIPTION = 40        # characters

# Everything automatic fetching can fill, named as in the auto_metadata_update_* settings.
FIELDS = ("title", "authors", "description", "cover", "publisher", "published_date",
          "series", "tags", "rating", "identifiers")


def normalize_isbn(value):
    """Strip separators and upper-case so ISBNs compare regardless of formatting."""
    return "".join(ch for ch in str(value) if ch.isalnum()).upper()


def book_isbn(book):
    """Return the book's existing ISBN (preferring ISBN-13) or None (NextGen #402)."""
    isbn13 = isbn = None
    for ident in (getattr(book, "identifiers", None) or []):
        itype = (getattr(ident, "type", "") or "").lower()
        if itype in ("isbn13", "isbn_13"):
            isbn13 = ident.val
        elif itype == "isbn":
            isbn = ident.val
    return isbn13 or isbn


# How close two titles must be, when their identifying words are NOT identical,
# before metadata is applied. Deliberately near-exact: this path exists only to
# absorb spelling/diacritic noise, not to judge whether two different titles are
# "close enough". Applying nothing is recoverable; silently overwriting a book
# with a different book's metadata is not (NextGen #1164).
#
# A plain character-similarity bar cannot do this job on its own: series titles
# share a long prefix, so "Harry Potter and the Chamber of Secrets" scores 0.78
# against "...and the Goblet of Fire", high enough to pass any threshold loose
# enough to accept real-world title variance. Identifying-word equality is what
# separates "same book, different edition" from "next book in the series".
_TITLE_FUZZY_MATCH_MIN = 0.92

# Joining words carry no identifying weight and inflate similarity between
# unrelated titles in the same series.
_TITLE_STOPWORDS = frozenset((
    "and", "or", "the", "a", "an", "of", "in", "on", "to", "for", "with",
    "from", "at", "by", "its", "his", "her", "their",
))

# Generic descriptors publishers append to a title. Stripped so "The Devils"
# still matches "The Devils: A Novel". Deliberately a short curated list of
# non-identifying words. A substantive subtitle ("Dune: Messiah") must NOT be
# stripped, or every book in a series collapses onto its sibling.
_GENERIC_TITLE_TAILS = (
    "a novel", "an novel", "novel", "a memoir", "a story", "stories",
    "a biography", "an autobiography", "unabridged", "abridged",
)

_LEADING_ARTICLES = ("the ", "a ", "an ")


def normalize_title(value):
    """Casefold and strip accents, bracketed asides, punctuation, a leading
    article and any generic publisher tail, so titles compare on the words that
    actually identify the book (NextGen #1164)."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    # Series markers and format notes: "(First Law World)", "[Unabridged]".
    text = re.sub(r"[(\[{][^)\]}]*[)\]}]", " ", text)
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    text = " ".join(text.split())
    for article in _LEADING_ARTICLES:
        if text.startswith(article):
            text = text[len(article):]
            break
    for tail in _GENERIC_TITLE_TAILS:
        if text.endswith(" " + tail):
            stripped = text[: -(len(tail) + 1)].strip()
            if stripped:
                text = stripped
                break
    return text


# "Saga, Volume 2" is "Saga, Vol. 2".
_MARKER_SPELLINGS = {"volume": "vol", "pt": "part", "bk": "book"}


def title_content_words(value):
    """The identifying words of a title, in order, with joining words removed
    (NextGen #1164). Order is kept so "Blood and Iron" doesn't match "Iron and
    Blood"."""
    return tuple(_MARKER_SPELLINGS.get(w, w) for w in normalize_title(value).split()
                 if w not in _TITLE_STOPWORDS)


# Words that announce a volume number. A roman numeral or number word is only
# read as a number straight after one of these ("Part I", "Book Two"), because
# "I" and "one" are ordinary words everywhere else.
_VOLUME_MARKERS = frozenset((
    "vol", "volume", "part", "pt", "book", "bk", "no", "number", "issue",
    "episode", "season", "chapter", "tome",
))

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
}

_ROMAN_NUMERALS = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8,
    "ix": 9, "x": 10, "xi": 11, "xii": 12, "xiii": 13, "xiv": 14, "xv": 15,
    "xvi": 16, "xvii": 17, "xviii": 18, "xix": 19, "xx": 20,
}


def title_numbers(value):
    """Volume-like numbers in a title, as a set of ints (digits anywhere, plus
    roman numerals and number words right after a marker such as "vol" or
    "part")."""
    words = normalize_title(value).split()
    numbers = set()
    for i, word in enumerate(words):
        if word.isdigit():
            numbers.add(int(word))
        elif i and words[i - 1] in _VOLUME_MARKERS:
            if word in _NUMBER_WORDS:
                numbers.add(_NUMBER_WORDS[word])
            elif word in _ROMAN_NUMERALS:
                numbers.add(_ROMAN_NUMERALS[word])
    return numbers


def volume_numbers_conflict(left, right):
    """True when both titles carry volume numbers and they are not the same.
    "One Piece, Vol. 12" and "Vol. 13" are 0.94 similar as text but are
    different books, and the author is the same. A title with no number on one
    side is left to the other checks."""
    a, b = title_numbers(left), title_numbers(right)
    return bool(a and b and a != b)


def numeral(word):
    """The number a word stands for (12, "twelve", "xii"), or None."""
    return int(word) if word.isdigit() else _NUMBER_WORDS.get(word) or _ROMAN_NUMERALS.get(word)


def _numerals_differ(left, right):
    """True for "Henry V" and "Henry VI", or "World War I" and "World War II": the same
    words but for a number. ``left`` and ``right`` are title_content_words."""
    if len(left) != len(right):
        return False
    pairs = [(numeral(a), numeral(b)) for a, b in zip(left, right) if a != b]
    return any(a and b and a != b for a, b in pairs)


def title_similarity(left, right):
    """0.0-1.0 similarity of two titles after normalization (NextGen #1164).

    1.0 exactly when the identifying words are the same in the same order.
    That is the only signal trusted to mean "the same book". Anything else is
    scored on character similarity and must clear ``_TITLE_FUZZY_MATCH_MIN``,
    which is set high enough that a sibling in the same series cannot pass.
    """
    a, b = normalize_title(left), normalize_title(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    words_a, words_b = title_content_words(left), title_content_words(right)
    if words_a and words_a == words_b:
        return 1.0
    if volume_numbers_conflict(left, right) or _numerals_differ(words_a, words_b):
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


# Calibre's "Unknown" is not a name.
_PLACEHOLDER_AUTHORS = frozenset(("", "unknown", "-no-name-"))
_NAME_SUFFIXES = frozenset(("jr", "sr", "ii", "iii", "iv", "phd", "md", "esq"))


def _author_names(authors):
    if isinstance(authors, str):
        authors = [authors]
    names = [a if isinstance(a, str) else getattr(a, "name", "") for a in (authors or [])]
    return [n for n in names if (n or "").strip().lower() not in _PLACEHOLDER_AUTHORS]


def _surnames(authors):
    """The last word of each name, or what stands before the comma in "King, Stephen"."""
    found = set()
    for name in _author_names(authors):
        first_part = re.split(r"[,|]", name)[0] if re.search(r"[,|]", name) else name
        words = [w for w in normalize_title(first_part).split() if w not in _NAME_SUFFIXES]
        if words:
            found.add(words[-1])
    return found


def authors_agree(left, right):
    """True when a surname on one side is part of a name on the other. Comparing against
    whole names keeps "Liu Cixin" and "Cixin Liu" together, while a shared first name
    alone ("John Smith", "John Grisham") is not agreement."""
    def words(authors):
        return {w for name in _author_names(authors) for w in normalize_title(name).split()}
    return bool(_surnames(left) & words(right) or _surnames(right) & words(left)) or _spelled_differently(left, right)


def _spelled_differently(left, right):
    """"Fyodor Dostoyevsky" and "Fyodor Dostoevsky": the same first name, and a long surname that
    is a letter off. Short ones are other people: "John Marsh" and "John March"."""
    def names(authors):
        for name in _author_names(authors):
            last, _comma, first = re.sub(r"\|", ",", name).partition(",")
            words = normalize_title(f"{first} {last}").split()
            if len(words) > 1 and len(words[-1]) >= 9:
                yield words[0], words[-1]
    return any(a[0] == b[0] and SequenceMatcher(None, a[1], b[1]).ratio() >= 0.9
               for a in names(left) for b in names(right))


def _other_authors(ours, theirs):
    """How many of a result's authors are not the book's."""
    return sum(not authors_agree(ours, [name]) for name in _author_names(theirs))


# Books about a book, or several books in one.
_OTHER_PRODUCT = re.compile(
    r"\b(summary|study guide|sparknotes|cliffsnotes|workbook|analysis|box(ed)? ?set|collection|omnibus|bundle"
    r"|trilogy|dramati[sz]ed|cookbook|companion|conversation starters|unofficial|sampler|coloring book|quiz(zes)?"
    r"|books? \d+ ?(-|–|to) ?\d+)\b", re.IGNORECASE)


# One piece of a book sold in pieces: "The Final Empire (2 of 3)".
_PIECE = re.compile(r"[(\[][^)\]]*?\b(\d+) of (\d+)\b[^)\]]*[)\]]", re.IGNORECASE)


def _piece(title):
    found = _PIECE.search(str(title or ""))
    return found.groups() if found else None


# "(Chinese Edition)" at the end of a title: a translation, or an edition sold with a blurb
# in that language. The providers that write this don't report a language otherwise.
_LANGUAGE_NAMES = {
    "afrikaans": ("afr",), "arabic": ("ara",), "bengali": ("ben",), "bulgarian": ("bul",), "catalan": ("cat",),
    "chinese": ("zho", "chi"), "croatian": ("hrv",), "czech": ("ces", "cze"), "danish": ("dan",),
    "dutch": ("nld", "dut"), "english": ("eng",), "estonian": ("est",), "finnish": ("fin",),
    "french": ("fra", "fre"), "german": ("deu", "ger"), "greek": ("ell", "gre"), "gujarati": ("guj",),
    "hebrew": ("heb",), "hindi": ("hin",), "hungarian": ("hun",), "indonesian": ("ind",), "italian": ("ita",),
    "japanese": ("jpn",), "korean": ("kor",), "latin": ("lat",), "marathi": ("mar",),
    "norwegian": ("nor", "nob", "nno"), "persian": ("fas", "per"), "polish": ("pol",), "portuguese": ("por",),
    "romanian": ("ron", "rum"), "russian": ("rus",), "serbian": ("srp",), "slovak": ("slk", "slo"),
    "slovenian": ("slv",), "spanish": ("spa",), "swedish": ("swe",), "tamil": ("tam",), "telugu": ("tel",),
    "thai": ("tha",), "turkish": ("tur",), "ukrainian": ("ukr",), "vietnamese": ("vie",),
}
_EDITION_LANGUAGE = re.compile(
    r"[(\[][^)\]]*\b({})\b(?: language)? edition[^)\]]*[)\]]".format("|".join(_LANGUAGE_NAMES)), re.IGNORECASE)


def edition_languages(title):
    """The language codes a title names its edition with, or an empty set."""
    found = _EDITION_LANGUAGE.search(str(title or ""))
    return set(_LANGUAGE_NAMES[found.group(1).lower()]) if found else set()


def _wrong_language(book, title, languages_of, result):
    """Whether a result is in another language than the book. A book that doesn't say its
    language isn't matched to an edition that makes a point of being in one other than
    English: its description would be in that language too."""
    marked = edition_languages(title)
    if marked and not marked & set(book.languages) and (book.languages or "eng" not in marked):
        return True
    theirs = set(languages_of(result) or ()) if languages_of and book.languages else set()
    return bool(theirs and not theirs & set(book.languages))


def main_title(value):
    """The title up to a subtitle: "Sapiens: A Brief History" gives "sapiens"."""
    text = re.sub(r"[(\[{][^)\]}]*[)\]}]", " ", str(value or "")).strip()
    return normalize_title(re.split(r":|;|\s[-–—]\s|, or ", text, maxsplit=1)[0])


def isbn13(value):
    """An ISBN as 13 digits, so both spellings of one compare equal. "" if it isn't one."""
    text = normalize_isbn(value)
    if len(text) == 13 and text.isdigit():
        return text
    if len(text) == 10 and text[:9].isdigit():
        body = "978" + text[:9]
        check = (10 - sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body)) % 10) % 10
        return body + str(check)
    return ""


def result_isbns(result):
    identifiers = getattr(result, "identifiers", None) or {}
    found = {isbn13(identifiers[k]) for k in ("isbn", "isbn13", "isbn_13", "isbn10", "isbn_10")
             if identifiers.get(k)}
    return found - {""}


@dataclass
class Book:
    """What is known about the book before asking anyone."""
    title: str = ""
    authors: List[str] = field(default_factory=list)
    isbn: Optional[str] = None
    languages: frozenset = frozenset()     # ISO 639-2 codes

    @property
    def titled(self):
        return (self.title or "").strip().lower() not in ("", "unknown")

    def queries(self):
        """The searches to try, most exact first."""
        found = []
        if isbn13(self.isbn or ""):
            found.append(isbn13(self.isbn))
        if self.titled:
            names = _author_names(self.authors)
            author = names[0].strip() if names else ""
            if re.search(r"[,|]", author):     # "King, Stephen" searches badly
                last, _sep, rest = re.sub(r"\|", ",", author).partition(",")
                author = f"{rest.strip()} {last.strip()}".strip()
            title = re.sub(r"\s*[(\[{][^)\]}]*[)\]}]", "", self.title).strip() or self.title.strip()
            short = re.split(r":|;|\s[-–—]\s", title, maxsplit=1)[0].strip()
            for text in (title, short):
                query = f"{text} {author}".strip()
                if text and query not in found:
                    found.append(query)
        return found


def _isbn_result_fits(book, result):
    """Files sometimes carry another book's ISBN, so a result with the same ISBN but no
    title word and no author in common is not trusted. A book without a real title has
    nothing to disagree with."""
    if not book.titled:
        return True
    title = getattr(result, "title", "")
    ours, theirs = title_content_words(book.title), title_content_words(title)
    if not ours or not theirs or set(ours) & set(theirs):
        return True
    return title_similarity(book.title, title) >= 0.6 or authors_agree(book.authors, getattr(result, "authors", None))


def judge(book, result, languages_of=None):
    """``(grade, reason)`` for one result: SURE, POSSIBLE or None. ``languages_of(result)``
    gives the result's language codes, when the caller can tell them.

    The reason is what decided it: "isbn", "title_author", "title" (the same title, but no
    author to compare) or "subtitle" for a match, and "title", "author", "language",
    "volume" or "about_the_book" (a summary, a boxed set...) for another book.
    """
    title = getattr(result, "title", "") or ""
    if not normalize_title(title):
        return None, "title"
    if book.isbn and isbn13(book.isbn) in result_isbns(result) and _isbn_result_fits(book, result):
        return SURE, "isbn"
    if not book.titled:
        return None, "title"
    if _wrong_language(book, title, languages_of, result):
        return None, "language"
    if volume_numbers_conflict(book.title, title):
        return None, "volume"
    if _piece(title) != _piece(book.title):
        return None, "volume"
    if _OTHER_PRODUCT.search(title) and not _OTHER_PRODUCT.search(book.title):
        return None, "about_the_book"
    ours, theirs = _author_names(book.authors), _author_names(getattr(result, "authors", None))
    if ours and theirs and not authors_agree(ours, theirs):
        return None, "author"
    if max(title_similarity(book.title, t) for t in (
            title, _without_author(title, ours, theirs), _without_series(title, result))) >= _TITLE_FUZZY_MATCH_MIN:
        return (SURE, "title_author") if ours and theirs else (POSSIBLE, "title")
    # One side adds a subtitle to the other's whole title. Without an author, or with a
    # volume number on one side only, that is too little to go on.
    if ours and theirs and title_numbers(book.title) == title_numbers(title) and (
            main_title(title) == normalize_title(book.title) or main_title(book.title) == normalize_title(title)):
        return POSSIBLE, "subtitle"
    return None, "title"


def grade(book, result, languages_of=None):
    return judge(book, result, languages_of)[0]


FEW_READERS = 50        # below this an entry may be a near-empty duplicate
SEVERAL_WORKS = re.compile(r" / |\bother (stories|tales|poems|plays|essays|writings|works)\b", re.IGNORECASE)


def _readers(result):
    """How many people have the book on a shelf, where the provider says so (Hardcover)."""
    try:
        return int(getattr(result, "readers", None) or 0)
    except (TypeError, ValueError):
        return 0


def _also_titled(book, result, languages_of=None):
    """Whether a well-read result lists the book's title as another title of its own, and that
    title is part of the main one: "The Final Empire" for "Mistborn: The Final Empire". Not a
    translated title: the description would be in the wrong language. Not numbered volumes or
    collections either, which list the title of each work in them."""
    title = getattr(result, "title", "") or ""
    if (_readers(result) < FEW_READERS or title_numbers(book.title) or title_numbers(title)
            or SEVERAL_WORKS.search(title)):
        return False
    reason = judge(book, result, languages_of)[1]
    if reason == "title":
        ours, theirs = title_content_words(book.title), title_content_words(title)
        if len(ours) < 2 or ours not in [theirs[i:i + len(ours)] for i in range(len(theirs))]:
            return False
    elif reason != "subtitle":
        return False
    return any(isinstance(t, str) and title_similarity(book.title, t) == 1.0
               for t in getattr(result, "other_titles", None) or [])


def _without_author(title, ours, theirs):
    """A result's title with its author's name taken off the end: some listings are called
    "Madame Bovary - Gustave Flaubert". With other authors listed as well, such a title is
    mostly a study guide, and stays as it is."""
    if _other_authors(ours, theirs):
        return title
    plain = normalize_title(title)
    for name in _author_names(ours):
        name = normalize_title(name)
        if " " in name and plain.endswith(" " + name):
            return plain[: -len(name)].strip()
    return title


def _without_series(title, result):
    """A result's title without its series and number at the end: some listings are called
    "Your Final Resting Place: SOS Hotel, Book 7"."""
    series = str(getattr(result, "series", None) or "").strip()
    if not series:
        return title
    return re.sub(r"\s*[:;,(\[–—-]\s*{}\s*[,:]?\s*(?:book|volume|vol\.?|no\.?|part|#)\s*#?\d+(?:\.\d+)?\s*[)\]]?\s*$".format(
        re.escape(series)), "", title, flags=re.IGNORECASE)


def _http(value):
    return isinstance(value, str) and value.startswith(("http://", "https://"))


def offered(result):
    """The usable fields of a result, by the names in FIELDS."""
    out = {}

    def text(name, value):
        if isinstance(value, str) and value.strip():
            out[name] = value.strip()

    text("title", getattr(result, "title", None))
    # "Rare Book", or the author's name again, is not a description.
    if len(re.sub(r"<[^>]*>", "", str(getattr(result, "description", None) or "")).strip()) >= MIN_DESCRIPTION:
        text("description", result.description)
    text("publisher", getattr(result, "publisher", None))
    authors = [a.strip() for a in (getattr(result, "authors", None) or []) if isinstance(a, str) and a.strip()]
    if _author_names(authors):
        out["authors"] = authors
    tags = [t.strip() for t in (getattr(result, "tags", None) or []) if isinstance(t, str) and t.strip()]
    if tags:
        out["tags"] = list(dict.fromkeys(tags))
    date = getattr(result, "publishedDate", None)
    if date:
        out["published_date"] = date
    series = getattr(result, "series", None)
    if isinstance(series, str) and series.strip():
        out["series"] = (series.strip(), getattr(result, "series_index", None))
    try:
        if float(getattr(result, "rating", None) or 0) > 0:
            out["rating"] = float(result.rating)
    except (TypeError, ValueError):
        pass
    identifiers = {str(k): str(v) for k, v in (getattr(result, "identifiers", None) or {}).items()
                   if k and v not in (None, "")}
    if identifiers:
        out["identifiers"] = identifiers
    if _http(getattr(result, "cover", None)):
        out["cover"] = result.cover
    return out


def best_match(results, book, languages_of=None):
    """``(grade, result)`` for the result that is this book, or None."""
    graded = [(grade(book, r, languages_of), i, r) for i, r in enumerate(results or [])]
    renamed = [r for g, _i, r in graded if g != SURE and _also_titled(book, r, languages_of)]
    if renamed:
        # Several books can list the same title. Then nearly everyone has to read the same one.
        most = max(renamed, key=_readers)
        if any(_readers(r) >= max(FEW_READERS, _readers(most) / 10) and r is not most for r in renamed):
            renamed = []
        else:
            renamed = [most]
            graded = [(SURE if r is most else g, i, r) for g, i, r in graded]

    # Hardcover has near-empty duplicates of many books: one that people read wins.
    well_read = max([FEW_READERS] + [_readers(r) / 10 for g, _i, r in graded if g == SURE])

    def rank(item):
        _grade, position, result = item
        by_other_title = any(result is r for r in renamed)
        return (bool(book.isbn) and isbn13(book.isbn) in result_isbns(result),
                1.0 if by_other_title else title_similarity(book.title, getattr(result, "title", "")) if book.titled else 0,
                # before the authors: the main entry often names an illustrator or a translator too
                _readers(result) >= well_read,
                # an adaptation or school edition adds a name to the author's
                -_other_authors(book.authors, getattr(result, "authors", None)) if _author_names(book.authors) else 0,
                not by_other_title, _readers(result),
                len(offered(result)), -position)

    sure = [item for item in graded if item[0] == SURE]
    if sure:
        return SURE, max(sure, key=rank)[2]
    possible = [item for item in graded if item[0] == POSSIBLE]
    # "Mistborn" could be any of the books called "Mistborn: ...": several different
    # candidates are no answer.
    if possible and len({normalize_title(r.title) for _g, _i, r in possible}) == 1:
        return POSSIBLE, max(possible, key=rank)[2]
    return None


def same_book(left, right):
    """Whether two providers' results name the same book."""
    if result_isbns(left) & result_isbns(right):
        return True
    return (title_similarity(getattr(left, "title", ""), getattr(right, "title", "")) >= _TITLE_FUZZY_MATCH_MIN
            and authors_agree(getattr(left, "authors", None), getattr(right, "authors", None)))


@dataclass
class Pick:
    """One provider's answer for the book."""
    provider: str
    name: str
    grade: str
    result: object
    reason: str = ""

    @property
    def record(self):
        """The result as plain values, for the change log."""
        return {"provider": self.name, "grade": self.grade, "reason": self.reason,
                "result": {**offered(self.result), "url": getattr(self.result, "url", "") or ""}}


@dataclass
class Gathered:
    picks: List[Pick] = field(default_factory=list)
    down: List[str] = field(default_factory=list)      # names of providers that did not answer
    asked: List[str] = field(default_factory=list)
    refused: Optional[Pick] = None                      # the turned down result with the closest title

    @property
    def closest(self):
        """What came nearest when nothing was usable: a possible match, or a refused one."""
        return self.picks[0] if self.picks else self.refused

    @property
    def usable(self):
        """The sure picks, and the possible ones a second provider backs."""
        return [p for p in self.picks
                if p.grade == SURE or any(p is not q and same_book(p.result, q.result) for q in self.picks)]


def merge(picks, missing, enabled, replace=False):
    """``(values, sources)``: what to write, and the provider each field comes from.

    ``missing`` are the fields the book lacks. With ``replace`` the first pick also
    supplies the fields the book already has. Tags and identifier types are added to the
    ones there, so they are taken either way (tags from one provider only, or a book ends
    up with everyone's spelling of the same genre).
    """
    values, sources = {}, {}
    for position, pick in enumerate(picks):
        for name, value in offered(pick.result).items():
            if name not in enabled:
                continue
            if name == "identifiers":
                merged = {**value, **values.get(name, {})}
                if merged != values.get(name):
                    values[name] = merged
                    sources.setdefault(name, pick.name)
            elif name not in values and (name in missing or name == "tags" or (replace and position == 0)):
                values[name] = value
                sources[name] = pick.name
    return values, sources


def still_needed(picks, missing, enabled, replace=False):
    """The fields worth asking another provider for."""
    values, _sources = merge(picks, missing, enabled, replace)
    if replace and not picks:
        return set(enabled)
    need = {name for name in missing & enabled if name not in values}
    if "identifiers" in missing & enabled and not any(result_isbns(p.result) for p in picks):
        need.add("identifiers")
    return need


def gather(book, missing, enabled, providers, search: Callable, replace=False, languages_of=None):
    """Ask ``providers`` in order until the book has what it lacks.

    ``search(provider, query)`` returns ``(results, answered)``; ``answered`` is False when
    the provider could not be reached or refused, which is worth another try later. A
    provider that never supplies any of the missing fields is skipped. One with ``title_alone``
    set is asked for the title without the author too, before giving up.
    """
    found = Gathered()
    queries = book.queries()
    for provider in providers:
        need = still_needed(found.usable, missing, enabled, replace)
        if not need:
            break
        supplies = getattr(provider, "provides", None)
        if supplies is not None and not need & set(supplies):
            continue
        name = getattr(provider, "__name__", provider.__id__)
        found.asked.append(name)
        possible, turned_down = None, []
        for query in queries:
            results, answered = search(provider, query)
            if not answered:
                found.down.append(name)
                break
            match = best_match(results, book, languages_of)
            turned_down += results if not match else []
            if match and match[0] == SURE:
                possible = match
                break
            possible = possible or match
        else:
            if getattr(provider, "title_alone", False) and book.titled and book.authors:
                results, answered = search(provider, book.title.strip())
                if not answered:
                    found.down.append(name)
                match = best_match(results, book, languages_of)
                if match and match[0] == SURE:
                    possible = match
        if possible:
            verdict, reason = judge(book, possible[1], languages_of)
            if possible[0] == SURE and verdict != SURE:     # matched by another title of the result
                reason = "title_author"
            found.picks.append(Pick(provider.__id__, name, *possible, reason))
        elif turned_down and book.titled:
            def nearness(result):
                return title_similarity(book.title, getattr(result, "title", ""))
            nearest = max(turned_down, key=nearness)
            if found.refused is None or nearness(nearest) > nearness(found.refused.result):
                found.refused = Pick(provider.__id__, name, "", nearest, judge(book, nearest, languages_of)[1])
    return found
