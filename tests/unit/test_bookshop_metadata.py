# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from cps.services.Metadata import MetaSourceInfo
from cps.services.bookshop_metadata import (
    SchemaOrgBook, isbn13_to_isbn10, isbn_from_query, parse_french_date
)

SOURCE = MetaSourceInfo(id="test", description="Test", link="")


def test_isbn_from_query_accepts_prefix_and_dashes():
    assert isbn_from_query("isbn: 978-2-266-32048-1") == "9782266320481"
    assert isbn_from_query("Dune Frank Herbert") is None


def test_isbn13_to_isbn10_only_for_978():
    assert isbn13_to_isbn10("9782266320481") == "2266320483"
    assert isbn13_to_isbn10("9791092982770") is None


def test_parse_french_date():
    assert parse_french_date("26 août 2021") == "2021-08-26"
    assert parse_french_date("1er janvier 2020") == "2020-01-01"
    assert parse_french_date("29/05/2013") == "2013-05-29"
    assert parse_french_date("Pocket, 2022") == "2022-01-01"


def test_schema_org_book_from_html_to_record():
    page = """<script type="application/ld+json">{"@type": "Book", "name": "Dune Tome 2 : Le Messie de Dune",
    "author": [{"name": "Frank Herbert"}], "publisher": {"name": "Pocket"}, "datePublished": "2021-08-26",
    "isbn": "9782266320498", "image": "https://example.org/cover.jpg", "inLanguage": "fr",
    "aggregateRating": {"ratingValue": "4.6"}}</script>"""

    match = SchemaOrgBook.from_html(page).to_record(SOURCE, "https://example.org/book", "generic.svg", "en")

    assert match.title == "Dune Tome 2 : Le Messie de Dune"
    assert match.authors == ["Frank Herbert"]
    assert match.publisher == "Pocket"
    assert match.publishedDate == "2021-08-26"
    assert match.identifiers == {"isbn": "9782266320498"}
    assert match.cover == "https://example.org/cover.jpg"
    assert match.rating == 5
    assert match.languages == ["French"]
    assert (match.series, match.series_index) == ("Dune", 2.0)


def test_schema_org_book_ignores_other_types():
    assert SchemaOrgBook.from_html('<script type="application/ld+json">{"@type": "Organization"}</script>') is None
