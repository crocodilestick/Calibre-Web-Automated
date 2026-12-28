# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Books in the library that hold another book's metadata, and the way back.

Automatic fetching before 5.0 took a provider's first result without checking that it was
the same book. It changed the library only, so the EPUB still says what the book is.
A later save can have written the wrong values into the EPUB as well. The folder then still
has the author and title the book came with, because that fetch never renamed it. An edit
renames the folder too; the last witness is ingest's backup of the original file.
``plan`` compares the two. It reports a book when

* "author" or "title": the library and the file name different ones, or
* "original": only the backup of the imported file names another author, or
* "folder": the file agrees with the library, but the folder is another author's, or
* "match": the Kobo link the fetch left behind is for a book with another title. The
  author can be right then and the series, date and description still wrong.

and lists what a repair would change. What the file knows comes from the file. What only
the wrong match can have written is emptied, for a new lookup to fill in. Tags, rating and
cover are left alone.
"""

import html
import io
import os
import re
import zipfile
from dataclasses import dataclass, field
from datetime import timedelta

from lxml import etree

from .. import metadata_match as matching
from ..epub_helper import get_content_opf
from . import metadata_history as history

FORMATS = ("EPUB", "KEPUB")
SOURCE_NAME = "Book file"

_DC = "{http://purl.org/dc/elements/1.1/}"
_OPF = "{http://www.idpf.org/2007/opf}"
_MAX_OPF = 20 * 1024 * 1024
_NO_TITLE = frozenset(("", "unknown", "untitled", "title", "cover"))
# "The Legend Next Door (Totally Pucked Book 2)"
_SERIES_IN_TITLE = re.compile(
    r"[(\[]\s*([^()\[\]]+?)[,:]?\s+(?:book|bk\.?|vol\.?|volume|#)\s*#?(\d+(?:\.\d+)?)\s*[)\]]", re.IGNORECASE)


@dataclass
class FileMetadata:
    title: str = ""
    authors: list = field(default_factory=list)
    series: dict = None                     # {"name", "index"}
    description: str = ""
    publisher: str = ""
    published_date: str = ""


def _text(element):
    return " ".join("".join(element.itertext()).split())


def _plain_name(name):
    """"Nash, Ariana" as "Ariana Nash"."""
    parts = [p.strip() for p in name.split(",")]
    if len(parts) == 2 and all(parts) and parts[1].lower().rstrip(".") not in ("jr", "sr", "ii", "iii", "iv", "phd", "md"):
        return "{1} {0}".format(*parts)
    return name


def _authors(metadata, refined):
    found = []
    for creator in metadata.iter(_DC + "creator"):
        role = creator.get(_OPF + "role") or refined.get((creator.get("id"), "role")) or "aut"
        if role.strip().lower() != "aut":
            continue
        for name in re.split(r"\s*[&;]\s*", _text(creator)):
            name = _plain_name(name)
            if name and name.lower() != "unknown" and name not in found:
                found.append(name)
    return found


def _series(metas, refined, title):
    named = {m.get("name"): (m.get("content") or "").strip() for m in metas if m.get("name")}
    name, index = named.get("calibre:series"), named.get("calibre:series_index")
    if not name:
        for meta in metas:
            if meta.get("property") == "belongs-to-collection" and _text(meta) \
                    and refined.get((meta.get("id"), "collection-type"), "series") == "series":
                name, index = _text(meta), refined.get((meta.get("id"), "group-position"))
                break
    if not name:
        in_title = _SERIES_IN_TITLE.search(title)
        if in_title:
            name, index = in_title.groups()
            name = name.split(":")[0].strip()       # "Hockey Guys: a series of stand-alone novels"
    if not name:
        return None
    try:
        return {"name": name, "index": str(float(index))}
    except (TypeError, ValueError):
        return {"name": name, "index": "1.0"}


def _date(value):
    found = re.match(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?", value)
    if not found or int(found.group(1)) < 1000:
        return ""
    year, month, day = found.groups()
    return "{}-{}-{}".format(year, month or "01", day or "01")


def read_file(path):
    """What an EPUB (a path or an open file) says about itself, or None when it can't be read."""
    try:
        with zipfile.ZipFile(path) as book:
            if any(i.file_size > _MAX_OPF for i in book.infolist() if i.filename.lower().endswith(".opf")):
                return None
        root, _name = get_content_opf(path)
    except (OSError, KeyError, IndexError, ValueError, RuntimeError, NotImplementedError,
            zipfile.BadZipFile, etree.LxmlError):
        return None
    metadata = root.find(_OPF + "metadata")
    if metadata is None:
        return None
    metas = list(metadata.iter(_OPF + "meta"))
    refined = {((m.get("refines") or "").lstrip("#"), m.get("property")): _text(m) for m in metas if m.get("refines")}

    def first(name):
        return next((t for t in (_text(e) for e in metadata.iter(_DC + name)) if t), "")
    title = first("title")
    return FileMetadata(
        title="" if title.lower() in _NO_TITLE or not re.search(r"[^\W\d_]", title) else title,
        authors=_authors(metadata, refined), series=_series(metas, refined, title),
        description="".join(next((e for e in metadata.iter(_DC + "description") if _text(e)), root).itertext()).strip()
        if first("description") else "", publisher=first("publisher"), published_date=_date(first("date")))


