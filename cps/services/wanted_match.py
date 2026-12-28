# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Is this the book somebody is waiting for?

CWA downloads a book from the Upcoming list with nobody watching, so a match here has to be
much surer than one a person clicks on. Three grades:

- SURE: may download by itself.
- UNSURE: could be it. An admin is asked, with the reason.
- NO: another volume, a sample, a summary, another language.

pick_grade() is for the other case, a book somebody clicked on: it chooses between the files a
source has for it, and turns down every file that could be another book.

Standard library only. ``wanted`` is a dict: title, authors (list), language (ISO 639-2, or None
for any), isbns, series, series_index.
"""

import difflib
import re
import unicodedata

SURE, UNSURE, NO = 2, 1, 0

# What a file without a language is taken to be in.
UNLABELLED = "eng"
SEVERAL = "mul"  # ISO 639-2 for more than one

# How much of the title has to be there before an admin is asked about it.
CLOSE_ENOUGH = 0.85

_DERIVATIVES = frozenset((
    "sample", "excerpt", "preview", "teaser", "summary", "analysis", "workbook", "companion", "abridged",
    "omnibus", "boxset", "bundle", "trilogy", "duology", "collection", "leseprobe", "zusammenfassung",
    "extrait", "anteprima", "estratto", "fragmento", "resumen"))
_DERIVATIVE_PHRASES = ("study guide", "reading guide", "box set", "boxed set", "sneak peek", "conversation starters",
                       "complete series", "sampler", "first chapters", "cliffs notes")
# Subtitles that say nothing about which book it is.
_PLAIN_SUBTITLE = re.compile(
    r"^(?!.*\bgraphic\b)(a|an|the|ein|eine|un|une)?\s*((\w+\s+){0,2})(novel|novella|memoir|thriller|mystery|romance|roman|krimi|novela|romanzo)$")
# Words in a file's or release's name that are not about the book.
_NOISE = frozenset((
    "by", "the", "a", "an", "and", "of", "retail", "ebook", "ebooks", "book", "novel", "epub", "epub3", "kepub", "azw3",
    "azw", "mobi", "pdf", "fb2", "cbz", "cbr", "txt", "v1", "v2", "v3", "v4", "v5", "unabridged", "vol", "volume", "version", "format"))
_LANGUAGE_WORDS = {"english": "eng", "eng": "eng", "en": "eng", "german": "deu", "deutsch": "deu", "ger": "deu",
                   "french": "fra", "francais": "fra", "spanish": "spa", "espanol": "spa", "italian": "ita",
                   "italiano": "ita", "dutch": "nld", "polish": "pol", "portuguese": "por", "russian": "rus"}
_NUMBER_WORDS = {w: str(n) for n, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split(), 1)}
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
# Formats with a digit in their name, which is no volume number.
_NUMBERED_FORMAT = re.compile(r"(?<![a-z0-9])(azw3|epub3|fb2|mp3|mp4|m4a|m4b|kf8|cb7)(?![a-z0-9])", re.IGNORECASE)


def words(text):
    """Lower case words without accents, in any script."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return re.findall(r"[^\W_]+", re.sub(r"['’]", "", text).replace("&", " and "))


def title_words(title):
    """The title's words without '(notes)' and without a subtitle such as ': A Novel'."""
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(title or ""))
    if ":" in text:
        head, __, tail = text.partition(":")
        if words(head) and _PLAIN_SUBTITLE.match(" ".join(words(tail))):
            text = head
    return words(text) or words(title)


def _number(value):
    try:
        return "{:g}".format(float(value))
    except (TypeError, ValueError):
        return None


def numbers(text):
    """Volume numbers in a title, as strings; a year is not one."""
    text = _NUMBERED_FORMAT.sub(" ", str(text or ""))
    found = {_number(n) for n in _NUMBER.findall(text)}
    parts = words(text)
    # "Book Two", but not the "one" of an ordinary title.
    found.update(_NUMBER_WORDS[b] for a, b in zip(parts, parts[1:])
                 if a in ("book", "volume", "vol", "part", "number", "tome", "band") and b in _NUMBER_WORDS)
    return {n for n in found if n and not re.match(r"^(19|20)\d\d$", n)}


