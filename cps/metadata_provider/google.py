# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

# Google Books api document: https://developers.google.com/books/docs/v1/using
from typing import Dict, List, Optional
from urllib.parse import quote
from datetime import datetime

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from cps import logger
from cps.isoLanguages import get_lang3, get_language_name
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata

log = logger.create()


class Google(Metadata):
    __name__ = "Google"
    __id__ = "google"
    DESCRIPTION = "Google Books"
    META_URL = "https://books.google.com/"
    BOOK_URL = "https://books.google.com/books?id="
    SEARCH_URL = "https://www.googleapis.com/books/v1/volumes?q="
    ISBN_TYPE = "ISBN_13"
    API_KEY_ENV = "GOOGLE_BOOKS_API_KEY"
    provides = frozenset(("title", "authors", "description", "cover", "publisher", "published_date",
                          "tags", "rating", "identifiers"))
    settings_help = "Works without a key. A free Google Books API key gives you a higher daily quota."
    settings_link = "https://developers.google.com/books/docs/v1/using#APIKey"
    settings_fields = [
        {"key": "api_key", "label": "API key", "type": "password",
         "help": "Leave empty to search without a key.", "env": API_KEY_ENV,
         "recommended": True},
    ]
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=Retry(total=2, status_forcelist=[503], backoff_factor=0.5)))

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        val = list()    
        if self.active:

            title_tokens = list(self.get_title_tokens(query, strip_joiners=False))
            if title_tokens:
                tokens = [quote(t.encode("utf-8")) for t in title_tokens]
                query = "+".join(tokens)
            api_key = self.setting("api_key")
            try:
                results = self.session.get(
                    Google.SEARCH_URL + query,
                    params={"key": api_key} if api_key else None,
                    timeout=15,
                )
                results.raise_for_status()
            except requests.exceptions.HTTPError as e:
                log.warning("Google Books search failed: HTTP %s", e.response.status_code)
                return []
            except Exception as e:
                log.warning("Google Books search failed: %s", type(e).__name__ if api_key else e)
                return []
            for result in results.json().get("items", []):
                mr =self._parse_search_result(
                    result=result, generic_cover=generic_cover, locale=locale
                )
                if mr:
                    val.append(mr)
        return val

    def _parse_search_result(
        self, result: Dict, generic_cover: str, locale: str
    ) -> MetaRecord|None:
        volume_info = result.get("volumeInfo", {})
        if "title" not in volume_info:
            return None

        match = MetaRecord(
            id=result["id"],
            title=volume_info["title"],
            authors=volume_info.get("authors", []),
            url=Google.BOOK_URL + result["id"],
            source=MetaSourceInfo(
                id=self.__id__,
                description=Google.DESCRIPTION,
                link=Google.META_URL,
            ),
        )

        match.cover = self._parse_cover(result=result, generic_cover=generic_cover)
        match.description = volume_info.get("description", "")
        match.languages = self._parse_languages(result=result, locale=locale)
        match.publisher = volume_info.get("publisher", "")
        match.publishedDate = self._parse_date(volume_info.get("publishedDate"))
        match.rating = volume_info.get("averageRating", 0)
        match.series, match.series_index = "", 1
        match.tags = volume_info.get("categories", [])

        match.identifiers = {"google": match.id}
        match = self._parse_isbn(result=result, match=match)
        return match

    @staticmethod
    def _parse_isbn(result: Dict, match: MetaRecord) -> MetaRecord:
        identifiers = result["volumeInfo"].get("industryIdentifiers", [])
        for identifier in identifiers:
            if identifier.get("type") == Google.ISBN_TYPE:
                match.identifiers["isbn"] = identifier.get("identifier")
                break
        return match

    @staticmethod
    def _parse_cover(result: Dict, generic_cover: str) -> str:
        if result["volumeInfo"].get("imageLinks"):
            cover_url = result["volumeInfo"]["imageLinks"]["thumbnail"]
            
            # strip curl in cover
            cover_url = cover_url.replace("&edge=curl", "")
            
            # request 800x900 cover image (higher resolution)
            cover_url += "&fife=w800-h900"
            
            return cover_url.replace("http://", "https://")
        return generic_cover

    @staticmethod
    def _parse_date(value) -> str:
        """Google sends a full date, a year and month, or just a year (older books). Always
        returned as a full date, which is what the edit pages take."""
        for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
            try:
                return datetime.strptime(str(value or ""), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        return ""

    @staticmethod
    def _parse_languages(result: Dict, locale: str) -> List[str]:
        language_iso2 = result["volumeInfo"].get("language", "")
        languages = (
            [get_language_name(locale, get_lang3(language_iso2))]
            if language_iso2
            else []
        )
        return languages