def file_of(book, library):
    """Path of the book's EPUB or KEPUB, or None."""
    names = {d.format.upper(): d.name for d in book.data}
    for fmt in FORMATS:
        if fmt in names:
            return os.path.join(library, book.path, "{}.{}".format(names[fmt], fmt.lower()))
    return None


def folder_of(path):
    """The author and title in a book's folder name, "J.J_ Mulder/Save the Game (570)"."""
    author, _sep, title = str(path or "").replace("\\", "/").partition("/")
    title = re.sub(r"\s*\(\d+\)$", "", title)
    author = _plain_name(author.replace("_", ".").strip())
    if not title or author.lower() in ("", "unknown"):
        return None
    return FileMetadata(title=" ".join(title.replace("_ ", ": ").replace("_", " ").split()), authors=[author])


# ── backups of imported files ─────────────────────────────────────────────
_MAX_BACKUP = 200 * 1024 * 1024


def _backups_on(day):
    """``(archive or None, name)`` of the EPUBs ingest backed up on ``day`` ("2026-05-16")."""
    from .. import paths
    folder = os.path.join(paths.processed_books_dir(), "imported")
    archive = os.path.join(folder, day + "-imported.zip")
    try:
        with zipfile.ZipFile(archive) as z:
            return [(archive, i.filename) for i in z.infolist()
                    if i.filename.lower().endswith((".epub", ".kepub")) and i.file_size <= _MAX_BACKUP]
    except (OSError, zipfile.BadZipFile):
        return []


def _pages(source):
    """The words on each page of an EPUB, without the markup, which calibre rewrites."""
    found = set()
    with zipfile.ZipFile(source) as z:
        for item in z.infolist():
            if item.filename.lower().endswith((".xhtml", ".html", ".htm")) and item.file_size <= _MAX_OPF:
                page = z.read(item).decode("utf-8", "ignore")
                page = re.sub(r"(?is)<head\b.*?</head>|<(style|script)\b.*?</\1>|<[^>]*>", " ", page)
                words = matching.normalize_title(re.sub(r"[()\[\]{}]", " ", html.unescape(page)))
                if words:
                    found.add(words)
    return found


def original_of(book, authors, path, backups=None):
    """The FileMetadata of the backup of this very book, when its file name suggests that the
    library has the wrong author. A book that names the library's author inside is left alone:
    that is a co-author, or someone's correction. ``backups`` caches the listing per day."""
    backups = {} if backups is None else backups
    if not book.timestamp:
        return None
    words = set(matching.title_content_words(matching.main_title(book.title) or book.title))
    surnames = {matching.normalize_title(_plain_name(a)).split()[-1] for a in authors if matching.normalize_title(a)}
    pages = None
    for offset in (0, -1, 1):       # backups are filed by local date, the library has UTC
        day = (book.timestamp + timedelta(days=offset)).strftime("%Y-%m-%d")
        if day not in backups:
            backups[day] = _backups_on(day)
        for archive, name in backups[day]:
            named = set(matching.normalize_title(os.path.splitext(os.path.basename(name))[0]).split())
            if not words or not words <= named or surnames & named:
                continue
            try:
                pages = _pages(path) if pages is None else pages
                if any(surnames & set(page.split()) for page in pages):
                    return None
                with zipfile.ZipFile(archive) as z:
                    data = io.BytesIO(z.read(name))
                if len(pages & _pages(data)) * 2 > len(pages):
                    return read_file(data)
            except (OSError, KeyError, RuntimeError, NotImplementedError, zipfile.BadZipFile):
                continue
    return None


# ── comparing ─────────────────────────────────────────────────────────────
def _same_title(left, right):
    """The same title, give or take a subtitle or series on one side."""
    a, b = matching.normalize_title(left), matching.normalize_title(right)
    return a == b or matching.main_title(left) == b or matching.main_title(right) == a


def _titles_differ(left, right):
    """True for two titles that can't be spellings of one."""
    if _same_title(left, right):
        return False
    a, b = set(matching.title_content_words(left)), set(matching.title_content_words(right))
    if not a or not b or len(a & b) / min(len(a), len(b)) >= 0.6:
        return False
    return matching.title_similarity(left, right) < 0.6


def _name_words(names):
    return {w for name in names for w in matching.normalize_title(name).split() if len(w) > 1}


def _wrong_link(slug, title):
    """Whether a store link ("on-the-road-the-original-scroll-2") is for a book with another title."""
    words = set(matching.title_content_words(re.sub(r"-\d+$", "", str(slug)).replace("-", " ")))
    # "I'm Your Guy" is im-your-guy at one store and i-m-your-guy at another.
    for spelling in (title, re.sub(r"['\u2019]", "", title)):
        whole = set(matching.title_content_words(spelling))
        main = set(matching.title_content_words(matching.main_title(spelling)))
        if not words or not main or not all(w.isascii() for w in whole) or words <= whole or main <= words:
            return False
    return True