def surnames(names):
    out = set()
    for name in names or []:
        head, comma, __ = str(name).partition(",")
        parts = words(head if comma else name)
        if parts:
            out.add(parts[-1])
    return out


def isbn(value):
    """An ISBN as 13 digits, else None."""
    digits = re.sub(r"[^0-9Xx]", "", str(value or "")).upper()
    if len(digits) == 13 and digits.isdigit():
        return digits
    if len(digits) == 10 and digits[:9].isdigit():
        body = "978" + digits[:9]
        return body + str(-sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(body)) % 10)
    return None


def key(title, authors, language=None, kind="ebooks"):
    """The same for two people who ask for the same book."""
    return "|".join((" ".join(title_words(title)), " ".join(sorted(surnames(authors))), language or "", kind))


def _derivative(wanted_title, text):
    have, want = words(text), words(wanted_title)
    line, wanted_line = " ".join(have), " ".join(want)
    return bool((_DERIVATIVES & set(have)) - set(want)) or any(
        p in line and p not in wanted_line for p in _DERIVATIVE_PHRASES)


def _other_volume(wanted, text, index=None):
    """The text names a volume number that isn't the wanted book's."""
    own = numbers(wanted["title"])
    if wanted.get("series_index") not in (None, ""):
        own = own | {_number(wanted["series_index"])}
    if index not in (None, "") and wanted.get("series_index") not in (None, "") \
            and _number(index) and _number(index) != _number(wanted["series_index"]):
        return True
    named = numbers(text)
    return bool(named and own and not named <= own)


def _coverage(want, have):
    have = set(have)
    return sum(1 for w in want if w in have) / len(want) if want else 0.0


def _wanted_isbns(wanted):
    return {isbn(i) for i in wanted.get("isbns") or []} - {None}


def grade_book(wanted, title, authors, isbns=(), series_index=None):
    """Whether a described book (a source's result, a library book) is the wanted one: (grade, reason).
    Says nothing about its language or format."""
    if _derivative(wanted["title"], title):
        return NO, "a sample, summary or collection"
    if _wanted_isbns(wanted) & ({isbn(i) for i in isbns} - {None}):
        return SURE, "same ISBN"
    if _other_volume(wanted, title, series_index):
        return NO, "another volume"
    want, have = title_words(wanted["title"]), title_words(title)
    same_author = bool(surnames(wanted["authors"]) & surnames(authors))
    if want == have:
        if not wanted["authors"]:
            return UNSURE, "the request names no author"
        if same_author:
            # A volume number only one side has: "Dune" and "Dune (Book 2)".
            if numbers(title) - numbers(wanted["title"]) - {_number(wanted.get("series_index"))}:
                return UNSURE, "it names a volume number"
            return SURE, "same title and author"
        return (UNSURE, "it names no author") if not authors else (NO, "another author")
    if authors and wanted["authors"] and not same_author:
        return NO, "another author"
    # Both ways, or "Dune" would match every title with that word in it.
    if (_coverage(want, have) >= CLOSE_ENOUGH and _coverage(have, want) > 0.5) \
            or want == words(str(title).partition(":")[0]):
        return UNSURE, "the title is a little different"
    return NO, "another title"


def grade_language(wanted, language):
    """(grade, reason) for an ISO 639-2 code, or None when it isn't known."""
    if not wanted.get("language"):
        return SURE, ""
    if not language:
        # Many sources never give one. Nearly all such files are in English; the language inside the
        # file is checked after the import. For other languages it would be a guess.
        return (SURE, "") if wanted["language"] == UNLABELLED else (UNSURE, "the language isn't given")
    if language == SEVERAL:
        return UNSURE, "it names several languages"
    return (SURE, "") if language == wanted["language"] else (NO, "another language")


def grade_formats(formats, importable):
    known = {str(f).lower().lstrip(".") for f in formats if f}
    if not known:
        return UNSURE, "the format isn't given"
    return (SURE, "") if known & set(importable) else (NO, "a format CWA can't import")


