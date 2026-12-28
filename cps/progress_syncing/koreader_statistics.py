# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""KOReader's reading statistics, read from the statistics.sqlite3 its own cloud sync uploads.

KOReader writes down every page turned: book, page, start time, seconds. Its Statistics
plugin can sync that database with a WebDAV folder; protocols/statistics_dav.py is one.

Each sync password (one device) has its own file. KOReader merges the file it downloads into
its own database and deletes books that are missing there, so two devices sharing a file can
lose each other's books (koreader issue 16299). Here a device only ever gets back what it sent,
and the devices are put together in ``reading_session``, where an upload never removes reading.
"""

import os
import shutil
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional

from .. import constants, logger, ub
from .models import ReadingSession
from .sessions import MAX_SECONDS, MIN_SECONDS, ensure_table, from_device

log = logger.create()

FILE_NAME = "statistics.sqlite3"
MAX_BYTES = 128 * 1024 * 1024
GAP = 30 * 60  # seconds without a page turn that end a sitting
_READ_FOR = 20  # seconds a file may take to read, so a broken one can't hold a web worker
_EARLIEST = 1262304000  # 2010: a device without a clock starts in 1970


class NotStatistics(Exception):
    """The file is not a KOReader statistics database."""


def folder(user_id: int) -> str:
    return os.path.join(constants.CONFIG_DIR, "koreader_statistics", str(int(user_id)))


def file_path(user_id: int, password_id: Optional[int]) -> str:
    """The file of one device: the sync password it signs in with, or the account password."""
    return os.path.join(folder(user_id), "{}.sqlite3".format("account" if password_id is None else int(password_id)))


def forget_user(user_id: int) -> None:
    shutil.rmtree(folder(user_id), ignore_errors=True)


def forget_device(user_id: int, password_id: int) -> None:
    try:
        os.remove(file_path(user_id, password_id))
    except FileNotFoundError:
        pass
    except OSError as e:
        log.warning("Could not remove KOReader statistics: %s", e)


def read_file(path: str) -> List[dict]:
    """``[{"md5", "title", "authors", "pages": [(page, start, seconds, total pages), ...]}]``, pages by time."""
    try:
        # immutable: KOReader leaves the file marked as WAL, which can't be opened read-only otherwise.
        con = sqlite3.connect("file:{}?mode=ro&immutable=1".format(path.replace("%", "%25").replace("?", "%3f")
                                                                  .replace("#", "%23")), uri=True)
    except sqlite3.Error as e:
        raise NotStatistics(str(e)) from e
    try:
        stop_at = time.monotonic() + _READ_FOR
        con.set_progress_handler(lambda: time.monotonic() > stop_at, 100000)
        con.execute("PRAGMA trusted_schema = OFF")
        con.text_factory = lambda raw: raw.decode("utf-8", "replace")
        tables = {name for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not {"book", "page_stat_data"} <= tables:
            raise NotStatistics("no KOReader tables")
        books = {i: {"md5": str(md5 or "").lower(), "title": str(title or ""), "authors": str(authors or ""),
                     "pages": []}
                 for i, title, authors, md5 in con.execute("SELECT id, title, authors, md5 FROM book")}
        latest = time.time() + 86400
        for book, page, start, seconds, total in con.execute(
                "SELECT id_book, page, start_time, duration, total_pages FROM page_stat_data ORDER BY start_time"):
            if book in books and all(isinstance(v, int) for v in (page, start, seconds, total)) \
                    and _EARLIEST < start < latest and 0 < seconds <= MAX_SECONDS:
                books[book]["pages"].append((page, start, seconds, total))
        return [b for b in books.values() if b["pages"]]
    except (sqlite3.Error, MemoryError) as e:
        raise NotStatistics(str(e)) from e
    finally:
        con.close()


def sittings(pages) -> List[dict]:
    """Page turns grouped into sittings: a pause of GAP starts a new one."""
    found = []
    now = None
    for page, start, seconds, total in pages:
        percent = 100.0 * page / total if total > 0 else None
        if now is None or start - now["end"] > GAP:
            now = {"start": start, "end": start, "seconds": 0, "from": percent, "to": percent}
            found.append(now)
        now["seconds"] += seconds
        now["end"] = max(now["end"], start + seconds)
        now["to"] = percent if percent is not None else now["to"]
    for s in found:
        # Pages noted twice (both halves of a spread, a merge of two devices) can't add up to more than the clock.
        s["seconds"] = min(s["seconds"], s["end"] - s["start"], MAX_SECONDS)
    return [s for s in found if s["seconds"] >= MIN_SECONDS]


def _library_book(book: dict) -> Optional[int]:
    from .document_links import find_book
    from .protocols.kosync import get_book_by_checksum
    try:
        if len(book["md5"]) == 32:
            found = get_book_by_checksum(book["md5"], by_filename=False)
            if found and found[0]:
                return found[0]
        if book["title"]:
            match = find_book({"title": book["title"], "authors": book["authors"]})
            return match[0] if match else None
    except Exception as e:
        log.debug("Could not match a book of the KOReader statistics: %s", e)
    return None


def _utc(epoch: int) -> datetime:
    return datetime.fromtimestamp(epoch, timezone.utc).replace(tzinfo=None)


def import_file(user_id: int, path: str) -> Dict[str, int]:
    """Bring the user's KOReader sittings up to date from a statistics file. Commits.

    A sitting is known by its book's fingerprint and first second, whichever device sent it:
    a history copied to a second device doesn't count twice. Neither does one that also came
    over from another book server: KOReader's own record takes the place of a moved sitting."""
    ensure_table()
    books = read_file(path)
    known = defaultdict(dict)
    moved = defaultdict(list)
    for row in ub.session.query(ReadingSession).filter(ReadingSession.user_id == user_id,
                                                       ReadingSession.source == "koreader"):
        if from_device(row.key):
            name, __, start = row.key.rpartition(":")
            known[name][int(start)] = row
        elif row.book_id:
            moved[row.book_id].append(row)
    new = changed = 0
    try:
        for book in books:
            name = book["md5"] or "title-" + book["title"][:60].lower()
            rows = known[name]
            found = sittings(book["pages"])
            book_id = next((r.book_id for r in rows.values() if r.book_id), None) or _library_book(book)
            for row in rows.values():
                if row.book_id is None and book_id:
                    row.book_id = book_id  # added to the library since
            for s in found:
                start, end = _utc(s["start"]), _utc(s["end"])
                for row in [r for r in moved[book_id] if r.started < end and start < r.ended]:
                    moved[book_id].remove(row)
                    ub.session.delete(row)
                # Two sittings of an earlier upload that pages from elsewhere have joined.
                for start in [t for t in rows if s["start"] < t <= s["end"]]:
                    ub.session.delete(rows.pop(start))
                row = rows.get(s["start"])
                if row is None:
                    row = rows[s["start"]] = ReadingSession(
                        user_id=user_id, book_id=book_id, source="koreader", key="{}:{}".format(name, s["start"]),
                        started=_utc(s["start"]), seconds=0, timed=True, start_percent=s["from"])
                    ub.session.add(row)
                    new += 1
                elif row.seconds >= s["seconds"]:
                    continue
                else:
                    changed += 1
                row.seconds, row.ended, row.end_percent = s["seconds"], _utc(s["end"]), s["to"]
        ub.session.commit()
    except Exception:
        ub.session.rollback()
        raise
    return {"books": len(books), "new": new, "changed": changed}


def save_upload(user_id: int, password_id: Optional[int], temporary: str) -> Dict[str, int]:
    """Take in an uploaded file: read it, then keep it for the device's next sync."""
    result = import_file(user_id, temporary)
    os.replace(temporary, file_path(user_id, password_id))
    return result


def last_uploads(user_id: int) -> List[dict]:
    """``[{"password_id", "at"}]``, newest first."""
    found = []
    try:
        for entry in os.scandir(folder(user_id)):
            name, ext = os.path.splitext(entry.name)
            if ext == ".sqlite3" and (name == "account" or name.isdigit()):
                at = datetime.fromtimestamp(entry.stat().st_mtime, timezone.utc)
                found.append({"password_id": None if name == "account" else int(name), "at": at})
    except FileNotFoundError:
        return []
    return sorted(found, key=lambda f: f["at"], reverse=True)