def _plain(text):
    return " ".join(re.sub(r"<[^>]*>", " ", text or "").split())


def _without_wrong_links(identifiers, title, wrong_title):
    """The identifiers less those of the other book: Kobo's always, Hardcover's when it names
    another title, and every provider's when they were looked up under a wrong one."""
    drop = {"kobo"}
    if wrong_title:
        drop |= {"itunes", "ibdb", "google"}
    if wrong_title or _wrong_link(identifiers.get("hardcover-slug", ""), title):
        drop |= {k for k in identifiers if k.startswith("hardcover")}
    return {k: v for k, v in identifiers.items() if k not in drop}


def _author_set(names):
    return {" ".join(sorted(matching.normalize_title(n).split())) for n in names}


@dataclass
class Plan:
    reasons: list
    changes: list           # [{"field", "now", "after"}]


def _wrong_folder(authors, file, folder):
    """Whether the folder is another author's than the library and the file agree on.
    Folder names are ASCII, so they say nothing about "Лев Толстой" or "Jo Nesbø"."""
    return bool(folder and authors and all(w.isascii() for w in _name_words(authors))
                and not matching.authors_agree(authors, folder.authors)
                and (not file.authors or matching.authors_agree(authors, file.authors)))


def plan(now, file, folder=None, original=False):
    """What is wrong with a book and what a repair changes, or None when it looks right.

    ``now`` is metadata_history.snapshot of the book, ``file`` its FileMetadata and
    ``folder`` what folder_of says. ``original``: ``file`` is the backup of the import, so
    all that differs came later."""
    known_authors = [a for a in now["authors"] if a.strip().lower() != "unknown"]
    refiled = _wrong_folder(known_authors, file, folder)
    if refiled:
        # The file was overwritten too, so nothing else in it can be trusted.
        file = FileMetadata(title=folder.title if _titles_differ(now["title"], folder.title) else "",
                            authors=folder.authors)
    author = bool(file.authors and known_authors and not matching.authors_agree(known_authors, file.authors))
    title = bool(file.title and _titles_differ(now["title"], file.title))
    kobo = now["identifiers"].get("kobo")
    link = bool(kobo and _wrong_link(kobo, file.title or now["title"]))
    reasons = [name for name, found in (("author", author and not refiled and not original),
                                        ("original", author and original), ("folder", refiled),
                                        ("title", title), ("match", link)) if found]
    if not reasons:
        return None
    # A shared name word ("Benjamin Alire S?enz") is a misspelling, not another author.
    another_author = author and not _name_words(known_authors) & _name_words(file.authors)
    another_book = link or title or another_author
    # Without a trace of the fetch, someone may have written the rest by hand.
    empty = link or refiled or (original and another_author) or (another_author and (title or bool(kobo)))
    after = {}
    if file.title and another_book and not _same_title(now["title"], file.title) and (title or not original):
        after["title"] = file.title
    if file.authors and (author or link) and _author_set(now["authors"]) != _author_set(file.authors):
        after["authors"] = file.authors
    if another_book:
        for name in ("series", "publisher", "published_date", "description"):
            value = getattr(file, name)
            if value or (empty and now[name]):
                after[name] = value
    if now["series"] and after.get("series") \
            and matching.normalize_title(now["series"]["name"]) == matching.normalize_title(after["series"]["name"]):
        # The same series. 1 is also what files say that don't know the number.
        if after["series"]["index"] in ("1.0", str(now["series"]["index"])):
            del after["series"]
    if "description" in after and _plain(after["description"]) == _plain(now["description"]):
        del after["description"]
    if empty:
        after["identifiers"] = _without_wrong_links(now["identifiers"], file.title or now["title"], "title" in after)
    changes = [{"field": name, "now": now[name], "after": value}
               for name, value in after.items() if value != now[name]]
    return Plan(reasons, changes) if changes else None


def plan_for(book, library, backups=None):
    """``(plan or None, readable)`` for a book of the library. ``backups``: see original_of."""
    path = file_of(book, library)
    file = read_file(path) if path else None
    if not file:
        return None, False
    now = history.snapshot(book)
    found = plan(now, file, folder_of(book.path))
    if not found:
        original = original_of(book, now["authors"], path, backups)
        found = plan(now, original, original=True) if original else None
        if found and "original" not in found.reasons:
            found = None
    if found and history.still_repaired(book.id, str(book.uuid or ""), now):
        found = None
    return found, True


def edits(changes):
    """The changes as the body of PATCH /books/<id>."""
    body = {}
    for change in changes:
        name, value = change["field"], change["after"]
        if name == "series":
            body["series"] = value["name"] if value else ""
            body["series_index"] = value["index"] if value else 1
        else:
            body["pubdate" if name == "published_date" else name] = value
    return body