def grade_release(wanted, name, authors=()):
    """Whether a release name such as "Susanna Clarke - Piranesi (2020) (retail) (epub)" is the wanted
    book: (grade, reason). Every word has to be accounted for, else it is UNSURE."""
    if _derivative(wanted["title"], name):
        return NO, "a sample, summary or collection"
    if _other_volume(wanted, name):
        return NO, "another volume"
    want, have = title_words(wanted["title"]), words(name)
    if _coverage(want, have) < CLOSE_ENOUGH:
        return NO, "another title"
    if not wanted["authors"]:
        return UNSURE, "the request names no author"
    start = next((i for i in range(len(have) - len(want) + 1) if have[i:i + len(want)] == want), None)
    rest = [w for w in have if w not in want] if start is None else have[:start] + have[start + len(want):]
    explained = set(_NOISE) | set(_LANGUAGE_WORDS) | set(words(wanted.get("series")))
    for author in list(wanted["authors"]) + list(authors):
        explained.update(words(author))
    if wanted.get("series_index") not in (None, ""):
        explained.add(_number(wanted["series_index"]))
    unknown = [w for w in rest if w not in explained and w.lstrip("0") not in explained
               and not re.match(r"^(19|20)\d\d$", w)]
    named = surnames(wanted["authors"])
    if not named & (set(rest) | surnames(authors)):
        # "Tolstoi" for "Tolstoy" is worth a question. Any other name is somebody else's book.
        if (unknown or authors) and not any(
                difflib.get_close_matches(n, unknown + sorted(surnames(authors)), 1, 0.75) for n in named):
            return NO, "another author"
        return UNSURE, "it doesn't name the author"
    if start is None:
        return UNSURE, "the title is a little different"
    if unknown:
        return UNSURE, "its name also says “{}”".format(" ".join(unknown[:4]))
    return SURE, "title and author match"


def language_in_name(wanted, name):
    """The language a release name mentions (ISO 639-2), SEVERAL, or None. "French" in a book by Tana
    French, or in the title, says nothing."""
    own = set(words(wanted["title"])) | set(words(wanted.get("series")))
    for author in wanted["authors"]:
        own.update(words(author))
    found = {_LANGUAGE_WORDS[w] for w in words(name) if w in _LANGUAGE_WORDS and len(w) > 2 and w not in own}
    return SEVERAL if len(found) > 1 else found.pop() if found else None


def worst(*grades):
    """The lowest of several (grade, reason) pairs."""
    return min(grades, key=lambda g: g[0])


# ---------------------------------------------------------------------------
# A file for a book somebody clicked on
# ---------------------------------------------------------------------------

FITS, WEAK = 2, 1

_FILE_WORDS = _NOISE | frozenset((
    "audiobook", "audiobooks", "audio", "m4a", "m4b", "mp3", "flac", "lit", "rtf", "docx", "djvu", "zip", "rar",
    "sir", "dr", "dame", "complete", "original", "text", "edition", "illustrated", "annotated"))
_SERIES_WORDS = frozenset(("series", "saga", "cycle", "chronicles", "trilogy"))
_COMICS = frozenset(("comic", "comics", "manga", "graphic"))
_BRAZILIAN = re.compile(r"\bpt[ ._-]?br\b", re.IGNORECASE)
_BRACKETS = re.compile(r"\([^)]*\)?|\[[^\]]*\]?|\{[^}]*\}?")
_GROUP_TAG = re.compile(r"(?<=\w)-(\w+)$")
_ARTICLES = ("the", "a", "an")
# From this many words on, what follows a colon is a description and not the title of a sequel.
_LONG_SUBTITLE = 5


def _bare(parts):
    """Without a leading article, because names also say "Hobbit, The"."""
    return parts[1:] if len(parts) > 1 and parts[0] in _ARTICLES else parts


