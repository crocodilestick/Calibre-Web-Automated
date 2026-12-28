"""
# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

# Version from AutoCaliWeb - Optimized by - gelbphoenix & UsamaFoad

# Hardcover api document: https://Hardcover.gamespot.com/api/documentation
"""
from typing import Dict, List, Optional, Union

import re

import requests
from os import getenv

try:
    from cps.string_helper import strip_generic_title_tail
except ImportError:  # run as a standalone script
    def strip_generic_title_tail(title):
        return title

# Import text similarity utilities
try:
    from cps.utils.text_similarity import (
        normalized_levenshtein_similarity,
        author_list_similarity,
        normalize_string,
        calculate_year_similarity
    )
    from cps import metadata_match as matching
except ImportError:
    # Fallback for CLI usage
    matching = None
    def normalized_levenshtein_similarity(s1: str, s2: str) -> float:
        return 1.0 if s1.lower() == s2.lower() else 0.5
    def author_list_similarity(a1: List[str], a2: List[str]) -> tuple[float, bool]:
        return (0.5, False)
    def normalize_string(s: str) -> str:
        return s.lower()
    def calculate_year_similarity(y1: str, y2: str) -> float:
        return 1.0 if y1 == y2 else 0.0

# Try importing from full app; if unavailable (CLI), use light fallbacks
try:  # pragma: no cover - normal app path
    from cps import logger, config, constants  # type: ignore
    from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata  # type: ignore
    from cps.isoLanguages import get_language_name  # type: ignore
    from ..cw_login import current_user  # type: ignore
except Exception:  # pragma: no cover - CLI/testing path
    import logging as _logging
    from dataclasses import dataclass, field

    class _FallbackLogger:
        @staticmethod
        def create():
            _log = _logging.getLogger("hardcover")
            if not _log.handlers:
                _h = _logging.StreamHandler()
                _h.setFormatter(_logging.Formatter("%(levelname)s:%(name)s:%(message)s"))
                _log.addHandler(_h)
                _log.setLevel(_logging.INFO)
            return _log

    logger = _FallbackLogger()  # type: ignore

    class _FallbackConfig:
        config_hardcover_token: Optional[str] = None

    config = _FallbackConfig()  # type: ignore

    class _FallbackConstants:
        USER_AGENT = "Calibre-Web-Automated/HardcoverTest"

    constants = _FallbackConstants()  # type: ignore

    # Minimal stand-ins for CLI runs
    @dataclass
    class MetaSourceInfo:  # type: ignore
        id: str
        description: str
        link: str

    @dataclass
    class MetaRecord:  # type: ignore
        id: Union[str, int]
        title: str
        authors: List[str]
        url: str
        source: MetaSourceInfo
        cover: str = ""
        description: Optional[str] = ""
        series: Optional[str] = None
        series_index: Optional[Union[int, float]] = 0
        identifiers: Dict[str, Union[str, int]] = field(default_factory=dict)
        publisher: Optional[str] = None
        publishedDate: Optional[str] = None
        rating: Optional[int] = 0
        languages: Optional[List[str]] = field(default_factory=list)
        tags: Optional[List[str]] = field(default_factory=list)
        format: Optional[str] = None

    class Metadata:  # type: ignore
        def __init__(self):
            self.active = True

        def set_status(self, state):
            self.active = state

    def get_language_name(locale: str, code3: str) -> str:  # type: ignore
        return code3 or ""

    class _DummyUser:
        hardcover_token: Optional[str] = None

    current_user = _DummyUser()  # type: ignore

log = logger.create()


