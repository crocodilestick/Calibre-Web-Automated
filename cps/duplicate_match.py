# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which books count as copies of each other.

``match_title`` and ``match_author`` give the text the duplicate index compares.
``split_copies`` then takes apart books that share it but are not copies: volumes of one
series, an audiobook and an ebook, translations. ``doubt`` names what is unsure about a
group; such a group is listed, but CWA never deletes from it on its own.

A wrong "same" can delete a book and a wrong "different" only leaves one to spot by hand,
so these rules prefer "different".
"""

import re
import unicodedata

from . import constants

# What calibre, CWA and converters write when they know nothing.
_NO_TITLE = {"", "unknown", "untitled", "no title"}
_NO_AUTHOR = {"", "unknown", "unknown author", "no author"}
_NO_LANGUAGE = {"", "und", "unknown"}

# "King, Jr." and "Penguin, Ltd" are not "last name, first name".
_NAME_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "ma", "esq", "ltd", "llc", "inc", "co"}

# "Unknown" as CWA writes it for people who use another language (cps/translations).
_UNKNOWN_TRANSLATED = (
    "Bilinmeyen", "Desconhecido", "Desconocido", "Descoñecido", "Inconnu", "Ismeretlen", "Không rõ", "Neznano",
    "Neznámy", "Neznámý", "Nieznany", "Okänd", "Onbekend", "Sconosciuto", "Tidak diketahui", "Tuntematon", "Ukjent",
    "Unbekannt", "ʼΑγνωστο", "Невідомий", "Неизвестно", "غير معروف", "មិនដឹង", "不明", "未知", "알 수 없음")
# Not one author: two books with the same title need not be the same.
_NO_ONE_AUTHOR = {"anonymous", "various", "various authors", "multiple authors", "aa vv"}

_APOSTROPHES = re.compile("['\u2018\u2019\u02bc\u0060\u00b4]")
_AUDIO = {fmt.upper() for fmt in constants.EXTENSIONS_AUDIO}
_COMIC = {"CBZ", "CBR", "CBT", "CB7", "CBC"}


def _without_accents(text):
    """é -> e, for Latin letters only: elsewhere a mark can make another letter (й, が)."""
    out = []
    for char in unicodedata.normalize("NFKD", text):
        if "\u0300" <= char <= "\u036f" and out and "a" <= out[-1] <= "z":
            continue
        out.append(char)
    return unicodedata.normalize("NFC", "".join(out))


def fold(text):
    """Lower case, no accents, no punctuation, single spaces. "+" and the "#" of "C#" stay."""
    text = _without_accents(str(text or "").casefold())
    text = _APOSTROPHES.sub("", text).replace("&", " and ")
    text = re.sub(r"(?<![a-z])#", " ", text)
    # Cf: soft hyphens and joiners, which sit inside words
    chars = ["" if unicodedata.category(char) == "Cf" else
             " " if char not in "+#" and unicodedata.category(char)[0] in "PSZC" else char for char in text]
    return " ".join("".join(chars).split())


_NO_TITLE |= {fold(name) for name in _UNKNOWN_TRANSLATED}
_NO_AUTHOR |= {fold(name) for name in _UNKNOWN_TRANSLATED}


def match_author(name):
    """"J. R. R. Tolkien", "J.R.R. Tolkien" and "Tolkien, J.R.R." are one author."""
    name = str(name or "").replace("|", ",")
    parts = [part.strip() for part in name.split(",")]
    if len(parts) == 2 and all(parts) and fold(parts[1]).replace(" ", "") not in _NAME_SUFFIXES:
        name = f"{parts[1]} {parts[0]}"
    words, initials = [], ""
    for word in fold(name).split():
        if len(word) == 1 and word.isalpha():
            initials += word
            continue
        if initials:
            words.append(initials)
            initials = ""
        words.append(word)
    if initials:
        words.append(initials)
    folded = " ".join(words)
    return "unknown" if folded in _NO_AUTHOR else folded


def match_title(title, author=None):
    """The title to compare, without the author in front ("Homer, The Iliad", "Homer - The Iliad")."""
    text = str(title or "").strip()
    author = str(author or "").replace("|", ",").strip()
    if author and text.lower().startswith(author.lower()):
        rest = re.match(r"(?:,\s+|\s+[-\u2013\u2014]\s+)(.+)", text[len(author):], re.S)
        if rest:
            text = rest.group(1)
    # A title of nothing but punctuation ("?") still needs telling apart from others.
    return fold(text) or " ".join(text.casefold().split())


def has_no_title(title):
    return match_title(title) in _NO_TITLE


def book_languages(book):
    """Its language codes as one value, "" when it has none."""
    codes = sorted({(language.lang_code or "").strip().lower() for language in getattr(book, "languages", None) or []})
    return ",".join(code for code in codes if code not in _NO_LANGUAGE)


def _medium(book):
    formats = {data.format.upper() for data in getattr(book, "data", None) or [] if data.format}
    if not formats:
        return ""
    return "audio" if formats <= _AUDIO else "text"


def _is_comic(book):
    """None for a book without files."""
    formats = {data.format.upper() for data in getattr(book, "data", None) or [] if data.format}
    return bool(formats & _COMIC) if formats else None


def _series_names(books):
    return {fold(series.name) for book in books for series in (getattr(book, "series", None) or [])[:1]}


def _volumes(books):
    """book id -> its number, for books in a series that numbers several of these books apart."""
    numbers = {}
    for book in books:
        for series in (getattr(book, "series", None) or [])[:1]:
            numbers.setdefault(fold(series.name), {})[book.id] = str(getattr(book, "series_index", ""))
    return {book_id: f"{name}|{number}" for name, ids in numbers.items() if len(set(ids.values())) > 1
            for book_id, number in ids.items()}


def _apart(books, value_of):
    """Split books by a value. Books without one stay with the others while only one value is known."""
    known = {value_of(book) for book in books} - {""}
    if len(known) < 2:
        return [books]
    groups = {}
    for book in books:
        groups.setdefault(value_of(book), []).append(book)
    return list(groups.values())


def split_copies(books, by_language=True):
    """Take apart books with the same title and author that are not copies of each other."""
    volumes = _volumes(books)
    groups = _apart(books, lambda book: volumes.get(book.id, ""))
    groups = [part for group in groups for part in _apart(group, _medium)]
    if by_language:
        groups = [part for group in groups for part in _apart(group, book_languages)]
    return [group for group in groups if len(group) > 1]


def _isbns(book):
    """Its ISBNs as 13 digits, so the short and the long form of one are the same."""
    found = set()
    for identifier in getattr(book, "identifiers", None) or []:
        if (identifier.type or "").lower() not in ("isbn", "isbn13", "isbn10"):
            continue
        digits = re.sub(r"[^0-9X]", "", (identifier.val or "").upper())
        if re.fullmatch(r"[0-9]{9}[0-9X]", digits):
            body = "978" + digits[:9]
            check = -sum(int(d) * (3 if n % 2 else 1) for n, d in enumerate(body)) % 10
            digits = body + str(check)
        if re.fullmatch(r"97[89][0-9]{10}", digits):
            found.add(digits)
    return found


def _other_editions(books):
    known = [isbns for isbns in map(_isbns, books) if isbns]
    return any(not one & other for n, one in enumerate(known) for other in known[n + 1:])


def doubt(books, criteria):
    """Why a person should look before a copy is deleted: a code for the web app, or None."""
    if not (criteria["title"] and criteria["author"]):
        return "loose_criteria"
    if any(not book.authors or match_author(book.authors[0].name) in {"unknown"} | _NO_ONE_AUTHOR for book in books):
        return "unknown_author"
    if criteria["language"] and len({book_languages(book) for book in books}) > 1:
        return "unknown_language"
    if len(_series_names(books)) > 1:  # "Volume 1" of one series and "Volume 1" of another
        return "other_series"
    if len({_is_comic(book) for book in books} - {None}) > 1:  # a novel and its comic adaptation
        return "comic_and_text"
    if _other_editions(books):  # the 7th and the 8th edition of a textbook
        return "other_edition"
    return None
