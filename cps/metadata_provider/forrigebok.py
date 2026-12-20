# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

# Forrigebok API document: https://forrigebok.no/apidoc/v2023-01-12
import re
from os import getenv

import requests
from babel import Locale

from cps import logger
from cps.isoLanguages import get_language_code_from_name, get_language_name
from cps.services.Metadata import Metadata, MetaRecord, MetaSourceInfo

log = logger.create()

ISBN_PATTERN = re.compile(r"^(97[89])?\d{9}[\dX]$")
# Publication languages are free-text Norwegian names, e.g. "norsk bokmål" or "Norsk (bokmål)"
LANGUAGE_NAME_LOCALE = Locale.parse("no")


class ForrigeBok(Metadata):
    __name__ = "ForrigeBok"
    __id__ = "forrigebok"
    DESCRIPTION = "Forrigebok (Biblioteksentralen)"
    META_URL = "https://forrigebok.no/"
    BOOK_URL = "https://nestebok.no/verk/"
    SEARCH_URL = "https://forrigebok.no/api/v2023-01-12/works"
    CONTACT_EMAIL_ENV = "FORRIGEBOK_CONTACT_EMAIL"
    MAX_QUERY_LENGTH = 50

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> list[MetaRecord] | None:
        if not self.active:
            return []

        # The API asks for a contact email. It comes from the environment rather than
        # current_user, because ingest auto-fetch searches without a logged-in user.
        contact_email = getenv(ForrigeBok.CONTACT_EMAIL_ENV, "").strip()
        if not contact_email:
            log.warning("Forrigebok needs a contact email; set %s to enable results.",
                        ForrigeBok.CONTACT_EMAIL_ENV)
            return []

        isbn = self._parse_isbn(query)
        if isbn:
            params = {"isbn": isbn}
        else:
            params = {"query": query.strip()[:ForrigeBok.MAX_QUERY_LENGTH]}

        try:
            response = requests.get(
                ForrigeBok.SEARCH_URL,
                params=params,
                headers={"client-identifier": f"Calibre-Web Automated ({contact_email})"},
                timeout=15,
            )
            response.raise_for_status()
        except requests.HTTPError as e:
            log.warning("Forrigebok search failed: HTTP %s", e.response.status_code)
            return []
        except requests.RequestException as e:
            log.warning("Forrigebok search failed: %s", e)
            return []

        results = []
        for work in response.json().get("works", []):
            results.append(self._parse_work(work, isbn, generic_cover, locale))
        return results

    @staticmethod
    def _parse_isbn(query: str) -> str | None:
        candidate = re.sub(r"[\s-]", "", query).upper()
        if ISBN_PATTERN.match(candidate):
            return candidate
        return None

    def _parse_work(
        self, work: dict, isbn: str | None, generic_cover: str, locale: str
    ) -> MetaRecord:
        metadata = work["simplifiedPresentationMetadata"]
        match = MetaRecord(
            id=work["id"],
            title=metadata["title"],
            authors=metadata.get("authors") or [],
            url=ForrigeBok.BOOK_URL + work["id"],
            source=MetaSourceInfo(
                id=self.__id__,
                description=ForrigeBok.DESCRIPTION,
                link=ForrigeBok.META_URL,
            ),
        )
        match.description = metadata.get("description") or ""
        match.cover = metadata.get("coverImage") or generic_cover
        match.tags = self._parse_tags(metadata)
        match.publishedDate = self._parse_date(metadata.get("originalYear"))
        match.identifiers = {"forrigebok": work["id"]}

        # A work lists editions in many languages; only an ISBN search tells which one is meant.
        edition = self._find_edition(work, isbn)
        if edition:
            match.identifiers["isbn"] = edition["isbn"]
            match.languages = self._parse_languages(edition.get("language"), locale)
            edition_date = self._parse_date(edition.get("datePublished"))
            if edition_date:
                match.publishedDate = edition_date
            if edition.get("coverImage"):
                match.cover = edition["coverImage"]
        return match

    @staticmethod
    def _find_edition(work: dict, isbn: str | None) -> dict | None:
        if not isbn:
            return None
        for publication in work.get("publications", []):
            if publication.get("isbn") == isbn:
                return publication
        return None

    @staticmethod
    def _parse_tags(metadata: dict) -> list[str]:
        tags = []
        for tag in (metadata.get("genre") or []) + (metadata.get("about") or []):
            if tag not in tags:
                tags.append(tag)
        return tags

    @staticmethod
    def _parse_date(year: str | None) -> str:
        if year and re.fullmatch(r"\d{4}", year):
            return f"{year}-01-01"
        return ""

    @staticmethod
    def _parse_languages(language_name: str | None, locale: str) -> list[str]:
        if not language_name:
            return []
        normalized = re.sub(r"[()]", "", language_name).lower()
        codes = get_language_code_from_name(LANGUAGE_NAME_LOCALE, [normalized])
        languages = []
        for code in codes:
            languages.append(get_language_name(locale, code))
        return languages