class Hardcover(Metadata):
    __name__ = "Hardcover"
    __id__ = "hardcover"
    DESCRIPTION = "Hardcover"
    META_URL = "https://hardcover.app/"
    BASE_URL = "https://api.hardcover.app/v1/graphql"
    last_error = None
    retry_after = None
    daily_left = None
    settings_help = ("Hardcover needs an API token. The token saved here is used for everyone; "
                     "a user's own token from their profile takes its place for their searches. "
                     "Automatic fetching and the Hardcover ID lookup use it too. Reading progress "
                     "and highlights only sync with each user's own token.")
    # Hardcover finds nothing for "The Fifth Season N.K. Jemisin": it has the author as "N. K.".
    title_alone = True
    settings_link = "https://hardcover.app/account/api"
    settings_fields = [
        {"key": "token", "label": "API token", "type": "password",
         "help": "From hardcover.app > Settings > API. Paste it without 'Bearer'.",
         "config": "config_hardcover_token", "env": "HARDCOVER_TOKEN", "required": True},
    ]
    HEADERS = {
        "Content-Type": "application/json",
        "User-Agent": constants.USER_AGENT,
    }
    # reading_format_id mapping (indices observed in API). Leave blanks for unknowns to keep indices aligned.
    FORMATS = ["", "Physical Book", "", "", "E-Book"]

    # Results is a scalar JSON string; we decode client-side.
    SEARCH_QUERY = (
        "query SearchBooks($query: String!) { "
        "search(query: $query, query_type: \"Book\", per_page: 50) { results } "
        "}"
    )

    EDITION_QUERY = (
        "query BookEditions($query: Int!) { "
        "books(where: {id: {_eq: $query}}) { "
        "  id slug description "
        "  book_series { position series { name } } "
        "  cached_tags(path: \"Genre\") "
        "  editions { "
        "    id title release_date isbn_13 isbn_10 reading_format_id "
        "    image { url } "
        "    language { code3 } "
        "    publisher { name } "
        "    contributions { author { name } } "
        "  } "
        "} }"
    )

    @staticmethod
    def _check_token(token):
        """(ok, detail) for one token: detail is the username, or why it failed."""
        try:
            resp = requests.post(
                Hardcover.BASE_URL,
                json={"query": "query { me { username } }"},
                headers={**Hardcover.HEADERS, "Authorization": "Bearer %s" % str(token).replace("Bearer ", "").strip()},
                timeout=15,
            )
        except requests.exceptions.RequestException as e:
            return False, f"couldn't reach Hardcover ({type(e).__name__})"
        if resp.status_code in (401, 403):
            return False, f"Hardcover refused it ({resp.status_code}): wrong, expired or revoked"
        if not resp.ok:
            return False, f"Hardcover answered HTTP {resp.status_code}"
        try:
            data = resp.json()
        except ValueError:
            return False, "Hardcover's answer wasn't JSON"
        if data.get("errors"):
            return False, "Hardcover refused it: %s" % str(data["errors"][0].get("message", ""))[:200]
        me = (data.get("data") or {}).get("me")
        if isinstance(me, list):
            me = me[0] if me else None
        return True, (me or {}).get("username") if isinstance(me, dict) else None

    def test_connection(self):
        """Checks the server token (saved in Settings > Metadata) and, if the admin
        running the test has one, their own profile token, which wins for their searches."""
        token = self.setting("token")
        if not token:
            return False, "No token saved. Add one from hardcover.app > Settings > API."
        ok, detail = self._check_token(token)
        if ok:
            message = f"Token works, signed in as {detail}." if detail else "Token works."
        else:
            message = f"The token didn't work: {detail}. Make a new one at hardcover.app > Settings > API."
        own = getattr(current_user, "hardcover_token", None)
        if own and str(own).strip() != str(token).strip():
            own_ok, own_detail = self._check_token(own)
            if own_ok:
                message += " Your own profile token works too and is used for your searches."
            else:
                message += (f" Your own profile token, which is used for your searches instead, failed: "
                            f"{own_detail}. Update or remove it in your profile.")
                ok = False
        return ok, message

    # One edition, by Hardcover edition id or by ISBN. Returns the book with only the matching editions.
    _EDITION_FIELDS = (
        "    id title release_date isbn_13 isbn_10 reading_format_id "
        "    image { url } "
        "    language { code3 } "
        "    publisher { name } "
        "    contributions { author { name } } "
    )
    SINGLE_EDITION_QUERY = (
        "query OneEdition($query: Int!) { "
        "books(where: {editions: {id: {_eq: $query}}}, limit: 1) { "
        "  id slug description "
        "  book_series { position series { name } } "
        "  cached_tags(path: \"Genre\") "
        "  editions(where: {id: {_eq: $query}}) { " + _EDITION_FIELDS + "} "
        "} }"
    )
    ISBN_QUERY = (
        "query EditionByIsbn($query: String!) { "
        # some ISBNs sit on a near-empty duplicate as well: take the book people use
        "books(where: {editions: {_or: [{isbn_13: {_eq: $query}}, {isbn_10: {_eq: $query}}]}}, "
        "order_by: {users_count: desc}, limit: 1) { "
        "  id slug description users_count "
        "  book_series { position series { name } } "
        "  cached_tags(path: \"Genre\") "
        "  editions(where: {_or: [{isbn_13: {_eq: $query}}, {isbn_10: {_eq: $query}}]}) { " + _EDITION_FIELDS + "} "
        "} }"
    )

    # The same for many ISBNs at once. Hardcover counts this as one request, while it counts
    # every text search inside a request.
    ISBNS_PER_REQUEST = 100
    ISBNS_QUERY = (
        "query EditionsByIsbn($isbns: [String!]!) { "
        "books(where: {editions: {_or: [{isbn_13: {_in: $isbns}}, {isbn_10: {_in: $isbns}}]}}, "
        "order_by: {users_count: desc}, limit: 500) { "
        "  id slug description users_count "
        "  book_series { position series { name } } "
        "  editions(where: {_or: [{isbn_13: {_in: $isbns}}, {isbn_10: {_in: $isbns}}]}) { " + _EDITION_FIELDS + "} "
        "} }"
    )

    # Books with exactly one of these titles, by one of these authors. Without the authors, common
    # titles make the answer large and slow. Counts as one request too.
    TITLES_QUERY = (
        "query BooksByTitle($titles: [String!]!, $authors: [String!]!) { "
        "books(where: {title: {_in: $titles}, contributions: {author: {name: {_in: $authors}}}, "
        "users_count: {_gt: 0}}, order_by: {users_count: desc}, limit: 500) { "
        "  id title slug description release_date users_count "
        "  image { url } "
        "  book_series { position series { name } } "
        "  contributions { author { name } } "
        "} }"
    )

    # Which series books are in, and what those series hold: for announcing the next one
    # (cps/api/series_news.py). Each counts as one request.
    _IN_SERIES = (
        "  id title users_count canonical_id "
        "  contributions { author { name } } "
        "  book_series { position series { id name canonical_id } } "
    )
    SERIES_OF_IDS_QUERY = (
        "query SeriesOfIds($ids: [Int!]!) { "
        "books(where: {id: {_in: $ids}}, limit: 500) { " + _IN_SERIES + "} }"
    )
    SERIES_OF_TITLES_QUERY = (
        "query SeriesOfTitles($titles: [String!]!, $authors: [String!]!) { "
        "books(where: {title: {_in: $titles}, contributions: {author: {name: {_in: $authors}}}, "
        "users_count: {_gt: 0}}, order_by: {users_count: desc}, limit: 500) { " + _IN_SERIES + "} }"
    )
    SERIES_BOOKS_LIMIT = 1000
    SERIES_BOOKS_QUERY = (
        "query SeriesBooks($ids: [Int!]!, $limit: Int!) { "
        "book_series(where: {series_id: {_in: $ids}, position: {_gt: 0}, compilation: {_eq: false}, "
        "book: {canonical_id: {_is_null: true}}}, order_by: {position: desc}, limit: $limit) { "
        "  series_id position details compilation "
        "  book { id title release_date users_count canonical_id compilation is_partial_book "
        "    image { url } contributions { contribution author { name } } } "
        "} }"
    )

    def series_of(self, ids: List[int], titles: List[str], authors: List[str]) -> List[Dict]:
        """Hardcover's books with these ids, or with one of these titles by one of these authors, and
        the series they are in. Raw. Sets ``last_error`` like search()."""
        if ids:
            return self._books(Hardcover.SERIES_OF_IDS_QUERY, {"ids": list(ids)})
        return self._books(Hardcover.SERIES_OF_TITLES_QUERY, {"titles": list(titles), "authors": list(authors)})

    def series_books(self, ids: List[int]) -> List[Dict]:
        """The books in these series, as Hardcover's ``book_series`` rows. Sets ``last_error`` like search()."""
        rows = self._books(Hardcover.SERIES_BOOKS_QUERY, {"ids": list(ids), "limit": Hardcover.SERIES_BOOKS_LIMIT},
                           "book_series")
        if len(rows) < Hardcover.SERIES_BOOKS_LIMIT or len(ids) < 2 or self.last_error:
            return rows
        half = len(ids) // 2
        rows = self.series_books(ids[:half])
        return [] if self.last_error else rows + self.series_books(ids[half:])

    @staticmethod
    def _token():
        return getattr(current_user, "hardcover_token", None) or Hardcover.server_token()

    @staticmethod
    def server_token():
        """The token for work that nobody in particular asked for."""
        return getattr(config, "config_hardcover_token", None) or getenv("HARDCOVER_TOKEN")

    def _ask(self, token, graphql, variables):
        """POST one query. Raises for HTTP errors, and notes what Hardcover says about its limits:
        ``daily_left`` (requests left today) and, when it refuses, ``retry_after`` in seconds."""
        # Headers of its own: HEADERS is shared by every search running at the same time, and
        # each may use another user's token.
        resp = requests.post(
            Hardcover.BASE_URL,
            json={"query": graphql, "variables": variables},
            headers={**Hardcover.HEADERS, "Authorization": "Bearer %s" % token.replace("Bearer ", "").strip()},
            timeout=15,
        )
        limits = getattr(resp, "headers", None) or {}
        left = re.search(r'"daily"\s*;[^,]*\br=(\d+)', str(limits.get("RateLimit", "")))
        if left:
            self.daily_left = int(left.group(1))
        if getattr(resp, "status_code", None) == 429:
            try:
                self.retry_after = float(limits.get("Retry-After"))
            except (TypeError, ValueError):
                self.retry_after = 60.0
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _why(error):
        """A failed request in words, for the person who reads the task's error."""
        if isinstance(error, ValueError) and not isinstance(error, requests.exceptions.RequestException):
            return "Hardcover's answer wasn't readable"
        status = getattr(getattr(error, "response", None), "status_code", None)
        return {401: "Hardcover refused the token", 403: "Hardcover refused the token",
                429: "Hardcover's request limit is used up"}.get(
                    status, f"Hardcover answered HTTP {status}" if status else "couldn't reach Hardcover")

    def search_isbns(self, isbns: List[str]) -> List[MetaRecord]:
        """Every edition with one of these ISBNs, at most ISBNS_PER_REQUEST of them. Like
        search(), it sets ``last_error`` when there was no answer."""
        return [record for book in self._books(Hardcover.ISBNS_QUERY, {"isbns": list(isbns)})
                for record in self._parse_edition_results(book, "", "en")]

    def search_titles(self, titles: List[str], authors: List[str]) -> List[MetaRecord]:
        """Every book with exactly one of these titles and at least one of these authors. Sets
        ``last_error`` like search()."""
        records = []
        for book in self._books(Hardcover.TITLES_QUERY, {"titles": list(titles), "authors": list(authors)}):
            series = (book.get("book_series") or [None])[0]
            records.append(self._parse_title_result({"document": {
                **book, "featured_series": series, "image": book.get("image") or {},
                "author_names": [c["author"]["name"] for c in book.get("contributions") or [] if c.get("author")],
            }}, "", "en"))
        return [r for r in records if r]

    def _books(self, graphql, variables, table="books") -> List[Dict]:
        """The ``books`` (or another table) a query returns; none, with ``last_error`` set, when it failed."""
        self.last_error = self.retry_after = None
        token = self._token()
        if not token:
            return []
        try:
            answer = self._ask(token, graphql, variables)
            if "errors" in answer or not isinstance(answer.get("data"), dict):
                log.error(f"GraphQL errors: {answer.get('errors')}")
                self.last_error = "Hardcover refused the search"
                return []
            return answer["data"].get(table) or []
        except (requests.exceptions.RequestException, ValueError) as e:
            log.warning(f"Hardcover search failed: {e}")
            self.last_error = self._why(e)
            return []

    @staticmethod
    def _lookup_kind(query: str):
        """Classify a search: ("book", id), ("edition", id), ("isbn", isbn) or ("text", query)."""
        prefix, sep, rest = query.strip().partition(":")
        prefix = prefix.strip().lower()
        rest = rest.strip()
        if sep and prefix == "hardcover-id" and rest.isdigit():
            return "book", int(rest)
        if sep and prefix == "hardcover-edition" and rest.isdigit():
            return "edition", int(rest)
        candidate = (rest if sep and prefix == "isbn" else query).replace("-", "").replace(" ", "").strip().upper()
        if (len(candidate) == 13 and candidate.isdigit()) or (
            len(candidate) == 10 and candidate[:9].isdigit() and (candidate[9].isdigit() or candidate[9] == "X")
        ):
            return "isbn", candidate
        return "text", query

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        val: List[MetaRecord] = []
        self.last_error = None  # why the last search got no answer; an empty list alone means "nothing found"
        self.retry_after = None
        if not self.active:
            return val

        token = self._token()
        if not token:
            log.warning("Hardcover token missing; set a user token or global token to enable results.")
            return []

        try:
            kind, value = self._lookup_kind(query)
            edition_search = kind != "text"
            graphql = {
                "book": Hardcover.EDITION_QUERY,
                "edition": Hardcover.SINGLE_EDITION_QUERY,
                "isbn": Hardcover.ISBN_QUERY,
                "text": Hardcover.SEARCH_QUERY,
            }[kind]
            response_data = self._ask(token, graphql, {"query": value})
            if kind == "isbn" and not self._safe_get(response_data, "data", "books", default=[]):
                # No edition with that ISBN: fall back to a normal text search
                edition_search = False
                response_data = self._ask(token, Hardcover.SEARCH_QUERY, {"query": query})

            if "errors" in response_data:
                log.error(f"GraphQL errors: {response_data['errors']}")
                self.last_error = "Hardcover refused the search"
                return []
            if "data" not in response_data:
                log.warning("Invalid response structure: missing 'data' field")
                self.last_error = "Hardcover's answer wasn't readable"
                return []
        except requests.exceptions.RequestException as e:
            log.warning(f"HTTP request failed: {e}")
            self.last_error = self._why(e)
            return []
        except ValueError as e:
            log.warning(f"JSON parsing failed: {e}")
            self.last_error = self._why(e)
            return []
        except Exception as e:
            log.warning(f"Unexpected error: {e}")
            return []

        try:
            if edition_search:
                books_data = self._safe_get(response_data, "data", "books", default=[])
                if books_data:
                    book = books_data[0]
                    val = self._parse_edition_results(result=book, generic_cover=generic_cover, locale=locale)
            else:
                raw_results = self._safe_get(response_data, "data", "search", "results", default=[])
                if isinstance(raw_results, str):
                    import json as _json
                    try:
                        parsed = _json.loads(raw_results)
                    except Exception:
                        parsed = []
                else:
                    parsed = raw_results

                for hit in self._safe_get(parsed, "hits", default=[]):
                    match = self._parse_title_result(result=hit, generic_cover=generic_cover, locale=locale)
                    if match:
                        val.append(match)
                val = self._best_first(value, val)
        except Exception as e:
            log.warning(f"Error processing results: {e}")
            return []

        return val

    @staticmethod
    def _best_first(query: str, found: List[MetaRecord]) -> List[MetaRecord]:
        """Books whose whole title is in the query first, the most read of them on top; the rest
        as Hardcover sent them. It puts "Dune" itself below its study guides."""
        def words(text):
            return set(re.findall(r"\w+", (text or "").casefold()))

        asked = words(query)
        named = [r for r in found if words(r.title) and words(r.title) <= asked]
        named.sort(key=lambda r: -(r.readers or 0))
        return named + [r for r in found if not any(r is n for n in named)]

    def _parse_title_result(
        self, result: Dict, generic_cover: str, locale: str
    ) -> Optional[MetaRecord]:
        try:
            document = self._safe_get(result, "document", default={})
            if not document:
                return None

            series_info = self._safe_get(document, "featured_series", default={})
            series = self._safe_get(document, "featured_series", "series", "name", default="")
            series_index = self._safe_get(series_info, "position", default="")

            match = MetaRecord(
                id=self._safe_get(document, "id", default=""),
                title=self._safe_get(document, "title", default=""),
                # Someone who wrote and drew it is named twice.
                authors=list(dict.fromkeys(self._safe_get(document, "author_names", default=[]) or [])),
                url=self._parse_title_url(result, ""),
                source=MetaSourceInfo(
                    id=self.__id__,
                    description=Hardcover.DESCRIPTION,
                    link=Hardcover.META_URL,
                ),
                series=series,
            )

            image_data = self._safe_get(document, "image", default={})
            match.cover = self._safe_get(image_data, "url", default=generic_cover)

            match.description = self._safe_get(document, "description", default="")
            match.publishedDate = self._safe_get(document, "release_date", default="")
            match.series_index = series_index
            match.other_titles = self._safe_get(document, "alternative_titles", default=[]) or []
            match.readers = self._safe_get(document, "users_count", default=0) or 0
            match.tags = self._safe_get(document, "genres", default=[])
            match.identifiers = {
                "hardcover-id": match.id,
                "hardcover-slug": self._safe_get(document, "slug", default=""),
            }
            return match
        except Exception as e:
            log.warning(f"Error parsing title result: {e}")
            return None

    def _parse_edition_results(
        self, result: Dict, generic_cover: str, locale: str
    ) -> List[MetaRecord]:
        editions: List[MetaRecord] = []
        book_id = result.get("id", "")
        for edition in result.get("editions", []) or []:
            match = MetaRecord(
                id=book_id,
                title=edition.get("title", ""),
                authors=self._parse_edition_authors(edition, []),
                url=self._parse_edition_url(result, edition, ""),
                source=MetaSourceInfo(
                    id=self.__id__,
                    description=Hardcover.DESCRIPTION,
                    link=Hardcover.META_URL,
                ),
                series=(result.get("book_series") or [{}])[0].get("series", {}).get("name", ""),
            )
            match.cover = (edition.get("image") or {}).get("url", generic_cover)
            match.description = result.get("description", "")
            match.readers = result.get("users_count") or 0
            match.publisher = (edition.get("publisher") or {}).get("name", "")
            match.publishedDate = edition.get("release_date", "")
            match.series_index = (result.get("book_series") or [{}])[0].get("position", "")
            match.tags = self._parse_tags(result, [])
            match.languages = self._parse_languages(edition, locale)
            match.identifiers = {
                "hardcover-id": book_id,
                "hardcover-slug": result.get("slug", ""),
                "hardcover-edition": edition.get("id", ""),
            }
            isbn = edition.get("isbn_13") or edition.get("isbn_10")
            if isbn:
                match.identifiers["isbn"] = isbn
            rf_id = edition.get("reading_format_id")
            if isinstance(rf_id, int) and 0 <= rf_id < len(Hardcover.FORMATS):
                match.format = Hardcover.FORMATS[rf_id]
            else:
                match.format = ""
            editions.append(match)
        return editions

    @staticmethod
    def _parse_title_url(result: Dict, url: str) -> str:
        document = result.get("document", {})
        hardcover_slug = document.get("slug", "")
        if hardcover_slug:
            return f"https://hardcover.app/books/{hardcover_slug}"
        return url

    @staticmethod
    def _parse_edition_url(result: Dict, edition: Dict, url: str) -> str:
        edition_id = edition.get("id", "")
        slug = result.get("slug", "")
        if edition_id:
            return f"https://hardcover.app/books/{slug}/editions/{edition_id}"
        return url

    @staticmethod
    def _parse_edition_authors(edition: Dict, authors: List[str]) -> List[str]:
        try:
            contributions = edition.get("contributions", [])
            if not isinstance(contributions, list):
                return authors
            result_authors: List[str] = []
            for contrib in contributions:
                if isinstance(contrib, dict) and "author" in contrib:
                    author_data = contrib.get("author")
                    if isinstance(author_data, dict) and "name" in author_data:
                        result_authors.append(author_data["name"])
            return list(dict.fromkeys(result_authors)) if result_authors else authors
        except Exception as e:
            log.warning(f"Error parsing edition authors: {e}")
            return authors

    @staticmethod
    def _parse_tags(result: Dict, tags: List[str]) -> List[str]:
        try:
            cached_tags = result.get("cached_tags", [])
            # Hardcover GraphQL now returns cached_tags as a scalar JSON value (!json)
            # It may be:
            # - a list of dicts: [{"tag": "..."}] (old shape)
            # - a list of strings: ["..."] (possible shape)
            # - a JSON-encoded string: "[\"...\"]" (defensive handling)
            # - a single string: "..."
            parsed: List[str] = []
            # If it's a string, try to json-decode, otherwise treat as single tag
            if isinstance(cached_tags, str):
                try:
                    import json as _json
                    decoded = _json.loads(cached_tags)
                    cached_tags = decoded
                except Exception:
                    cached_tags = [cached_tags] if cached_tags else []

            if isinstance(cached_tags, list):
                for item in cached_tags:
                    if isinstance(item, dict):
                        val = item.get("tag") or item.get("name")
                        if val:
                            parsed.append(str(val))
                    elif isinstance(item, str):
                        if item:
                            parsed.append(item)
            elif isinstance(cached_tags, dict):
                # Some backends might return an object; try common keys
                val = cached_tags.get("tag") or cached_tags.get("name")
                if isinstance(val, str) and val:
                    parsed.append(val)

            return parsed if parsed else tags
        except Exception as e:
            log.warning(f"Error parsing tags: {e}")
            return tags

    @staticmethod
    def _parse_languages(edition: Dict, locale: str) -> List[str]:
        language_iso = (edition.get("language") or {}).get("code3", "")
        languages = [get_language_name(locale, language_iso)] if language_iso else []
        return languages

    @staticmethod
    def _safe_get(data, *keys, default=None):
        """Safely get nested dictionary values"""
        try:
            for key in keys:
                if isinstance(data, dict) and key in data:
                    data = data[key]
                else:
                    return default
            return data
        except (TypeError, KeyError):
            return default

    @staticmethod
    def calculate_confidence_score(
        result: MetaRecord,
        query_title: str,
        query_authors: Optional[List[str]] = None,
        query_isbn: Optional[str] = None,
        query_series: Optional[str] = None,
        query_series_index: Optional[Union[int, float, str]] = None,
        query_publisher: Optional[str] = None,
        query_year: Optional[str] = None
    ) -> tuple[float, str]:
        """
        Calculate confidence score for a metadata match.
        
        Args:
            result: The MetaRecord from Hardcover search
            query_title: Title to match against
            query_authors: Authors to match against
            query_isbn: ISBN to match against
            query_series: Series name to match against
            query_series_index: Series position to match against
            query_publisher: Publisher to match against
            query_year: Publication year to match against
            
        Returns:
            tuple: (confidence_score, match_reason)
                - confidence_score: 0.0 to 1.0
                - match_reason: Human-readable explanation
        """
        score = 0.0
        reasons = []
        
        # ISBN match (if available) - highest confidence
        if query_isbn and result.identifiers.get('isbn'):
            result_isbn = str(result.identifiers.get('isbn', '')).replace('-', '').replace(' ', '')
            query_isbn_clean = query_isbn.replace('-', '').replace(' ', '')
            if result_isbn == query_isbn_clean:
                return (1.0, "ISBN exact match")
        
        # Title similarity (base score: 0.5-0.95)
        if query_title and result.title:
            title_similarity = max(
                normalized_levenshtein_similarity(query_title, result.title),
                # "The Sparrow - A Novel" against "The Sparrow" (#991)
                normalized_levenshtein_similarity(strip_generic_title_tail(query_title),
                                                  strip_generic_title_tail(result.title)))
            # The rules of automatic fetching know more ways to write one title
            # ("The Devils (First Law World)" is "The Devils").
            same = matching.title_similarity(query_title, result.title) if matching else 0
            if same == 1.0:
                title_similarity = 1.0
            score += title_similarity * 0.5
            if title_similarity >= 0.9:
                reasons.append(f"title exact match ({title_similarity:.2f})")
            elif title_similarity >= 0.7:
                reasons.append(f"title close match ({title_similarity:.2f})")
            else:
                reasons.append(f"title partial match ({title_similarity:.2f})")
        
        # Author similarity (base score: 0.0-0.45)
        if query_authors and result.authors:
            author_similarity, is_and_match = author_list_similarity(query_authors, result.authors)
            # Weight AND matches (all authors match) higher than OR matches (some match)
            if is_and_match:
                score += author_similarity * 0.45  # Higher weight for AND matches
                reasons.append(f"all authors match ({author_similarity:.2f})")
            else:
                score += author_similarity * 0.35  # Lower weight for partial matches
                reasons.append(f"some authors match ({author_similarity:.2f})")
        
        # Series matching (bonus: +0.0 to +0.15)
        if query_series and result.series:
            series_similarity = normalized_levenshtein_similarity(query_series, result.series)
            if series_similarity >= 0.8:
                bonus = 0.1 * series_similarity
                score += bonus
                reasons.append(f"series match ({series_similarity:.2f})")
                
                # Series index exact match (additional bonus: +0.05)
                if query_series_index is not None and result.series_index:
                    try:
                        query_idx = float(query_series_index) if query_series_index else 0
                        result_idx = float(result.series_index) if result.series_index else 0
                        if query_idx > 0 and result_idx > 0 and abs(query_idx - result_idx) < 0.1:
                            score += 0.05
                            reasons.append(f"series position {query_idx} matches")
                    except (ValueError, TypeError):
                        pass
        
        # Publisher match (bonus: +0.1)
        if query_publisher and result.publisher:
            publisher_similarity = normalized_levenshtein_similarity(query_publisher, result.publisher)
            if publisher_similarity >= 0.8:
                score += 0.1
                reasons.append("publisher match")
        
        # Publication year match (bonus: +0.05 for exact, +0.025 for ±1 year)
        if query_year and result.publishedDate:
            year_similarity = calculate_year_similarity(query_year, result.publishedDate)
            score += year_similarity * 0.05
            if year_similarity > 0:
                reasons.append(f"year match ({year_similarity:.2f})")
        
        # Cap score at 1.0
        score = min(score, 1.0)
        
        # Generate match reason string
        if score >= 0.95:
            reason = "Excellent match: " + ", ".join(reasons)
        elif score >= 0.85:
            reason = "High confidence: " + ", ".join(reasons)
        elif score >= 0.7:
            reason = "Good match: " + ", ".join(reasons)
        elif score >= 0.5:
            reason = "Possible match: " + ", ".join(reasons)
        else:
            reason = "Low confidence: " + ", ".join(reasons)
        
        return (score, reason)


