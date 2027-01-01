# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Puts a model.Source into CWA.

preview() says what would happen and changes nothing. run() does it, in this order:

1. shared libraries, when the other app had several or somebody saw only some of them
2. the books, a batch at a time, copied byte for byte: no conversion and no Kindle fixes, so
   KOReader and every saved place still know the file
3. accounts, with all their limits set before anybody can sign in
4. shelves, magic shelves, read marks, places and highlights

Running it again adds only what isn't there. A book carries an id made from the other app's
(_uuid), and nothing somebody has in CWA by then (a place, a read mark, an account's password
or roles) is replaced. A person who has an account here already keeps it.
"""

import copy
import hashlib
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm.attributes import flag_modified
from werkzeug.security import generate_password_hash

from .. import calibre_db, config, constants, helper, libraries, logger, magic_shelf, ub
from ..progress_syncing.checksums import calculate_koreader_partial_md5, store_checksum
from ..library import opf_fast
from ..library.native_writer import canonicalize_lang
from .files import Files, format_of
from .model import BookFile
from .values import is_bcrypt

log = logger.create()

APP_NAMES = {"grimmory": "Grimmory", "bookorbit": "BookOrbit"}
BATCH = 20
SHOWN = 200         # problems listed one by one; the rest are counted
NEW, SKIP = "new", "skip"

_COVER_FORMATS = ("EPUB", "KEPUB", "PDF", "FB2", "CBZ", "CBR", "CB7", "CBT", "M4B", "M4A", "MP3")
_PAGED = ("PDF", "DJVU", "DJV")
_COMICS = ("CBZ", "CBR", "CBT", "CB7")
_AUDIO = {e.upper() for e in constants.EXTENSIONS_AUDIO}


class ImportProblem(Exception):
    """Nothing can be moved. The message is for the admin; the code names the case."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


class Cancelled(Exception):
    pass


def check_library():
    if not config.db_configured:
        raise ImportProblem("Set up a library first.", "no_library")
    if config.config_use_google_drive:
        raise ImportProblem("Books can't be moved into a library on Google Drive.", "google_drive")


_writers = {}


def _writer():
    """The writer that takes a book as it is, with the metadata it is given."""
    from ..library.native_writer import NativeWriter
    folder, env = config.get_book_path(), os.environ.copy()
    if config.config_calibre_split:
        env["CALIBRE_OVERRIDE_DATABASE_PATH"] = os.path.join(config.config_calibre_dir, "metadata.db")
    if folder not in _writers:
        _writers[folder] = NativeWriter(folder, env=env)
    return _writers[folder]


def _patiently(write, *args, **kwargs):
    """Another import may hold the library, or a NAS may be slow: try for some minutes."""
    from ..library.writer import WriterError
    for wait in (2, 10, 30, 60, None):
        try:
            return write(*args, **kwargs)
        except WriterError as ex:
            if not ex.retryable or wait is None:
                raise
            log.warning("Move: the library is busy, trying again: %s", ex)
            time.sleep(wait)


# -- which book is which -----------------------------------------------------------------------

def _uuid(source, book):
    """The same for this book in every run: its id there and the second it was added."""
    added = book.added.isoformat(timespec="seconds") if book.added else ""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "cwa-move:{}:{}:{}".format(source.app, book.id, added)))


def _item(source, book, path, fmt):
    return {
        "path": path, "fmt": fmt, "title": book.title, "authors": book.authors, "tags": book.tags,
        "series": book.series, "series_index": book.series_index, "publisher": book.publisher,
        "pubdate": book.pubdate, "languages": book.languages, "identifiers": book.identifiers,
        "comments": book.description, "uuid": _uuid(source, book),
        "timestamp": book.added.astimezone(timezone.utc).isoformat(sep=" ") if book.added else None}


class _Library:
    """The books CWA had before the move."""

    def __init__(self):
        self.root = config.get_book_path()
        self.uuids, self.sizes = {}, defaultdict(list)
        with closing(sqlite3.connect("file:{}?mode=ro".format(libraries._metadata_db()), uri=True, timeout=30)) as con:
            self.uuids = dict(con.execute("SELECT uuid, id FROM books"))
            for book_id, folder, name, fmt, size in con.execute(
                    "SELECT b.id, b.path, d.name, d.format, d.uncompressed_size FROM data d JOIN books b ON b.id = d.book"):
                self.sizes[fmt.upper(), size].append(
                    (book_id, os.path.join(self.root, folder, name + "." + fmt.lower())))
            try:
                # calibre leaves the checksums of a book it deletes
                self.checksums = dict(con.execute("SELECT checksum, book FROM book_format_checksums "
                                                  "WHERE book IN (SELECT id FROM books)"))
            except sqlite3.OperationalError:    # KOReader sync was never on
                self.checksums = {}

    def with_file(self, files):
        """The book that holds one of these (BookFile, path, format), or that once did."""
        for file, path, fmt in files:
            for checksum in file.checksums:
                if checksum in self.checksums:
                    return self.checksums[checksum]
            by_checksum = self._same_size(fmt, os.path.getsize(path))
            if by_checksum:
                known = by_checksum.get(calculate_koreader_partial_md5(path))
                if known:
                    return known
        return None

    def _same_size(self, fmt, size):
        """{checksum: book} of the files here of this format and size, each read once."""
        found = self.sizes.get((fmt, size))
        if isinstance(found, list):
            by_checksum = {}
            for book_id, path in found:
                checksum = calculate_koreader_partial_md5(path)
                if checksum:
                    by_checksum.setdefault(checksum, book_id)
            found = self.sizes[fmt, size] = by_checksum
        return found


