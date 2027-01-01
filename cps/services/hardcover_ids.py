# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The parts of the Hardcover ID lookup that its task (cps/tasks/auto_hardcover_id.py),
the API and the classic pages share: which result is the book, writing and removing the
identifiers, and what a run says about itself.

A run lives in one web worker, but any worker may be asked about it. So it holds a lock
file while it works (one run at a time, dropped by the kernel if the worker dies) and
keeps its numbers in a small file beside it.
"""

import dataclasses
import fcntl
import json
import os
import re
import time

from .. import db, logger, ub
from .. import metadata_match as matching
from ..utils.text_similarity import author_list_similarity
from . import generation

log = logger.create()

TYPES = ("hardcover-id", "hardcover-slug", "hardcover-edition")
TRIED_DAYS = 30             # how long before a book that wasn't found is searched for again
FEW_READERS = matching.FEW_READERS      # below this a match may be a duplicate, so the search goes on
UNLIKE = 0.6                # a title this different, on a refused result, isn't worth a review

# HardcoverMatchQueue.review_action, next to an admin's "accept", "reject" and "skip"
AUTO = "auto"               # the lookup was sure and wrote the ID
NOT_FOUND = "not_found"     # nothing usable; search_query holds what was asked

_REFUSED = {"title": "Different title", "author": "Different author", "volume": "Another volume",
            "language": "Another language", "about_the_book": "A summary, set or adaptation"}


# ── which result is the book ──────────────────────────────────────────────
class Candidate:
    def __init__(self, result, grade, why, score, reason):
        self.result, self.grade, self.why, self.score, self.reason = result, grade, why, score, reason


def queries(book):
    """What to search for, in turn. The title alone comes before title and author: Hardcover
    puts "Dune" first for "Dune", and 15th for "Dune Frank Herbert"."""
    found = book.queries()
    exact = found[:1] if found and matching.isbn13(found[0]) else []
    title = re.sub(r"\s*[(\[{][^)\]}]*[)\]}]", "", book.title).strip() or book.title.strip()
    volume = re.sub(r"\bvolume (?=\d)", "Vol. ", title, flags=re.IGNORECASE)     # as Hardcover writes it
    return list(dict.fromkeys(exact + ([title, volume] if book.titled else []) + found))


def spellings(book):
    """The titles and the author names Hardcover may have for a book, for a search that only
    finds them written exactly like this."""
    if not book.titled:
        return set(), set()
    titles = {q for q in queries(dataclasses.replace(book, isbn=None, authors=[]))} | {book.title.strip()}
    titles |= {t.replace("'", "\u2019") for t in titles} | {t.replace("\u2019", "'") for t in titles}
    return titles - {""}, author_spellings(book.authors)


def author_spellings(authors):
    """These names with and without a space between initials: "J.R.R. Tolkien", "J. R. R. Tolkien"."""
    authors = {a.strip() for a in authors if a.strip()}
    return authors | {re.sub(r"\.\s+(?=\w\.)", ".", a) for a in authors} | {re.sub(r"\.(?=\w\.)", ". ", a) for a in authors}


def isbn10(isbn13):
    """The ten digit form of an ISBN-13, "" if it has none."""
    if not isbn13.startswith("978"):
        return ""
    body = isbn13[3:12]
    check = (11 - sum(int(d) * (10 - i) for i, d in enumerate(body)) % 11) % 11
    return body + ("X" if check == 10 else str(check))


def rank(book, results, score):
    """The results as Candidates, best first and each Hardcover book once. ``book`` is a
    matching.Book and ``score(result)`` gives ``(confidence, reason)``.

    The rules of automatic metadata fetching decide whether a result can be the book at
    all: a score alone puts volume 13 close to volume 12."""
    judged = [_judge(book, result, score) for result in results]
    _doubt_shared_titles(judged)

    def order(c):
        sure, readers = c.grade == matching.SURE, c.result.readers or 0
        return (sure, sure and (c.why in _BY_OTHER_TITLE or _same_words(book.title, c.result.title)),
                # Hardcover has near-empty duplicates of many books: the one people use wins.
                sure and c.why != "other_title" and readers >= FEW_READERS,
                bool(c.grade), readers if c.grade else 0, c.score)
    best = {}
    for c in sorted(judged, key=order, reverse=True):
        first = best.setdefault(str(c.result.id), c)
        if first is not c and _same_isbn(book, c.result) and not _same_isbn(book, first.result):
            # The ISBN names the edition, whatever title that has.
            first.result = dataclasses.replace(first.result, identifiers={**first.result.identifiers, **c.result.identifiers})
    return list(best.values())


# Matched by one of the other titles Hardcover lists: beside a longer title ("Mythos" for
# "Mythos: The Greek Myths Retold"), or beside a different one ("Der Prozess" for "The Trial").
_BY_OTHER_TITLE = ("short_title", "other_title")


def _doubt_shared_titles(candidates):
    """Another title can sit on several books: Hardcover lists one Harry Potter's German title on
    two of them. Then an admin decides, unless nearly everyone reads the same one."""
    shared = [c for c in candidates if c.grade == matching.SURE and c.why in _BY_OTHER_TITLE]
    if not shared:
        return
    most = max(shared, key=lambda c: c.result.readers)
    rivals = [c for c in shared if c.result.id != most.result.id
              and c.result.readers >= max(FEW_READERS, most.result.readers / 10)]
    for c in shared if rivals else ():
        c.grade = matching.POSSIBLE


def _judge(book, result, score):
    named = matching.Book(title=book.title, authors=book.authors, languages=book.languages)
    same_isbn = _same_isbn(book, result)
    grade, why = matching.judge(named, result)
    if why == "author" and author_list_similarity(book.authors, result.authors)[0] >= 0.9:
        # "Dostoyevsky" and "Dostoevsky"
        grade, why = matching.judge(named, dataclasses.replace(result, authors=book.authors))
    if why == "subtitle" and _same_volume(book.title, result.title):
        grade, why = matching.SURE, "volume_subtitle"
    if same_isbn and (grade or (why == "title" and _part_of_title(book.title, result.title))):
        return Candidate(result, matching.SURE, "isbn", 1.0, "ISBN exact match")
    # Not for numbered volumes, or a result that holds several works: it lists each of them.
    if why in ("title", "subtitle") and not matching.title_numbers(book.title) and not matching.SEVERAL_WORKS.search(result.title or ""):
        for title in result.other_titles or []:
            renamed = dataclasses.replace(result, title=title)
            if matching.judge(named, renamed)[0] == matching.SURE:
                confidence, reason = score(renamed)
                return Candidate(result, matching.SURE, "short_title" if why == "subtitle" else "other_title",
                                 confidence, "Also titled {}: {}".format(title, reason))
    if same_isbn:
        # Files carry the ISBN of a boxed set, or of another book by the author.
        return Candidate(result, None, why, 0.6, "Same ISBN, but: " + _REFUSED.get(why, "unlikely").lower())
    confidence, reason = score(dataclasses.replace(result, title=book.title) if why == "volume_subtitle" else result)
    if grade is None:
        confidence, reason = min(confidence, 0.5), "{}: {}".format(_REFUSED.get(why, "Unlikely"), reason)
    return Candidate(result, grade, why, confidence, reason)


def _same_isbn(book, result):
    return bool(matching.isbn13(book.isbn or "")) and matching.isbn13(book.isbn) in matching.result_isbns(result)


def _part_of_title(ours, theirs):
    """One title inside the other, two words or more: "Mistborn: The Hero of Ages" and "The Hero
    of Ages". Enough next to the same ISBN only."""
    def words(title):
        found = {matching.numeral(w) or w for w in matching.title_content_words(title)}
        return found - {"vol", "book", "part", "no", "number", "graphic", "novel"}
    a, b = words(ours), words(theirs)
    return min(len(a), len(b)) >= 2 and (a <= b or b <= a)