def _titles(wanted):
    """The ways a file may write the title: [(words, whether it is only the first part)]."""
    title = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(wanted["title"] or ""))
    out = [(_bare(title_words(title)), False)]
    # "The Hobbit, or There and Back Again"
    either = re.split(r"[,;:]\s+or\b", title, maxsplit=1, flags=re.IGNORECASE)
    if len(either) == 2 and words(either[0]):
        out.append((_bare(words(either[0])), False))
    # "Sapiens: A Brief History of Humankind", but not "Dune: Messiah" or a volume of a series.
    head, colon, tail = title.partition(":")
    if colon and words(head) and not wanted.get("series"):
        if len(words(tail)) >= _LONG_SUBTITLE or words(tail) == words(wanted.get("subtitle")):
            out.append((_bare(words(head)), True))
    return [t for t in out if t[0]]


def _explained_before(before, known):
    return all(w in known for w in before)


def _explained_after(after, known, author):
    """Whether the words after the title leave it the same book. Once the author has been named the
    rest is the uploader's; before that an unknown word means another title ("Dune Messiah")."""
    if after and after[0] == "or":  # "Frankenstein, or The Modern Prometheus"
        return True
    for i, word in enumerate(after):
        if word in author["surnames"]:
            return True
        if word in known:
            continue
        # A middle name: "Mary Wollstonecraft Shelley"
        if i and after[i - 1] in author["words"] and i + 1 < len(after) and after[i + 1] in author["surnames"]:
            continue
        return False
    return True


def pick_grade(wanted, name, authors=()):
    """How well a file's name fits the book somebody asked for: FITS, WEAK (only when nothing fits
    better) or NO. ``wanted`` may also have ``subtitle``."""
    name = str(name or "").strip()
    if _derivative(wanted["title"], name) or _other_volume(wanted, name):
        return NO
    if (_COMICS & set(words(name))) - set(words(wanted["title"])):
        return NO
    named = surnames(wanted["authors"])
    if authors and named and not named & {w for a in authors for w in words(a)}:
        return NO

    author_words = {w for a in wanted["authors"] for w in words(a)}
    # "HG Wells"
    author_words.update("".join(w for w in words(a) if len(w) == 1) for a in wanted["authors"])
    tag = _GROUP_TAG.search(name)
    if tag and not set(words(tag.group(1))) & (set(words(wanted["title"])) | author_words):
        name = name[:tag.start()]
    for surname in named:  # "Bram Stoker's Dracula"
        name = re.sub(r"\b({})\\*['’]s\b".format(re.escape(surname)), r"\1", name, flags=re.IGNORECASE)

    # What is in brackets describes the file, unless the title or the author is only there.
    have, everything = words(_BRACKETS.sub(" ", name)), words(name)
    # "Bram Stroker"
    named = named | {m for n in named for m in difflib.get_close_matches(n, everything, 1, 0.85)
                     if len(n) > 4 and m not in set(words(wanted["title"]))}
    author = {"surnames": named, "words": author_words | named}
    known = _FILE_WORDS | set(_LANGUAGE_WORDS) | author["words"] | set(words(wanted.get("subtitle")))
    if wanted.get("series"):
        known = known | _SERIES_WORDS | set(words(wanted["series"]))
        if wanted.get("series_index") not in (None, ""):
            index = _number(wanted["series_index"])
            known = known | {index, "0{}".format(index)}
    if _BRAZILIAN.search(name):
        known = known | {"pt", "br", "ptbr"}
    known = known | {w for w in everything if re.match(r"^(19|20)\d\d$", w)}

    says_author = bool(authors) or bool(named & set(everything))
    language = "por" if _BRAZILIAN.search(name) else language_in_name(wanted, name)
    if wanted.get("language") and language not in (None, SEVERAL, wanted["language"]):
        return NO
    foreign = language not in (None, SEVERAL, wanted.get("language") or UNLABELLED)

    for want, only_head in _titles(wanted):
        for text in (have, everything):
            for i in range(len(text) - len(want) + 1):
                if text[i:i + len(want)] != want:
                    continue
                before, after = text[:i], text[i + len(want):]
                if not _explained_before(before, known) or not _explained_after(
                        after, known, {"surnames": set(), "words": author["words"]} if only_head else author):
                    continue
                if says_author:
                    return WEAK if only_head or foreign else FITS
                # A title of one word fits too many books to go without the author.
                if len([w for w in want if w not in _NOISE]) > 1 and not only_head:
                    return WEAK
    return NO