class _Plan:
    """What becomes of each book: ``files`` holds (BookFile, path, format) by book id, ``known``
    the CWA book it already is."""

    def __init__(self, source, folder, progress=None):
        self.source, self.at = source, Files(folder)
        self.files, self.known = {}, {}
        self.missing = []               # (book, path) of files that aren't here
        self.spare = Counter()          # book id: files CWA has no place for
        for n, book in enumerate(source.books):
            taken = []
            for file in book.files:
                path, more = self.at.content(file)
                if path is None:
                    self.missing.append((book, file.path))
                    continue
                fmt = format_of(file, path)
                self.spare[book.id] += more
                if fmt in [t[2] for t in taken]:
                    self.spare[book.id] += 1
                else:
                    taken.append((file, path, fmt))
            if "KEPUB" not in [t[2] for t in taken]:
                beside = next(filter(None, (self.at.kepub(t[1]) for t in taken)), None)
                if beside:
                    taken.append((BookFile(id="", path=beside, fmt="KEPUB"), beside, "KEPUB"))
            if taken:
                self.files[book.id] = taken
            if progress and n % 100 == 0:
                progress(n / len(source.books))
        self._match()

    def _match(self):
        here, taken, open_books = _Library(), set(), []
        for book in self.source.books:      # its own id, whether or not the file is still there
            known = here.uuids.get(_uuid(self.source, book))
            if known:
                self.known[book.id] = known
                taken.add(known)
            elif book.id in self.files:
                if book.unread:
                    self._read(book)
                open_books.append(book)
        if not here.uuids or not open_books:
            return
        # Two books there never become one here: each CWA book is matched once.
        rest = []
        for book in open_books:
            known = here.with_file(self.files[book.id])
            if known and known not in taken:
                self.known[book.id] = known
                taken.add(known)
            else:
                rest.append(book)
        theirs = {_uuid(self.source, b) for b in self.source.books}
        moved = {i for u, i in here.uuids.items() if u in theirs}
        found = _writer().find_books([_item(self.source, b, *self.files[b.id][0][1:]) for b in rest])
        for book, known in zip(rest, found):
            if known and known not in taken and known not in moved:
                self.known[book.id] = known
                taken.add(known)

    def _read(self, book):
        """Title, author and the rest from the EPUB, for a book the other app has none of."""
        for __, path, fmt in self.files[book.id]:
            if fmt != "EPUB":
                continue
            try:
                found = opf_fast.parse_epub(path)
            except opf_fast.OpfError as ex:
                log.info("Move: '%s' keeps its file name as title: %s", book.title, ex)
                continue
            if found["title"]:
                book.title, book.unread = found["title"], False
                for ours, theirs in (("authors", "authors"), ("tags", "tags"), ("publisher", "publisher"),
                                     ("pubdate", "pubdate"), ("languages", "languages"),
                                     ("identifiers", "identifiers"), ("description", "comments")):
                    if not getattr(book, ours):
                        setattr(book, ours, found[theirs])
                if not book.series:
                    book.series, book.series_index = found["series"], found["series_index"]
                return

    def new_books(self):
        return [b for b in self.source.books if b.id in self.files and b.id not in self.known]


# -- preview -----------------------------------------------------------------------------------

def _plain(cfi):
    """The CFI without the element ids that some apps add, to tell the same place written twice."""
    return re.sub(r"\[[^\]]*\]", "", cfi or "")


def _account_for(user, accounts):
    """The account that is this person's, by name or else by e-mail address."""
    by_name = next((a for a in accounts if a.name.lower() == user.name.strip().lower()), None)
    return by_name or next((a for a in accounts if user.email and (a.email or "").lower() == user.email.lower()), None)


def _accounts():
    return [u for u in ub.session.query(ub.User).order_by(ub.User.id) if not u.role_anonymous()]


def needs_libraries(source):
    return len(source.libraries) > 1 or any(u.libraries is not None for u in source.users)


def people(source):
    """The other app's accounts and which CWA account each would become."""
    accounts = _accounts()
    names = {library.id: library.name for library in source.libraries}
    count = {kind: Counter(x.user for x in getattr(source, kind)) for kind in ("places", "highlights", "reviews", "bookmarks")}
    seconds = Counter()
    for s in source.sessions:
        seconds[s.user] += s.seconds
    read = Counter(s.user for s in source.statuses if s.status == "finished")
    shelves = Counter(s.user for s in source.shelves if s.books) + Counter(s.user for s in source.magic_shelves)
    result = []
    for user in source.users:
        known = _account_for(user, accounts)
        result.append({
            "id": user.id, "name": user.name, "email": user.email, "admin": user.admin, "active": user.active,
            "account": known.id if known else NEW if user.active else SKIP,
            "name_taken": any(a.name.lower() == user.name.strip().lower() for a in accounts),
            "sign_in": _sign_in(user), "koreader": bool(user.kosync_md5),
            "libraries": None if user.libraries is None else [names[i] for i in user.libraries if i in names],
            "allowed_tags": user.allowed_tags, "denied_tags": user.denied_tags,
            "shelves": shelves[user.id], "read": read[user.id], "places": count["places"][user.id],
            "highlights": count["highlights"][user.id], "reviews": count["reviews"][user.id],
            "bookmarks": count["bookmarks"][user.id], "hours": round(seconds[user.id] / 3600, 1), "goal": user.goal})
    return result


def _sign_in(user):
    return "sso" if user.sso else "password" if is_bcrypt(user.password_hash) else "reset"


# What only one person did or thinks. A public magic shelf shows everybody the books that these pick
# for its owner; the other apps ask them about whoever looks at it.
PERSONAL = {"read_status"} | magic_shelf.PERSONAL_FIELDS


def _each_rule(rules):
    """The rules of a magic shelf and of the groups in it."""
    for rule in rules["rules"]:
        if "condition" in rule:
            yield from _each_rule(rule)
        else:
            yield rule


def _shelf_rules(rules):
    return [rule for rule in _each_rule(rules) if rule["id"] == "shelf"]