def _same_volume(ours, theirs):
    """"Death Note, Vol. 10" and "Death Note, Vol. 10: Deletion"."""
    def words(title):
        return matching.title_content_words(matching.main_title(title))
    return bool(matching.title_numbers(ours)) and words(ours) == words(theirs)


def settled(candidates):
    """Whether the best candidate is the book, and not a duplicate hardly anyone uses."""
    return bool(candidates) and candidates[0].grade == matching.SURE and candidates[0].result.readers >= FEW_READERS


def _same_words(left, right):
    """Equal titles, give or take a plural: "Leagues under the Sea" and "...Seas"."""
    def words(title):
        return [re.sub(r"s$", "", w) for w in matching.title_content_words(title)]
    return words(left) == words(right)


def worth_a_look(book, candidates):
    """Whether an admin could find the book among these. Another author's book only counts with the
    same title: then the author in the library may be the wrong one."""
    return any(c.grade or matching.title_similarity(book.title, c.result.title) >= (0.92 if c.why == "author" else UNLIKE)
               for c in candidates)


# ── identifiers ───────────────────────────────────────────────────────────
def write_identifiers(calibre_db, book_id, identifiers):
    """Put a result's Hardcover identifiers on the book, in place of any it has. An ISBN is
    only added to a book without one. The caller commits."""
    wanted = {k: str(v).strip() for k, v in (identifiers or {}).items()
              if k in TYPES + ("isbn",) and v is not None and str(v).strip()}
    if not any(k in wanted for k in TYPES):
        return
    for row in calibre_db.session.query(db.Identifiers).filter(db.Identifiers.book == book_id).all():
        if row.type == "isbn":
            wanted.pop("isbn", None)
        elif row.type in TYPES:
            value = wanted.pop(row.type, None)
            if value is None:
                calibre_db.session.delete(row)      # an edition of the book it was before
            elif row.val != value:
                row.val = value
    for id_type, value in wanted.items():
        calibre_db.session.add(db.Identifiers(value, id_type, book_id))
    calibre_db.set_metadata_dirty(book_id)


