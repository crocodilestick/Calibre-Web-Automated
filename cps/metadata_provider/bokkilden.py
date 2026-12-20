# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

# Bokkilden has no public API documentation. This uses the JSON endpoints behind the
# Bokkilden mobile app; product data comes from Bokbasen, the Norwegian book trade database.
import json
import re
from typing import Callable, List, Optional

from babel import Locale

from cps import logger
from cps.isoLanguages import get_language_code_from_name, get_language_name
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata
from cps.services.bookshop_metadata import (
    BookshopSession, fetch_in_order, isbn10_to_isbn13, isbn_from_query
)

log = logger.create()

# Languages are Norwegian names; the two written forms of Norwegian are given without "norsk".
LANGUAGE_NAME_LOCALE = Locale.parse("no")
NORWEGIAN_WRITTEN_FORMS = {"bokmål": "norsk bokmål", "nynorsk": "norsk nynorsk"}


class Bokkilden(Metadata):
    __name__ = "Bokkilden"
    __id__ = "bokkilden"
    DESCRIPTION = "Bokkilden"
    META_URL = "https://www.bokkilden.no/"
    BASE_URL = "https://www.bokkilden.no"
    SEARCH_URL = "https://www.bokkilden.no/REST/sok.json"
    PRODUCT_URL = "https://www.bokkilden.no/REST/produktinfo.json"
    COVER_URL = "https://www.bokkilden.no/servlet/VisBildeServlet?produktId={}&width=1200&format=jpg"
    # The web shop ("AK", web medium); every request needs it.
    SHOP = {"butikkId": "AK", "mediumType": "W"}
    MAX_RESULTS = 5
    bookshop = BookshopSession(headers={"User-Agent": "Calibre-Web Automated", "Accept": "application/json"})

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        if not self.active or not query:
            return []

        isbn = isbn_from_query(query)
        if isbn:
            match = self._fetch_product({"isbn": isbn10_to_isbn13(isbn)}, generic_cover, locale)
            if match is None:
                return []
            return [match]

        # The app search leaves out e-books, but finds the printed editions of the same title.
        product_ids = self._search_product_ids(query.strip())
        if not product_ids:
            log.info("No Bokkilden results found for query: %s", query)
            return []
        return fetch_in_order(
            lambda product_id: self._fetch_product({"produktId": product_id}, generic_cover, locale),
            product_ids,
            Bokkilden.MAX_RESULTS,
        )

    def _search_product_ids(self, text: str) -> List[int]:
        data = self._call(Bokkilden.SEARCH_URL, {"soketekst": text}, self.bookshop.get_search)
        if data is None:
            return []
        product_ids = []
        for hit in data["sokeresultat"]:
            product_ids.append(hit["produktId"])
        return product_ids

    def _fetch_product(self, key: dict, generic_cover: str, locale: str) -> Optional[MetaRecord]:
        data = self._call(Bokkilden.PRODUCT_URL, key, self.bookshop.get_page)
        if data is None:
            return None
        match = BokkildenProduct(data["produktdetaljer"]["bokpost"], self).to_record(locale)
        # Without a cover the image URL still answers, with a placeholder picture.
        if not data["harProduktbilde"]:
            match.cover = generic_cover
        return match

    @staticmethod
    def _call(url: str, fields: dict, get: Callable) -> Optional[dict]:
        body = dict(Bokkilden.SHOP, **fields)
        response = get(url, params={"json": json.dumps(body)})
        if response is None:
            return None
        data = response.json()
        # Errors, including "no product with this ISBN", come back as HTTP 200 with status "feilet".
        if data["status"] != "OK":
            log.info("Bokkilden found nothing for %s: %s", fields, data.get("melding"))
            return None
        return data


class BokkildenProduct:
    def __init__(self, bokpost: dict, metadata: Bokkilden):
        self.bokpost = bokpost
        self.metadata = metadata

    def to_record(self, locale: str) -> MetaRecord:
        isbn = self.bokpost["isbn"]
        match = MetaRecord(
            id=isbn,
            title=self.bokpost["tittel"]["content"],
            authors=self._parse_authors(),
            url=Bokkilden.BASE_URL + self.bokpost["produktUrl"],
            source=MetaSourceInfo(
                id=self.metadata.__id__,
                description=Bokkilden.DESCRIPTION,
                link=Bokkilden.META_URL,
            ),
        )
        match.cover = Bokkilden.COVER_URL.format(self.bokpost["produktId"])
        match.description = self.bokpost.get("produktbeskrivelse") or ""
        match.publisher = self.bokpost.get("forlag")
        match.publishedDate = self._parse_date()
        match.rating = self._parse_rating()
        match.languages = self._parse_languages(locale)
        match.series, match.series_index = self._parse_series()
        match.tags = self._parse_tags()
        match.identifiers = {"isbn": isbn}
        return match

    @staticmethod
    def _as_list(value) -> list:
        # The data is converted from XML: one element gives an object, several give a list.
        if value is None:
            return []
        if isinstance(value, list):
            return value
        return [value]

    def _parse_authors(self) -> List[str]:
        people = self._as_list(self.bokpost.get("aktor"))
        authors = []
        for person in people:
            if person["rolle"] == "Forfatter" and person["navn"] not in authors:
                authors.append(person["navn"])
        if authors:
            return authors
        # Anthologies and similar have editors or other contributors but no author.
        for person in people:
            if person["rolle"] != "Oversetter" and person["navn"] not in authors:
                authors.append(person["navn"])
        return authors

    def _parse_date(self) -> str:
        year = self.bokpost.get("utgivelsesaar") or ""
        if re.fullmatch(r"\d{4}", year):
            return f"{year}-01-01"
        return ""

    def _parse_rating(self) -> int:
        rating = self.bokpost.get("snittrating")
        if not rating:
            return 0
        return int(round(float(rating)))

    def _parse_languages(self, locale: str) -> List[str]:
        name = (self.bokpost.get("spraak") or "").lower()
        if not name:
            return []
        name = NORWEGIAN_WRITTEN_FORMS.get(name, name)
        languages = []
        for code in get_language_code_from_name(LANGUAGE_NAME_LOCALE, [name]):
            languages.append(get_language_name(locale, code))
        return languages

    def _parse_series(self):
        series_list = self._as_list(self.bokpost.get("serie"))
        if not series_list:
            return None, 0
        series = series_list[0]
        number = re.match(r"\d+(?:[.,]\d+)?", series.get("serienummer") or "")
        index = float(number.group(0).replace(",", ".")) if number else 0
        return series["serietittel"]["content"], index

    def _parse_tags(self) -> List[str]:
        tags = []
        for subject in self._as_list(self.bokpost.get("thema")):
            code = subject["themaKode"]
            # Thema subject categories start with a letter, place qualifiers with "1";
            # other qualifiers (language, period, age, ...) are not useful as tags.
            is_subject_or_place = code[0].isalpha() or code.startswith("1")
            if is_subject_or_place and subject["content"] not in tags:
                tags.append(subject["content"])
        return tags