def _with_shelves(rules, moved):
    """A reader names a shelf by its id in the other app. The rules with the ids that the shelves
    have here, or None if one of them didn't come over."""
    rules = copy.deepcopy(rules)
    for rule in _shelf_rules(rules):
        if rule["value"] not in moved:
            return None
        rule["value"] = moved[rule["value"]]
    return rules


def _left_out(source):
    total = Counter()
    for row in source.left_out:
        total[row.what] += row.count
    return dict(total)


def _left_shelves(source):
    """The magic shelves that stay behind: name, whose, and the field of the rule that stopped each."""
    names = {user.id: user.name for user in source.users}
    return [{"name": row.name, "person": names.get(row.user), "rule": row.rule}
            for row in source.left_out if row.name][:SHOWN]


def _with_our_languages(rules):
    """Rules name a language as the other app does ("en"); calibre stores "eng"."""
    if "condition" in rules:
        return {**rules, "rules": [_with_our_languages(rule) for rule in rules["rules"]]}
    if rules["id"] != "language" or not rules["value"]:
        return rules
    value = rules["value"]
    ours = [canonicalize_lang(v) or v for v in (value if isinstance(value, list) else [value])]
    return {**rules, "value": ours if isinstance(value, list) else ours[0]}


def preview(source, folder):
    """What run() would do with this folder. Reads only."""
    check_library()
    if not os.path.isdir(folder):
        raise ImportProblem("There is no folder {} on this server.".format(folder), "no_folder")
    plan = _Plan(source, folder)
    new = plan.new_books()
    size = sum(os.path.getsize(path) for b in new for __, path, __ in plan.files[b.id])
    lost = {b.id for b in source.books if b.id not in plan.files and b.id not in plan.known}
    return {
        "folder": folder, "books": len(source.books), "new": len(new), "known": len(plan.known),
        "missing": len(lost), "missing_files": [path for b, path in plan.missing if b.id in lost][:20],
        "spare_files": sum(plan.spare.values()),
        "covers": sum(1 for b in new if b.cover), "covers_found": sum(1 for b in new if plan.at.cover(b)),
        "bytes": size, "free": shutil.disk_usage(config.get_book_path()).free,
        "libraries": [library.name for library in source.libraries] if needs_libraries(source) else [],
    }


# -- run ---------------------------------------------------------------------------------------

