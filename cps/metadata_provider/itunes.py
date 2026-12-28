# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Apple Books, through Apple's public iTunes Search API (no key).

https://performance-partners.apple.com/resources/documentation/itunes-store-web-service-search-api/

What the API gives and doesn't:
- One country store per query. A book only sold in the French store is not found in
  the US one, so the store follows the book's language (or the UI language), and an
  admin can pin one in the provider settings.
- Title, author, release date, genres, a long HTML description, user rating and the
  store's cover art (large: the image server scales up to the publisher's original).
- No publisher, series, page count, language or ISBN field. The ISBN often is the
  cover file's name, which is used both to fill the ISBN and to check ISBN lookups.
- /lookup?isbn= only knows the ebook ISBN Apple sells under. For any other ISBN
  (hardcover, paperback) it returns nothing, or worse an unrelated book, so a
  lookup result is only kept when its cover file is named after the ISBN asked for.
- About 20 calls a minute per IP. Calls are spaced and counted across all threads
  (manual searches and auto-fetch share the budget), answers are cached for an
  hour, and a 403/429 from Apple pauses the provider for two minutes instead of
  hammering it.
- Apple licenses the artwork and descriptions to promote store content; see the
  settings help text.
"""

import re
import threading
import time
from collections import OrderedDict, deque
from typing import Dict, List, Optional, Tuple

import requests

from cps import logger
from cps.isoLanguages import get_lang3, get_language_name
from cps.services import lookups
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata
from cps.services.bookshop_metadata import isbn_from_query

log = logger.create()

# Language (ISO 639-1 or 639-2) -> two-letter store country. Languages not listed
# use the US store.
STORES = {
    "en": "us", "eng": "us",
    "fr": "fr", "fra": "fr", "fre": "fr",
    "de": "de", "deu": "de", "ger": "de",
    "es": "es", "spa": "es",
    "it": "it", "ita": "it",
    "nl": "nl", "nld": "nl", "dut": "nl",
    "pt": "br", "por": "br",
    "ja": "jp", "jpn": "jp",
    "zh": "tw", "zho": "tw", "chi": "tw",
    "ko": "kr", "kor": "kr",
    "sv": "se", "swe": "se",
    "da": "dk", "dan": "dk",
    "nb": "no", "no": "no", "nor": "no", "nob": "no",
    "fi": "fi", "fin": "fi",
    "pl": "pl", "pol": "pl",
    "ru": "ru", "rus": "ru",
    "tr": "tr", "tur": "tr",
}
COUNTRY_CHOICES = [
    ["auto", "Follow the book's language"],
    ["us", "United States"], ["gb", "United Kingdom"], ["ca", "Canada"],
    ["au", "Australia"], ["fr", "France"], ["de", "Germany"], ["es", "Spain"],
    ["it", "Italy"], ["nl", "Netherlands"], ["br", "Brazil"], ["pt", "Portugal"],
    ["jp", "Japan"], ["tw", "Taiwan"], ["kr", "South Korea"], ["se", "Sweden"],
    ["dk", "Denmark"], ["no", "Norway"], ["fi", "Finland"], ["pl", "Poland"],
    ["ru", "Russia"], ["tr", "Turkey"],
]
_COUNTRIES = {c for c, _ in COUNTRY_CHOICES if c != "auto"}

_SIZE_RE = re.compile(r"/\d+x\d+[a-z]*(-\d+)?\.(jpg|png|webp)$")
_COVER_ISBN_RE = re.compile(r"/((?:97[89])\d{10})(?:[._][^/]*)?/[^/]+$")
_TAG_RE = re.compile(r"<[^>]+>")


class _Budget:
    """Apple allows about 20 calls a minute per IP. Spaces calls and keeps a rolling
    window across every thread of this process; after a refusal it pauses all calls
    for a while. Callers that would have to wait longer than max_wait get False and
    skip Apple for that search instead of tying up a lookup thread."""

    def __init__(self, per_minute=18, min_gap=3.0, pause=120.0):
        self.per_minute = per_minute
        self.min_gap = min_gap
        self.pause = pause
        self._calls = deque()
        self._paused_until = 0.0
        self._lock = threading.Lock()

    def acquire(self, max_wait: float) -> bool:
        deadline = time.monotonic() + max_wait
        while True:
            with self._lock:
                now = time.monotonic()
                if now < self._paused_until:
                    return False
                while self._calls and now - self._calls[0] >= 60.0:
                    self._calls.popleft()
                wait = 0.0
                if len(self._calls) >= self.per_minute:
                    wait = 60.0 - (now - self._calls[0])
                if self._calls:
                    wait = max(wait, self.min_gap - (now - self._calls[-1]))
                if wait <= 0:
                    self._calls.append(now)
                    return True
                if now + wait > deadline:
                    return False
            time.sleep(min(wait, 1.0))

    def refused(self):
        with self._lock:
            self._paused_until = time.monotonic() + self.pause

    def reset(self):
        with self._lock:
            self._calls.clear()
            self._paused_until = 0.0


class ITunes(Metadata):
    __name__ = "Apple Books"
    __id__ = "itunes"
    DESCRIPTION = "Apple Books"
    provides = frozenset(("title", "authors", "description", "cover", "published_date", "tags",
                          "rating", "identifiers"))
    META_URL = "https://books.apple.com/"
    SEARCH_URL = "https://itunes.apple.com/search"
    LOOKUP_URL = "https://itunes.apple.com/lookup"
    COVER_SIZE = "3000x3000bb.jpg"
    LIMIT = 10
    TIMEOUT = 10
    # How long one search may wait for a free slot in Apple's rate limit. Manual
    # searches give up quickly; the result list just lacks Apple Books that time.
    MAX_WAIT = 8.0
    CACHE_SECONDS = 3600
    CACHE_SIZE = 256

    settings_help = ("Apple's public book search: no key. Apple allows about 20 searches a "
                     "minute, so CWA spaces them and pauses Apple Books for two minutes if "
                     "Apple refuses. Apple licenses its cover art and descriptions to promote "
                     "Apple Books, not as a general book database.")
    settings_link = ("https://performance-partners.apple.com/resources/documentation/"
                     "itunes-store-web-service-search-api/")
    settings_fields = [
        {"key": "country", "label": "Store", "type": "choice", "choices": COUNTRY_CHOICES,
         "default": "auto",
         "help": "Apple Books has one catalogue per country. Automatic picks the store "
                 "by the book's language (English uses the US store)."},
    ]

    budget = _Budget()
    _cache: "OrderedDict[Tuple, Tuple[float, list]]" = OrderedDict()
    _cache_lock = threading.Lock()
    session = requests.Session()
    session.headers.update({"Accept": "application/json"})

    @staticmethod
    def _store_for(lang: Optional[str]) -> str:
        code = str(lang or "").strip().lower().replace("_", "-")
        return STORES.get(code) or STORES.get(code.split("-")[0]) or "us"

    def _country(self, locale: str, book_language: Optional[str]) -> str:
        try:
            chosen = str(self.setting("country") or "auto").lower()
        except Exception:
            chosen = "auto"
        if chosen in _COUNTRIES:
            return chosen
        if book_language and self._store_for(book_language) != "us":
            return self._store_for(book_language)
        return self._store_for(locale)

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en",
        book_language: Optional[str] = None,
    ) -> Optional[List[MetaRecord]]:
        if not self.active or not (query or "").strip():
            return []
        locale = str(locale or "en")
        country = self._country(locale, book_language)
        isbn = isbn_from_query(query)
        if isbn:
            params = {"isbn": isbn, "country": country}
            items = self._get(self.LOOKUP_URL, params)
            if not items and country != "us":
                items = self._get(self.LOOKUP_URL, dict(params, country="us"))
            items = [i for i in items if self._cover_isbn(i) == _isbn13(isbn)]
        else:
            terms = " ".join(self.get_title_tokens(query, strip_joiners=False)) or query.strip()
            items = self._get(self.SEARCH_URL, {
                "term": terms, "media": "ebook", "entity": "ebook",
                "country": country, "limit": self.LIMIT,
            })
        records = []
        for item in items[:self.LIMIT]:
            record = self._parse(item, generic_cover, locale)
            if record:
                records.append(record)
        return records

    def _get(self, url: str, params: Dict) -> list:
        key = (url,) + tuple(sorted((k, str(v)) for k, v in params.items()))
        now = time.monotonic()
        with self._cache_lock:
            hit = self._cache.get(key)
            if hit and now - hit[0] < self.CACHE_SECONDS:
                self._cache.move_to_end(key)
                return hit[1]
        if not self.budget.acquire(self.MAX_WAIT):
            log.info("Apple Books skipped: rate limit budget used up for now")
            lookups.gave_no_answer("rate limit used up")
            return []
        try:
            resp = self.session.get(url, params=params, timeout=self.TIMEOUT)
        except Exception as exc:
            log.warning("Apple Books search failed: %s", exc)
            return []
        if resp.status_code in (403, 429):
            self.budget.refused()
            log.warning("Apple Books refused the search (HTTP %s); pausing it for %d seconds",
                        resp.status_code, int(self.budget.pause))
            return []
        if resp.status_code >= 400:
            log.warning("Apple Books search failed: HTTP %s", resp.status_code)
            return []
        try:
            items = [i for i in resp.json().get("results", []) if isinstance(i, dict)]
        except ValueError:
            log.warning("Apple Books sent something that isn't JSON")
            return []
        with self._cache_lock:
            self._cache[key] = (now, items)
            self._cache.move_to_end(key)
            while len(self._cache) > self.CACHE_SIZE:
                self._cache.popitem(last=False)
        return items

    @staticmethod
    def _cover_isbn(item: Dict) -> Optional[str]:
        match = _COVER_ISBN_RE.search(str(item.get("artworkUrl100") or item.get("artworkUrl60") or ""))
        return match.group(1) if match else None

    def _cover(self, item: Dict) -> Optional[str]:
        url = str(item.get("artworkUrl100") or item.get("artworkUrl60") or "")
        if not url.startswith("https://"):
            return None
        return _SIZE_RE.sub("/" + self.COVER_SIZE, url)

    def _parse(self, item: Dict, generic_cover: str, locale: str) -> Optional[MetaRecord]:
        if item.get("kind") not in (None, "ebook") or not item.get("trackId") or not item.get("trackName"):
            return None
        track_id = str(item["trackId"])
        url = str(item.get("trackViewUrl") or "").split("?")[0] or (
            "https://books.apple.com/book/id" + track_id)
        record = MetaRecord(
            id=track_id,
            title=str(item["trackName"]).strip(),
            authors=_split_authors(item.get("artistName")),
            url=url,
            source=MetaSourceInfo(id=self.__id__, description=self.DESCRIPTION, link=self.META_URL),
        )
        record.cover = self._cover(item) or generic_cover
        record.description = _clean_description(item.get("description"))
        record.publishedDate = str(item.get("releaseDate") or "")[:10] or ""
        record.publisher = ""
        record.series, record.series_index = "", 1
        try:
            record.rating = round(float(item.get("averageUserRating") or 0))
        except (TypeError, ValueError):
            record.rating = 0
        record.tags = [g for g in (item.get("genres") or []) if isinstance(g, str) and g != "Books"]
        record.languages = []
        record.identifiers = {"itunes": track_id}
        isbn = self._cover_isbn(item)
        if isbn:
            record.identifiers["isbn"] = isbn
        return record


def _isbn13(isbn: str) -> str:
    if len(isbn) == 13:
        return isbn
    core = "978" + isbn[:9]
    check = (10 - sum((3 if i % 2 else 1) * int(d) for i, d in enumerate(core)) % 10) % 10
    return core + str(check)


def _split_authors(raw) -> List[str]:
    names = re.split(r"\s+&\s+|,\s+", str(raw or "").strip())
    return [n.strip() for n in names if n.strip()]


def _clean_description(raw) -> str:
    text = str(raw or "").strip()
    # Keep the paragraph breaks and emphasis; drop anything else Apple sends.
    text = re.sub(r"(?i)<br\s*/?>", "<br>", text)
    allowed = {"b", "i", "em", "strong", "p", "br", "ul", "ol", "li"}

    def keep(match):
        tag = re.match(r"</?\s*([a-zA-Z0-9]+)", match.group(0))
        if not tag or tag.group(1).lower() not in allowed:
            return ""
        return ("</%s>" if match.group(0).startswith("</") else "<%s>") % tag.group(1).lower()

    return _TAG_RE.sub(keep, text)
