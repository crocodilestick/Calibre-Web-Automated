# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

# Google Books api document: https://developers.google.com/books/docs/v1/using
import re
from typing import Dict, List, Optional
from urllib.parse import quote
from datetime import datetime

import requests

from cps import logger
from cps.isoLanguages import get_lang3, get_language_name
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata

log = logger.create()

# Some synopses have their line breaks as "&lt;br&gt;", which would show as text.
_CODED_TAG = re.compile(r"&lt;(/?(?:br|p|i|b|em|strong|ul|ol|li)\s*/?)&gt;", re.IGNORECASE)


class IBDb(Metadata):
    __name__ = "IBDb"
    __id__ = "ibdb"
    DESCRIPTION = "Internet Book Database"
    META_URL = "https://ibdb.dev/"
    BOOK_URL = "https://ibdb.dev/book/"
    SEARCH_URL = "https://ibdb.dev/api/search?q="
    provides = frozenset(("title", "authors", "description", "cover", "publisher", "published_date", "identifiers"))

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        val = list()
        if self.active:

            title_tokens = list(self.get_title_tokens(query, strip_joiners=False))
            if title_tokens:
                tokens = [quote(t.encode("utf-8")) for t in title_tokens]
                query = "+".join(tokens)
            try:
                results = requests.get(IBDb.SEARCH_URL + query, timeout=15)
                results.raise_for_status()
            except requests.HTTPError as e:
                status_code = getattr(e.response, "status_code", None)
                if status_code == 429:
                    retry_after = getattr(e.response, "headers", {}).get(
                        "Retry-After", "unknown"
                    )
                    log.debug(
                        "IBDb rate limit exceeded (429), retry after %ss; skipping provider.",
                        retry_after,
                    )
                    return []
                if status_code == 501:
                    log.debug("IBDb search not implemented (501); skipping provider.")
                    return []
                log.warning(e)
                return []
            except Exception as e:
                log.warning(e)
                return []
            for result in results.json().get("books", []):
                match = self._parse_search_result(
                    result=result, generic_cover=generic_cover, locale=locale
                )
                if match:
                    val.append(match)
        return val

    def _parse_search_result(
        self, result: Dict, generic_cover: str, locale: str
    ) -> Optional[MetaRecord]:
        if not result.get("id") or not result.get("title"):
            return None
        match = MetaRecord(
            id=result["id"],
            title=result["title"],
            authors= self._parse_authors(result=result),
            url=IBDb.BOOK_URL + result["id"],
            source=MetaSourceInfo(
                id=self.__id__,
                description=IBDb.DESCRIPTION,
                link=IBDb.META_URL,
            ),
        )

        match.cover = self._parse_cover(result=result, generic_cover=generic_cover)
        match.description = result.get("synopsis") or ""
        if match.description.strip().lower() == "null":     # some entries hold the word
            match.description = ""
        match.description = _CODED_TAG.sub(r"<\1>", match.description)
        match.languages = self._parse_languages(result=result, locale=locale)
        match.publisher = result.get("publisher", "")
        match.publishedDate = self._parse_date(result.get("publicationDate"))
        match.rating = 0
        match.series, match.series_index = "", 1
        match.tags = []

        match.identifiers = {"ibdb": match.id, "isbn": result.get("isbn13", "")}
        return match

    @staticmethod
    def _parse_authors(result: Dict) -> List[str]:
        if (result.get("authors")):
            return [author.get("name", "-no-name-") for author in result.get("authors", [])]
        return []

    @staticmethod
    def _parse_date(value) -> str:
        """IBDb sends a full date, a year and month, or just a year. Always returned as a
        full date, which is what the edit pages take."""
        value = str(value or "").strip()
        for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
            try:
                return datetime.strptime(value, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        return ""

    @staticmethod
    def _parse_cover(result: Dict, generic_cover: str) -> str:
        if result.get("image"):
            return result["image"]["url"]

        return generic_cover

    @staticmethod
    def _parse_languages(result: Dict, locale: str) -> List[str]:
        language_iso2 = result.get("language", "")
        languages = (
            [get_language_name(locale, get_lang3(language_iso2))]
            if language_iso2
            else []
        )
        return languages