class _Run:
    def __init__(self, source, folder, choices, by_user, progress, stopped):
        self.source, self.folder, self.choices, self.by_user = source, folder, choices, by_user
        self.app = APP_NAMES.get(source.app, source.app)
        self.progress, self.stopped = progress, stopped
        self.counts, self.problems, self.accounts = Counter(), [], []
        self.book_ids = {}      # their book id: ours
        self.users = {}         # their user id: our account
        self.libraries = {}     # their library id: our shared library's id
        self.formats = {}       # our book id: its formats

    def problem(self, what, about, detail=""):
        self.counts["problems"] += 1
        if len(self.problems) < SHOWN:
            self.problems.append({"what": what, "about": about, "detail": str(detail)})

    def report(self):
        return {**{k: v for k, v in self.counts.items() if v}, "accounts": self.accounts, "listed": self.problems,
                "left_out": _left_out(self.source), "left_shelves": _left_shelves(self.source)}

    def step(self, share, done, total):
        """Say how far it is: ``share`` is the part of the whole (from, to) this loop makes up."""
        if self.stopped():
            raise Cancelled
        self.progress(share[0] + (share[1] - share[0]) * done / max(total, 1))

    def go(self):
        check_library()
        self.make_libraries()
        self.move_books()
        self.make_accounts()
        self.fill_shelves()
        self.fill_reading()
        self.fill_highlights()
        self.fill_bookmarks()
        self.fill_reviews()
        self.fill_sessions()
        self.set_goals()

    # -- libraries and books --

    def make_libraries(self):
        a_child = any(self.choices.get(user.id, {}).get("child") and not user.admin for user in self.source.users)
        if not needs_libraries(self.source) and not a_child:     # a child sees only the libraries it is given
            return
        for library in self.source.libraries:
            name = " ".join("".join(" " if c in '<>:"|?*/\\' else c for c in library.name).split()).strip(". ")
            for name in (name or self.app, "{} ({})".format(name or self.app, self.app)):
                known = next((x for x in libraries.shared()
                              if libraries.folder_key(x.name) == libraries.folder_key(name)), None)
                if known or not libraries.folder_problem(name):
                    break
            else:
                self.problem("library", library.name)
                continue
            if known is None:
                known = ub.Library(name=name, icon="")
                ub.session.add(known)
                ub.session.commit()
                libraries.make_folders(known, originals=False)
                self.counts["libraries"] += 1
            self.libraries[library.id] = known.id

    def _place(self, book, existing):
        """Its shared library, and for a new book the own library of everybody here, as for a
        loose file: that way nothing somebody took out of a library comes back."""
        own = []
        if existing:
            pass
        elif libraries.settings().loose_to_all:
            adults = libraries._adults(ub.session.connection())
            own = [i for (i,) in ub.session.query(ub.Library.id).filter(ub.Library.owner_id.in_(adults))]
        elif self.by_user:
            own = [i for (i,) in ub.session.query(ub.Library.id).filter(ub.Library.owner_id == self.by_user)]
        shared = [self.libraries[book.library]] if book.library in self.libraries else []
        return libraries.library_books.Place(tuple(shared + own), (), self.by_user, libraries.library_books.LOOSE)

    def _file_in_libraries(self, books, existing):
        entries = [{"book_id": self.book_ids[b.id], "existing": existing, "place": self._place(b, existing)} for b in books]
        ub.session.commit()     # record() writes app.db on a connection of its own
        libraries.library_books.record(ub.app_DB_path, libraries._metadata_db(), entries)

    def move_books(self):
        plan = _Plan(self.source, self.folder, lambda share: self.step((0, 0.05), share, 1))
        self.book_ids = dict(plan.known)
        for book, path in plan.missing:
            if book.id not in plan.known:
                self.problem("no_file", book.title, path)
        for book in self.source.books:
            if plan.spare[book.id]:
                self.counts["spare_files"] += plan.spare[book.id]
                self.problem("spare_files", book.title, plan.spare[book.id])
        self.counts["books_known"] = len(plan.known)
        self.counts["books_missing"] = sum(1 for b in self.source.books
                                           if b.id not in plan.files and b.id not in plan.known)
        new = plan.new_books()
        for start in range(0, len(new), BATCH):
            self.step((0.05, 0.75), start, len(new))
            self._add(plan, new[start:start + BATCH])
        known = [b for b in self.source.books if b.id in plan.known]
        for start in range(0, len(known), BATCH):
            self.step((0.05, 0.75), len(new) + start, len(new) + len(known))
            some = known[start:start + BATCH]
            self._add_formats(plan, some)
            if self.libraries:
                self._file_in_libraries(some, existing=True)
        if new or known:
            self._after_books()

    def _add(self, plan, books):
        with tempfile.TemporaryDirectory(prefix="cwa-move-") as work:
            items = []
            for n, book in enumerate(books):
                __, path, fmt = plan.files[book.id][0]
                cover = plan.at.cover(book) or self._cover_inside(plan.files[book.id], os.path.join(work, str(n)))
                items.append({**_item(self.source, book, path, fmt), "cover_path": cover})
            results = _patiently(_writer().add_books, items, automerge="new_record")
        added = []
        for book, item, result in zip(books, items, results):
            if result.get("book_id") is None:
                self.problem("failed", book.title, result.get("error"))
                self.counts["books_failed"] += 1
                continue
            self.book_ids[book.id] = result["book_id"]
            self.counts["books_added"] += 1
            self.counts["books_without_cover"] += not item["cover_path"]
            added.append(book)
        self._file_in_libraries(added, existing=False)
        self._add_formats(plan, added)
        self._unicode_folders(added)

    @staticmethod
    def _cover_inside(files, work):
        """The cover from the book file, for a book whose picture isn't in the folder. The
        reading code writes next to the file, so it gets a link in a folder of its own."""
        from .. import uploader
        for __, path, fmt in files:
            if fmt not in _COVER_FORMATS:
                continue
            os.makedirs(work, exist_ok=True)
            if fmt == "EPUB":
                try:
                    found = opf_fast.parse_epub(path, cover_dir=work)["cover_path"]
                except opf_fast.OpfError:
                    found = None
                if found:
                    return found
            link = os.path.join(work, "book." + fmt.lower())
            try:
                os.symlink(path, link)
                found = uploader.process(link, "book", "." + fmt.lower(), config.config_rarfile_location).cover
            except Exception as ex:     # a picture is not worth a book
                log.debug("Move: no cover from %s: %s", path, ex)
                continue
            if found and os.path.isfile(found):
                return found
        return None

    def _add_formats(self, plan, books):
        """The other formats of these books, and every checksum KOReader may know them by."""
        items, owners = [], []
        for book in books:
            for n, (__, path, fmt) in enumerate(plan.files.get(book.id, ())):
                if n or book.id in plan.known:
                    items.append({"book_id": self.book_ids[book.id], "path": path, "fmt": fmt})
                    owners.append(book)
        for book, item, result in zip(owners, items, _patiently(_writer().add_formats, items) if items else ()):
            if result.get("error"):
                self.problem("failed", "{} ({})".format(book.title, item["fmt"]), result["error"])
            elif not result.get("duplicate"):
                self.counts["formats_added"] += 1
        for book in books:
            for file, path, fmt in plan.files.get(book.id, ()):
                for checksum in reversed(list(dict.fromkeys([calculate_koreader_partial_md5(path), *file.checksums]))):
                    if checksum:
                        store_checksum(self.book_ids[book.id], fmt, checksum)

    def _unicode_folders(self, books):
        """calibre names folders in ASCII; CWA uses the real letters unless told otherwise."""
        if config.config_unicode_filename:
            return
        for book in books:
            author = book.authors[0] if book.authors else ""
            if book.title.isascii() and author.isascii():
                continue
            try:
                calibre_db.session.rollback()   # see what the writer just wrote
                here = calibre_db.get_book(self.book_ids[book.id])
                error = helper.update_dir_structure(here.id, config.get_book_path(),
                                                    here.authors[0].name.replace("|", ","))
                if error:
                    raise OSError(error)
                calibre_db.session.commit()
            except Exception as ex:     # the ASCII folder works too
                calibre_db.session.rollback()
                log.warning("Move: the folder of '%s' keeps its ASCII name: %s", book.title, ex)

    def _after_books(self):
        from ..duplicate_index import mark_duplicate_index_pending
        calibre_db.session.rollback()
        try:
            mark_duplicate_index_pending("books moved from {}".format(self.app))
        except Exception as ex:
            log.warning("Move: could not mark the duplicate list as out of date: %s", ex)
        ub.session.query(ub.MagicShelfCache).delete(synchronize_session=False)
        ub.session.commit()

    # -- accounts --

    def make_accounts(self):
        self.step((0.75, 0.77), 0, 1)
        for user in self.source.users:
            choice = self.choices.get(user.id, {})
            account = choice.get("account", SKIP)
            if account == SKIP:
                self.counts["accounts_skipped"] += 1
                continue
            try:
                here, created = self._account(user, account, choice.get("child", user.libraries is not None))
            except Exception as ex:
                ub.session.rollback()
                log.error("Move: account '%s': %s", user.name, ex)
                self.problem("account", user.name, ex)
                continue
            self.users[user.id] = here
            self.counts["accounts_added"] += created
            self.accounts.append({
                "name": user.name, "account": here.name, "created": created, "child": bool(here.is_child),
                "sign_in": _sign_in(user) if created else "own", "koreader": self._koreader(user, here)})
        if any(a["created"] for a in self.accounts):
            libraries.start()   # the folders of their own libraries

    def _account(self, user, account, child):
        if account != NEW:
            here = ub.session.get(ub.User, int(account))
            if here is None or here.role_anonymous():
                raise ValueError("there is no account {}".format(account))
            if user.ereader_mail and not here.kindle_mail:
                here.kindle_mail = self._mail(user)
                ub.session.commit()
            return here, False
        # Started earlier and stopped, or moved before: the account is there by now.
        known = ub.session.query(ub.User).filter(func.lower(ub.User.name) == user.name.strip().lower()).first()
        if known is not None:
            return known, False
        here = ub.User()
        here.name = user.name.strip()
        here.email = self._email(user)
        here.password = user.password_hash if is_bcrypt(user.password_hash) else \
            generate_password_hash(secrets.token_urlsafe(32))
        here.role = constants.ADMIN_USER_ROLES if user.admin else constants.ROLE_VIEWER | constants.ROLE_PASSWD | (
            user.download * constants.ROLE_DOWNLOAD | user.upload * constants.ROLE_UPLOAD | user.edit * constants.ROLE_EDIT)
        here.sidebar_view = config.config_default_show
        here.locale = config.config_default_locale
        here.default_language = config.config_default_language
        here.allowed_tags = ",".join(user.allowed_tags)
        here.denied_tags = ",".join(user.denied_tags)
        here.allowed_column_value = config.config_allowed_column_value
        here.denied_column_value = config.config_denied_column_value
        here.kindle_mail = self._mail(user)
        # Their Kobo got the books of these shelves, not the whole library.
        here.kobo_only_shelves_sync = int(
            any(s.kobo_sync and s.books and s.user == user.id for s in self.source.shelves)
            or any(s.kobo_sync and s.user == user.id for s in self.source.magic_shelves))
        here.theme = 1
        # Only a child's account sees a part of the books; an adult can switch to all of them.
        here.is_child = child and not user.admin
        ub.session.add(here)
        ub.session.flush()
        if here.is_child:
            libraries.set_access(here, [
                here for there, here in self.libraries.items() if user.libraries is None or there in user.libraries])
        ub.session.commit()
        return here, True

    @staticmethod
    def _email(user):
        """Unique in CWA, and needed: without a usable one the account gets a placeholder."""
        from ..usermanagement import _auto_create_email
        try:
            if user.email:
                return helper.check_email(user.email)
        except Exception as ex:
            log.info("Move: '%s' gets no e-mail address: %s", user.name, ex)
        return _auto_create_email(user.name.strip())

    def _mail(self, user):
        try:
            return helper.valid_email(user.ereader_mail) if user.ereader_mail else ""
        except Exception as ex:
            self.problem("ereader_mail", user.name, ex)
            return ""

    def _koreader(self, user, here):
        """Lets KOReader sign in with the password it has. True when it can now."""
        from ..progress_syncing import sync_password
        from ..progress_syncing.models import KOSyncAppPassword
        if not user.kosync_md5 or not sync_password._MD5.fullmatch(user.kosync_md5):
            return False
        sync_password._ensure_table()
        key = sync_password._stored_form(user.kosync_md5)
        known = ub.session.query(KOSyncAppPassword).filter(KOSyncAppPassword.key_hash == key).first()
        if known is not None:
            if known.user_id != here.id:    # two people with one password
                self.problem("koreader", user.name)
            return known.user_id == here.id
        ub.session.add(KOSyncAppPassword(user_id=here.id, name="KOReader ({})".format(self.app), key_hash=key,
                                         created=datetime.now(timezone.utc)))
        ub.session.commit()
        return True

    # -- shelves --

    def fill_shelves(self):
        self.step((0.77, 0.8), 0, 1)
        named = {rule["value"] for shelf in self.source.magic_shelves for rule in _shelf_rules(shelf.rules)}
        moved, private = {}, set()   # the id of a shelf in the other app: its id here
        for shelf in self.source.shelves:
            here = self.users.get(shelf.user)
            books = [self.book_ids[b] for b in shelf.books if b in self.book_ids]
            if here is None or not (books or shelf.id in named):
                continue
            public = shelf.public and not here.is_child
            name = self._free_name(shelf.name, here) if public else shelf.name
            known = ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == here.id, ub.Shelf.name == name).first()
            if known is None:
                known = ub.Shelf(name=name, user_id=here.id, is_public=int(public), kobo_sync=shelf.kobo_sync)
                ub.session.add(known)
                ub.session.flush()
                self.counts["shelves"] += 1
            moved[shelf.id] = known.id
            if not known.is_public:
                private.add(known.id)
            on = {b for (b,) in ub.session.query(ub.BookShelf.book_id).filter(ub.BookShelf.shelf == known.id)}
            last = ub.session.query(func.max(ub.BookShelf.order)).filter(ub.BookShelf.shelf == known.id).scalar() or 0
            for book_id in dict.fromkeys(books):
                if book_id not in on:
                    last += 1
                    known.books.append(ub.BookShelf(shelf=known.id, book_id=book_id, order=last))
            ub.session.commit()
        for shelf in self.source.magic_shelves:
            here = self.users.get(shelf.user)
            rules = _with_shelves(shelf.rules, moved)
            if here is None or rules is None or not magic_shelf.well_formed(rules) or ub.session.query(ub.MagicShelf.id).filter(
                    ub.MagicShelf.user_id == here.id, ub.MagicShelf.name == shelf.name).first():
                continue
            public = shelf.public and not here.is_child and not any(
                rule["id"] in PERSONAL or rule["id"] == "shelf" and rule["value"] in private for rule in _each_rule(rules))
            if shelf.kobo_sync and not config.config_kobo_sync_magic_shelves and not ub.session.query(
                    ub.MagicShelf.id).filter(ub.MagicShelf.kobo_sync).first():
                # Off by default for everybody. Nobody here has marked one, so it changes no one else's Kobo.
                config.config_kobo_sync_magic_shelves = True
                config.save()
            ub.session.add(ub.MagicShelf(name=shelf.name, user_id=here.id, icon="🪄", rules=_with_our_languages(rules),
                                         is_public=int(public), kobo_sync=shelf.kobo_sync))
            ub.session.commit()
            self.counts["magic_shelves"] += 1

    @staticmethod
    def _free_name(name, here):
        """Public shelves of two people can't share a name."""
        taken = ub.session.query(ub.Shelf.id).filter(ub.Shelf.name == name, ub.Shelf.is_public == 1,
                                                     ub.Shelf.user_id != here.id).first()
        return "{} ({})".format(name, here.name) if taken else name

    # -- reading --

    def _formats(self, book_id):
        if book_id not in self.formats:
            book = calibre_db.get_book(book_id)
            self.formats[book_id] = {d.format.upper() for d in book.data} if book else set()
        return self.formats[book_id]

    def fill_reading(self):
        """Places and read marks, for books their reader has neither of here."""
        calibre_db.session.rollback()
        formats = {f.id: f.fmt for b in self.source.books for f in b.files}
        todo = defaultdict(lambda: ([], []))
        for n, kind in enumerate((self.source.places, self.source.statuses)):
            for row in kind:
                if row.user in self.users and row.book in self.book_ids:
                    todo[row.user, row.book][n].append(row)
        for n, ((user, book), (places, statuses)) in enumerate(todo.items()):
            if n % 20 == 0:
                self.step((0.8, 0.97), n, len(todo))
            here, book_id = self.users[user], self.book_ids[book]
            known = ub.session.query(ub.ReadBook).filter(ub.ReadBook.user_id == here.id,
                                                         ub.ReadBook.book_id == book_id).first()
            if (known is not None and known.read_status) or ub.session.query(ub.Bookmark.id).filter(
                    ub.Bookmark.user_id == here.id, ub.Bookmark.book_id == book_id).first():
                continue
            try:
                for place in sorted(places, key=lambda p: p.changed.timestamp() if p.changed else 0):
                    self._save_place(here, book_id, formats[place.file], place)
                for status in statuses:
                    self._save_status(here, book_id, status)
            except Exception as ex:
                ub.session.rollback()
                calibre_db.session.rollback()
                log.error("Move: reading data of book %s for '%s': %s", book_id, here.name, ex)
                self.problem("reading", next(b.title for b in self.source.books if b.id == book), ex)

    def _bookmark(self, book_id, fmt, place):
        """The place as the web reader keeps it, or None when only the percentage is known."""
        if fmt in _AUDIO:
            return "time:{:g}".format(round(place.seconds, 1)) if place.seconds else None
        if place.page:
            return "page:{}".format(place.page) if fmt in _PAGED else \
                "epubcfi(/6/{}!)".format(2 * place.page) if fmt in _COMICS else None
        if place.cfi:
            return place.cfi
        if place.xpointer and fmt == "EPUB":
            from ..progress_syncing.positions import xpointer_to_cfi
            from ..progress_syncing.web_reader import library_epub_path
            path = library_epub_path(book_id)
            return xpointer_to_cfi(path, place.xpointer) if path else None
        if place.kobo and fmt == "EPUB":
            from ..progress_syncing.positions import kobo_to_position
            from ..progress_syncing.web_reader import library_epub_path
            path = library_epub_path(book_id)
            # Without the KEPUB that the Kobo read, the start of the paragraph that far into the chapter.
            found = kobo_to_position(path, None, place.kobo[0], None, place.kobo[1]) if path else None
            return found and found["cfi"]
        return None

    def _highlight_cfi(self, book_id, fmt, mark):
        """Where the highlight is, worked out from KOReader's positions if it has no CFI yet."""
        if mark.cfi or not mark.xpointers:
            return mark.cfi
        from ..progress_syncing.positions import xpointers_to_cfi_range
        from ..progress_syncing.web_reader import library_epub_path
        path = library_epub_path(book_id) if fmt == "EPUB" else None
        return xpointers_to_cfi_range(path, *mark.xpointers) if path else None

    def _save_place(self, here, book_id, fmt, place):
        """Through the web reader's own way of saving, which tells KOReader and the Kobo too;
        then dated back to when it was read."""
        from ..progress_syncing.protocols.kosync import update_book_read_status
        from ..progress_syncing.web_reader import WEB_DEVICE_ID, _kosync_row, locate_for_kobo, save_position
        from ..progress_syncing.settings import is_koreader_sync_enabled
        if not fmt:     # a folder of audio files
            fmt = next((f for f in self._formats(book_id) if f in _AUDIO), "")
        mark = self._bookmark(book_id, fmt, place)
        if fmt not in self._formats(book_id):
            mark = None
        if mark:
            save_position(here, book_id, fmt, mark, place.fraction, device=self.app, sync_hardcover=False)
        elif place.fraction:
            update_book_read_status(here, book_id, round(place.fraction * 100, 2))
            ub.session.commit()
        else:
            return
        self.counts["places"] += 1
        if place.changed is None:
            return
        when = place.changed.astimezone(timezone.utc)
        for row in ub.session.query(ub.Bookmark).filter(ub.Bookmark.user_id == here.id,
                                                        ub.Bookmark.book_id == book_id, ub.Bookmark.format == fmt):
            row.last_modified = when
        read = ub.session.query(ub.ReadBook).filter(ub.ReadBook.user_id == here.id,
                                                    ub.ReadBook.book_id == book_id).first()
        if read is not None:
            read.last_modified = when
            if read.last_time_started_reading:
                read.last_time_started_reading = when
            if read.kobo_reading_state and read.kobo_reading_state.current_bookmark:
                read.kobo_reading_state.current_bookmark.last_modified = when
                if here.kobo_only_shelves_sync:     # reads on a Kobo, which will ask for all places at once
                    locate_for_kobo(here.id, book_id, read.kobo_reading_state.current_bookmark)
        if is_koreader_sync_enabled():
            row = _kosync_row(here.id, book_id)
            if row is not None and row.device_id == WEB_DEVICE_ID:
                row.timestamp = when
        ub.session.commit()

    def _save_status(self, here, book_id, status):
        finished = status.status == "finished"
        when = (status.finished if finished else None) or status.changed or datetime.now(timezone.utc)
        when = when.astimezone(timezone.utc).replace(tzinfo=None)
        read = ub.session.query(ub.ReadBook).filter(ub.ReadBook.user_id == here.id,
                                                    ub.ReadBook.book_id == book_id).first()
        if read is None:
            read = ub.ReadBook(user_id=here.id, book_id=book_id)
            read.kobo_reading_state = ub.kobo_state_for(here.id, book_id)
            ub.session.add(read)
        elif read.read_status == ub.ReadBook.STATUS_FINISHED and not finished:
            read.read_status = ub.ReadBook.STATUS_UNREAD    # at the last page, but being read again
        if finished:
            read.read_status = ub.ReadBook.STATUS_FINISHED
        elif not read.read_status:
            read.read_status = ub.ReadBook.STATUS_IN_PROGRESS
            read.last_time_started_reading = read.last_time_started_reading or when
        read.times_started_reading = max(read.times_started_reading or 0, 1)
        # For a finished book the day it was finished: the recap goes by it.
        read.last_modified = when if finished else max(read.last_modified or when, when)
        flag_modified(read, "last_modified")    # or the column's onupdate makes it now
        ub.session.commit()
        if finished:
            helper.mirror_read_status_to_column(book_id, True)
        self.counts["read"] += finished
        self.counts["reading"] += not finished

    def fill_highlights(self):
        from ..progress_syncing.highlights import cfi_format
        from ..progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
        ensure_reader_annotation_table(ub.session.get_bind())
        formats = {f.id: f.fmt for b in self.source.books for f in b.files}
        have = defaultdict(set)
        for user_id in {u.id for u in self.users.values()}:
            have[user_id] = {(b, _plain(cfi or other)) for b, cfi, other in ub.session.query(
                ReaderAnnotation.book_id, ReaderAnnotation.cfi, ReaderAnnotation.format_cfi).filter(
                ReaderAnnotation.user_id == user_id)}
        for n, mark in enumerate(self.source.highlights):
            if n % 200 == 0:
                ub.session.commit()
                self.step((0.97, 0.99), n, len(self.source.highlights))
            here, book_id = self.users.get(mark.user), self.book_ids.get(mark.book)
            if here is None or book_id is None:
                continue
            fmt = formats.get(mark.file) or cfi_format(self._formats(book_id))
            cfi = self._highlight_cfi(book_id, fmt, mark)
            if not cfi or fmt not in self._formats(book_id):
                self.problem("highlight", mark.text[:80])
                continue
            if (book_id, _plain(cfi)) in have[here.id]:
                continue
            have[here.id].add((book_id, _plain(cfi)))
            # Other apps take a CFI for one in the EPUB; for any other file it is kept apart.
            main = fmt == cfi_format(self._formats(book_id))
            when = (mark.created or datetime.now(timezone.utc)).astimezone(timezone.utc)
            seed = "\n".join((self.source.app, mark.user, mark.book, cfi, when.isoformat()))
            ub.session.add(ReaderAnnotation(
                user_id=here.id, book_id=book_id, kind="highlight", cfi=cfi if main else "",
                format="" if main else fmt, format_cfi=None if main else cfi, text=mark.text or "",
                note=mark.note or "", color=mark.color, style="highlight", chapter=mark.chapter or "",
                device=self.app, client_id="move-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32],
                created=when, updated=datetime.now(timezone.utc)))
            self.counts["highlights"] += 1
        ub.session.commit()

    def fill_bookmarks(self):
        """Reading apps sync them (Readest); the web reader keeps its own place."""
        from ..progress_syncing.highlights import cfi_format
        from ..progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
        ensure_reader_annotation_table(ub.session.get_bind())
        formats = {f.id: f.fmt for b in self.source.books for f in b.files}
        have = {(u, b, _plain(cfi or other)) for u, b, cfi, other in ub.session.query(
            ReaderAnnotation.user_id, ReaderAnnotation.book_id, ReaderAnnotation.cfi, ReaderAnnotation.format_cfi).filter(
            ReaderAnnotation.kind == "bookmark", ReaderAnnotation.user_id.in_({u.id for u in self.users.values()}))}
        for mark in self.source.bookmarks:
            here, book_id = self.users.get(mark.user), self.book_ids.get(mark.book)
            if here is None or book_id is None:
                continue
            fmt = formats.get(mark.file) or cfi_format(self._formats(book_id))
            cfi = mark.cfi
            if not cfi or fmt not in self._formats(book_id):
                self.problem("bookmark", mark.title or next(b.title for b in self.source.books if b.id == mark.book))
                continue
            if (here.id, book_id, _plain(cfi)) in have:
                continue
            have.add((here.id, book_id, _plain(cfi)))
            main = fmt == cfi_format(self._formats(book_id))
            when = (mark.created or datetime.now(timezone.utc)).astimezone(timezone.utc)
            seed = "\n".join((self.source.app, "bookmark", mark.user, mark.book, cfi))
            ub.session.add(ReaderAnnotation(
                user_id=here.id, book_id=book_id, kind="bookmark", cfi=cfi if main else "",
                format="" if main else fmt, format_cfi=None if main else cfi, text=mark.title or "",
                note=mark.note or "", device=self.app,
                client_id="move-" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:32],
                created=when, updated=datetime.now(timezone.utc)))
            self.counts["bookmarks"] += 1
        ub.session.commit()

    def fill_sessions(self):
        """Reading time, for My reading. A person can have many thousands of sittings, so they go
        in together and not through sessions.record()."""
        from ..progress_syncing import sessions
        from ..progress_syncing.models import ReadingSession
        sessions.ensure_table()
        mine = defaultdict(list)
        for row in self.source.sessions:
            if row.user in self.users:
                mine[self.users[row.user].id].append(row)
        for user_id, rows in mine.items():
            known, koreader = {}, defaultdict(list)
            for s in ub.session.query(ReadingSession).filter(ReadingSession.user_id == user_id):
                known[s.source, s.key] = s
                if s.source == "koreader" and s.book_id and sessions.from_device(s.key):
                    koreader[s.book_id].append((s.started, s.ended))
            new, kobo = [], Counter()
            for row in rows:
                key, book_id = row.key[:sessions.MAX_KEY], self.book_ids.get(row.book)
                start, end = (t.astimezone(timezone.utc).replace(tzinfo=None, microsecond=0) for t in (row.started, row.ended))
                seconds = min(row.seconds, sessions.MAX_SECONDS)
                if seconds < sessions.MIN_SECONDS or start.year < 2010 or end > sessions.utcnow() + timedelta(days=1):
                    continue
                if (row.source, key) in known:
                    there = known[row.source, key]
                    if there is not None and there.book_id is None and book_id:
                        there.book_id = book_id     # the book has come since
                    continue
                # KOReader's own history is here already and holds this sitting.
                if any(start < e and s < end for s, e in koreader[book_id]):
                    continue
                known[row.source, key] = None
                if row.source == "kobo" and book_id:
                    kobo[book_id] += seconds
                new.append({"user_id": user_id, "book_id": book_id, "source": row.source, "key": key, "started": start,
                            "ended": max(end, start + timedelta(seconds=seconds)), "seconds": seconds, "timed": row.timed,
                            "start_percent": sessions._percent(row.start_percent),
                            "end_percent": sessions._percent(row.end_percent)})
            ub.session.bulk_insert_mappings(ReadingSession, new)
            # The Kobo sends its total next, and only what is beyond these minutes is new.
            for book_id, seconds in kobo.items():
                statistics = self._kobo_statistics(user_id, book_id)
                statistics.spent_reading_minutes = max(statistics.spent_reading_minutes or 0, seconds // 60)
            ub.session.commit()
            self.counts["sessions"] += len(new)

    @staticmethod
    def _kobo_statistics(user_id, book_id):
        """Made if need be, also for a book with no place or status: the Kobo's first total would
        count in full otherwise."""
        read = ub.session.query(ub.ReadBook).filter(ub.ReadBook.user_id == user_id, ub.ReadBook.book_id == book_id).first()
        if read is None:
            read = ub.ReadBook(user_id=user_id, book_id=book_id)
            ub.session.add(read)
        if read.kobo_reading_state is None:
            read.kobo_reading_state = ub.kobo_state_for(user_id, book_id)
        if read.kobo_reading_state.statistics is None:
            read.kobo_reading_state.statistics = ub.KoboStatistics()
        return read.kobo_reading_state.statistics

    def set_goals(self):
        for user in self.source.users:
            here = self.users.get(user.id)
            if here is not None and user.goal and not here.get_view_property("reading", "goal"):
                here.set_view_property("reading", "goal", min(max(int(user.goal), 1), 1000))
                self.counts["goals"] += 1

    def fill_reviews(self):
        """Ratings and reviews, private as they were. What somebody has written here wins."""
        self.step((0.99, 1), 0, 1)
        uuids = {}
        if self.source.reviews:
            with closing(sqlite3.connect("file:{}?mode=ro".format(libraries._metadata_db()), uri=True, timeout=30)) as con:
                uuids = dict(con.execute("SELECT id, uuid FROM books"))
        have = {(r.user_id, r.book_id) for r in ub.session.query(ub.ReaderReview.user_id, ub.ReaderReview.book_id)}
        for review in self.source.reviews:
            here, book_id = self.users.get(review.user), self.book_ids.get(review.book)
            text = (review.text or "").strip()
            if here is None or book_id not in uuids or (here.id, book_id) in have or not (review.rating or text):
                continue
            have.add((here.id, book_id))
            when = (review.changed or datetime.now(timezone.utc)).astimezone(timezone.utc)
            ub.session.add(ub.ReaderReview(user_id=here.id, book_id=book_id, book_uuid=uuids[book_id],
                                           rating=review.rating, text=text, shared=False, updated=when))
            self.counts["ratings"] += bool(review.rating)
            self.counts["reviews"] += bool(text)
        ub.session.commit()


def run(source, folder, choices, by_user=None, progress=lambda share: None, stopped=lambda: False):
    """Move everything in. ``choices``: {their user id: {"account": "new", "skip" or the id of
    an account here, "child": whether a new one is a child's, which sees only the libraries it saw there}}.
    Returns (report, None), or the report so far and what ended it."""
    job = _Run(source, folder, choices, by_user, progress, stopped)
    try:
        job.go()
        return job.report(), None
    except Exception as ex:
        ub.session.rollback()
        if not isinstance(ex, Cancelled):
            log.exception(ex)
        return job.report(), ex