def remove_identifiers(calibre_db, book_id, identifiers):
    """Take a result's Hardcover identifiers off the book again; others stay. The caller commits."""
    for row in calibre_db.session.query(db.Identifiers).filter(
            db.Identifiers.book == book_id, db.Identifiers.type.in_(TYPES)).all():
        if row.val == str((identifiers or {}).get(row.type, "")):
            calibre_db.session.delete(row)
    calibre_db.set_metadata_dirty(book_id)


def rejected_ids(book_id):
    """The Hardcover books that are not this book: turned down by an admin, or written to it
    and taken off since (the lookup only sees books without an ID)."""
    found = set()
    for row in ub.session.query(ub.HardcoverMatchQueue).filter(ub.HardcoverMatchQueue.book_id == book_id).all():
        if row.review_action in (AUTO, "accept"):
            found.add(str(row.selected_result_id))
        if row.review_action != "reject":
            continue
        try:
            found.update(str(r.get("id")) for r in json.loads(row.hardcover_results))
        except (TypeError, ValueError, AttributeError):
            continue
    return found


def forget_book(book_id):
    """Drop a deleted book's rows, or a new book with its number would inherit them."""
    ub.session.query(ub.HardcoverMatchQueue).filter(ub.HardcoverMatchQueue.book_id == book_id).delete()


# ── the run, seen from every web worker ───────────────────────────────────
def _path(name):
    return os.path.join(generation.shared_dir(), ".cwa-hardcover-ids." + name)


class RunLock:
    """Held by the run that is working."""

    def __init__(self):
        self._fd = None

    def acquire(self, tries=5):
        """False when a run has it. running() holds it for a moment too, hence the retries."""
        fd = os.open(_path("lock"), os.O_RDWR | os.O_CREAT, 0o666)
        for left in reversed(range(tries)):
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._fd = fd
                return True
            except OSError:
                if left:
                    time.sleep(0.1)
        os.close(fd)
        return False

    def release(self):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None


def running():
    lock = RunLock()
    if not lock.acquire(tries=1):
        return True
    lock.release()
    return False


def save_status(status):
    try:
        temporary = "{}.{}".format(_path("status"), os.getpid())
        with open(temporary, "w", encoding="utf-8") as fh:
            json.dump(status, fh)
        os.replace(temporary, _path("status"))
    except OSError as exc:
        log.warning("Could not save the Hardcover ID lookup's status: %s", exc)


def load_status():
    """What the latest run last said about itself, or None."""
    try:
        with open(_path("status"), encoding="utf-8") as fh:
            status = json.load(fh)
    except (OSError, ValueError):
        return None
    return status if isinstance(status, dict) else None


def request_stop():
    with open(_path("stop"), "w", encoding="ascii"):
        pass


def stop_requested():
    return os.path.exists(_path("stop"))


def clear_stop():
    try:
        os.remove(_path("stop"))
    except FileNotFoundError:
        pass