if __name__ == "__main__":
    # Lightweight CLI for manual testing of Hardcover searches
    import argparse
    import json
    try:
        from dataclasses import asdict, is_dataclass
    except Exception:  # pragma: no cover
        asdict = None
        is_dataclass = None

    parser = argparse.ArgumentParser(description="Test Hardcover metadata provider")
    parser.add_argument("query", help="Search text or 'hardcover-id:ID' to fetch editions")
    parser.add_argument("--token", dest="token", help="Hardcover API token (or set HARDCOVER_TOKEN)")
    parser.add_argument("--locale", default="en", help="Locale for language names (default: en)")
    parser.add_argument("--cover", dest="generic_cover", default="", help="Generic cover URL fallback")
    args = parser.parse_args()

    token = args.token or getenv("HARDCOVER_TOKEN")
    if token:
        try:
            setattr(config, "config_hardcover_token", token)
        except Exception:
            pass

    class _DummyUser:
        hardcover_token = None

    try:
        globals()["current_user"] = _DummyUser()
    except Exception:
        pass

    provider = Hardcover()
    results = provider.search(args.query, generic_cover=args.generic_cover, locale=args.locale) or []

    def _to_dict(obj):
        try:
            if is_dataclass and is_dataclass(obj):
                return asdict(obj)
        except Exception:
            pass
        if isinstance(obj, (list, tuple)):
            return [_to_dict(x) for x in obj]
        if isinstance(obj, dict):
            return {k: _to_dict(v) for k, v in obj.items()}
        return obj

    print(json.dumps([_to_dict(r) for r in results], ensure_ascii=False, indent=2))