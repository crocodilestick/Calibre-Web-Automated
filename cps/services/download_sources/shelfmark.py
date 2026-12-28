# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Shelfmark (github.com/calibrain/shelfmark) as a download source.

Shelfmark's own JSON API, with its ``SHELFMARK_API_KEY`` in ``X-Api-Key``:

- search: ``GET /api/metadata/search?query=&content_type=&page=`` -> books from its metadata provider
- request: ``GET /api/releases?provider=&book_id=&content_type=`` lists releases of that book; CWA
  leaves out files that could be another book (Shelfmark also lists loose matches), picks one of the rest
  (one that is still available, preferred format, best availability) and queues it with ``POST /api/releases/download``
- status: ``GET /api/status`` -> tasks grouped by state, keyed by the release's ``source_id``
- cancel: ``DELETE /api/download/<source_id>/cancel``; 404 when the task isn't running any more

Shelfmark writes finished files into its output folder. Point that at CWA's ingest folder; CWA
then finds the imported book by title and author (Shelfmark writes no import manifest).
"""

import hashlib
import html
import re
from urllib.parse import quote

from . import JsonHttp, SourceError
from .base import DownloadSource
from .. import wanted_match as match

# Preferred formats, best first. Anything else Shelfmark offers ranks after these.
EBOOK_FORMATS = ("epub", "kepub", "azw3", "mobi", "fb2", "pdf", "cbz", "cbr")
AUDIOBOOK_FORMATS = ("m4b", "m4a", "mp3", "zip")
CONTENT_TYPES = {"ebooks": "ebook", "audiobooks": "audiobook"}
# Shelfmark queue states -> Library API states (see REMOTE_STATES).
QUEUE_STATES = {
    "queued": "queued",
    "resolving": "queued",
    "locating": "queued",
    "downloading": "downloading",
    "complete": "delivered",
    "error": "failed",
    "cancelled": "failed",
}
PAGE_SIZE = 20
# Release searches run every enabled Shelfmark source and can take a while.
TIMEOUT = (5, 120)
# Shelfmark's words, in a running task's status message, for a file nobody offers right now.
_NOBODY_OFFERS = re.compile(r"\b0 (?:seed|peer)", re.IGNORECASE)
# Shelfmark says only "Cancelled", also when it gave up on a download by itself.
GAVE_UP = "Shelfmark stopped this download: it didn't move for too long, or somebody cancelled it in Shelfmark."
NOBODY_OFFERS = "Nobody offers this file right now. If that doesn't change, cancel it and choose another one."


def _text(value, limit):
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


def _name(value, limit):
    """A title as text. Some indexers send it with HTML codes, some of them coded twice or more."""
    text = _text(value, limit * 2)
    for __ in range(4):
        if not text or html.unescape(text) == text:
            break
        text = html.unescape(text)
    return _text(text, limit)


def release_format(release):
    """The release's format: its format field, else the first known format named in its title
    (Prowlarr releases carry none, only "... EPUB")."""
    fmt = (release.get("format") or "").lower().lstrip(".")
    if fmt:
        return fmt
    words = re.findall(r"[a-z0-9]+", (release.get("title") or "").lower())
    for word in reversed(words):
        if word in EBOOK_FORMATS or word in AUDIOBOOK_FORMATS:
            return word
    return ""


def remote_id_for(source_id):
    """What CWA stores for a release id. Some release ids are very long (well over the 128
    characters CWA keeps), so long ids are stored as their SHA-256."""
    source_id = str(source_id)
    if len(source_id) <= 128:
        return source_id
    return "sha256:" + hashlib.sha256(source_id.encode("utf-8")).hexdigest()


def _rank(release, formats):
    fmt = release_format(release)
    place = formats.index(fmt) if fmt in formats else len(formats)
    availability = release.get("seeders") if isinstance(release.get("seeders"), int) else 0
    # A file that nobody offers any more may never arrive, whatever its format.
    return (release.get("seeders") == 0, place, -availability)


def _usable(releases):
    return [r for r in releases if isinstance(r, dict) and r.get("source") and r.get("source_id")]


def _release_author(release):
    extra = release.get("extra") if isinstance(release.get("extra"), dict) else {}
    return _text(release.get("author"), 200) or _text(extra.get("author"), 200)


def _grade(wanted, release):
    if wanted is None:
        return match.FITS
    author = _release_author(release)
    return match.pick_grade(wanted, _name(release.get("title"), 500), [author] if author else [])


def pick_release(releases, kind="ebooks", wanted=None):
    """The release CWA queues for a book: still available, then the best format, then the best availability. With
    ``wanted`` (see wanted_match.pick_grade) only files whose name says they are that book."""
    formats = AUDIOBOOK_FORMATS if kind == "audiobooks" else EBOOK_FORMATS
    graded = []
    for release in _usable(releases):
        grade = _grade(wanted, release)
        if grade != match.NO:
            graded.append((-grade, _rank(release, formats), release))
    return min(graded, key=lambda g: g[:2])[2] if graded else None


def _file_names(title, fmt):
    """What Shelfmark may have called the finished file."""
    if not title:
        return []
    name = "{}.{}".format(title, fmt) if fmt else title
    safe = re.sub(r'[\\/:*?"<>|]', "_", name)
    return [safe] if safe == name.replace("/", "_") else [safe, name.replace("/", "_")]


def _wanted(item, book):
    """The requested book for pick_release: what the person saw, completed with Shelfmark's record.
    None without a title, because then there is nothing to compare a file with."""
    title = _name(item.get("title"), 500) or _name(book.get("title"), 500)
    if not title:
        return None
    authors = item.get("authors") or book.get("authors")
    return {"title": title, "authors": [a for a in authors if isinstance(a, str)] if isinstance(authors, list) else [],
            "subtitle": _name(book.get("subtitle"), 500), "series": _name(book.get("series_name"), 200),
            "series_index": book.get("series_position"), "language": None}


class ShelfmarkSource(DownloadSource):
    kind = "shelfmark"
    label = "Shelfmark"
    description = ("Searches Shelfmark and queues the best release it finds. Use the SHELFMARK_API_KEY "
                   "from Shelfmark's environment, and set Shelfmark's output folder to CWA's ingest folder.")
    url_hint = "http://shelfmark:8084"
    matches_by_title = True
    has_releases = True

    def __init__(self, settings):
        super().__init__(settings)
        self.http = JsonHttp(settings.get("url"), headers={"X-Api-Key": settings.get("key") or ""},
                             timeout=TIMEOUT, label=self.name)
        if not settings.get("key"):
            raise SourceError("not_configured", "{} has no API key".format(self.name))
        self._queue = None  # one /api/status answer per adapter, so a refresh of many requests asks once

    def test(self):
        # Shelfmark's docs: /api/status is the call that checks a key.
        self.http.call("GET", "/api/status")
        return {"reachable": True, "key_valid": True, "ready": True, "detail": None,
                "info": {"name": "Shelfmark", "version": None, "kinds": list(CONTENT_TYPES),
                         "scopes": ["both"], "options": [], "notice": None}}

    def search(self, query, kind="ebooks", page=1, scope="both"):
        data, __ = self.http.call("GET", "/api/metadata/search", params={
            "query": query, "content_type": CONTENT_TYPES.get(kind, "ebook"), "page": int(page),
            "limit": PAGE_SIZE})
        books = data.get("books") if isinstance(data.get("books"), list) else []
        items = [self._item(b, kind) for b in books if isinstance(b, dict)]
        found = data.get("total_found") if isinstance(data.get("total_found"), int) else None
        return {"items": [i for i in items if i], "found": found, "has_more": bool(data.get("has_more"))}

    @staticmethod
    def _item(book, kind):
        provider, provider_id = book.get("provider"), book.get("provider_id")
        if not isinstance(provider, str) or provider_id in (None, ""):
            return None
        series = None
        if _text(book.get("series_name"), 200):
            position = book.get("series_position")
            series = {"name": _text(book.get("series_name"), 200),
                      "index": "{:g}".format(position) if isinstance(position, (int, float)) else None}
        stats = []
        if isinstance(book.get("publish_year"), int):
            stats.append({"label": "Year", "value": str(book["publish_year"])})
        if _text(book.get("publisher"), 80):
            stats.append({"label": "Publisher", "value": _text(book.get("publisher"), 80)})
        badges = []
        if _text(book.get("provider_display_name"), 40):
            badges.append({"label": _text(book.get("provider_display_name"), 40), "tone": "muted"})
        return {
            "id": "{}:{}".format(provider, provider_id),
            "title": _name(book.get("title"), 500),
            "authors": book.get("authors") if isinstance(book.get("authors"), list) else [],
            "series": series,
            "isbn": book.get("isbn_13") or book.get("isbn_10"),
            "language": book.get("language"),
            "description": _text(book.get("description"), 1000),
            "kind": kind,
            "badges": badges,
            "stats": stats,
        }

    def _releases(self, item, kind):
        provider, __, book_id = (item.get("id") or "").partition(":")
        if not provider or not book_id:
            raise SourceError("invalid_value", "Not a Shelfmark book id", 400)
        params = {"provider": provider, "book_id": book_id, "content_type": CONTENT_TYPES.get(kind, "ebook")}
        if item.get("title"):
            params["title"] = item["title"]
        data, __ = self.http.call("GET", "/api/releases", params=params)
        return (data.get("releases") if isinstance(data.get("releases"), list) else [],
                data.get("book") if isinstance(data.get("book"), dict) else {})

    def releases(self, item, kind="ebooks"):
        formats = AUDIOBOOK_FORMATS if kind == "audiobooks" else EBOOK_FORMATS
        found, book = self._releases(item, kind)
        wanted = _wanted(item, book)
        out = []
        for release in sorted(_usable(found), key=lambda r: (-_grade(wanted, r), _rank(r, formats))):
            author = _release_author(release)
            out.append({"id": remote_id_for(release["source_id"]), "title": _name(release.get("title"), 500) or "",
                        "authors": [author] if author else [], "format": release_format(release),
                        "language": _text(release.get("language"), 40),
                        "size": _text(release.get("size"), 40),
                        "availability": release["seeders"] if isinstance(release.get("seeders"), int) else None, "raw": release})
        return out

    def request(self, item, client_ref, requested_by, kind="ebooks", release=None):
        if release is None:
            found, book = self._releases(item, kind)
            wanted = _wanted(item, book)
            release = pick_release(found, kind, wanted)
            if release is None and wanted and _usable(found):
                raise SourceError("pick_file", "None of the files Shelfmark found is clearly “{}”{}".format(
                    wanted["title"][:120], " by {}".format(wanted["authors"][0][:80]) if wanted["authors"] else ""), 409)
            if release and release.get("seeders") == 0:
                raise SourceError("pick_file", "The best file Shelfmark found has availability 0, so it may "
                                  "never arrive", 409)
        if release is None:
            raise SourceError("not_found", "Shelfmark found no release of this book", 404)
        self.http.call("POST", "/api/releases/download", release)
        fmt = release_format(release).upper()
        message = "Queued {}{}".format(_text(release.get("title"), 150) or "a release",
                                        " ({})".format(fmt) if fmt else "")
        return {"remote_id": remote_id_for(release["source_id"]), "duplicate": False, "message": message}

    def _task(self, remote_id):
        """(Shelfmark's state, its task id, the task) of a request, or None."""
        if not remote_id:
            return None
        if self._queue is None:
            self._queue, __ = self.http.call("GET", "/api/status", timeout=self.status_timeout)
        for state, tasks in self._queue.items():
            if not isinstance(tasks, dict):
                continue
            task_id = remote_id
            if task_id not in tasks and remote_id.startswith("sha256:"):
                task_id = next((t for t in tasks if remote_id_for(t) == remote_id), None)
            if isinstance(tasks.get(task_id), dict):
                return state, task_id, tasks[task_id]
        return None

    def status(self, client_ref, remote_id):
        found = self._task(remote_id)
        if found is None:
            return None
        state, __, task = found
        progress, message = task.get("progress"), _text(task.get("status_message"), 300)
        if state not in ("error", "cancelled"):
            message = NOBODY_OFFERS if state == "downloading" and _NOBODY_OFFERS.search(message or "") else None
        elif state == "cancelled" and (message or "Cancelled") == "Cancelled":
            message = GAVE_UP
        # Shelfmark doesn't name the finished file, but by default it is named after the release.
        title, fmt = _name(task.get("title"), 240), _text(task.get("format"), 10)
        return {
            "files": _file_names(title, fmt),
            "state": QUEUE_STATES.get(state, "queued"),
            "progress": min(max(progress / 100.0, 0.0), 1.0)
            if isinstance(progress, (int, float)) and not isinstance(progress, bool) else None,
            "eta_seconds": None,
            "error": message,
        }

    def cancel(self, client_ref, remote_id):
        found = self._task(remote_id)
        if found is None or QUEUE_STATES.get(found[0]) == "failed":
            return True
        if found[0] == "complete":
            return False
        try:
            self.http.call("DELETE", "/api/download/{}/cancel".format(quote(found[1], safe="")))
        except SourceError as exc:
            if exc.status == 404:  # it ended a moment ago
                return False
            raise
        return True
