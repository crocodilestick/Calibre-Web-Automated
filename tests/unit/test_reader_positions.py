# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Web reader CFI <-> KOReader XPointer conversion against real device positions.

Each fixture pairs a position KOReader recorded on a device with the CFI
foliate-js produces in Chromium for the same place (word starts in Alice,
page starts in Metamorphosis).
"""

import json
from pathlib import Path

import pytest

from cps.progress_syncing.positions import cfi_to_xpointer, xpointer_to_cfi

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "positions"
BOOKS = ["alice-pg11", "metamorphosis-221"]


def _positions(book):
    return json.loads((FIXTURES / f"{book}.positions.json").read_text())["positions"]


@pytest.mark.parametrize("book", BOOKS)
def test_xpointer_to_foliate_cfi(book):
    epub = FIXTURES / f"{book}.epub"
    for pos in _positions(book):
        assert xpointer_to_cfi(epub, pos["xpointer"]) == pos["cfi"], pos


@pytest.mark.parametrize("book", BOOKS)
def test_foliate_cfi_to_xpointer(book):
    epub = FIXTURES / f"{book}.epub"
    for pos in _positions(book):
        assert cfi_to_xpointer(epub, pos["cfi"]) == pos["xpointer"], pos


def test_range_cfi_converts_its_start():
    epub = FIXTURES / "alice-pg11.epub"
    pos = _positions("alice-pg11")[5]
    parent, _, local = pos["cfi"][len("epubcfi("):-1].partition("!")
    steps = local.split("/")
    ranged = f"epubcfi({parent}!{'/'.join(steps[:-1])},/{steps[-1]},/{steps[-1]}9)"
    assert cfi_to_xpointer(epub, ranged) == pos["xpointer"]


def test_range_from_element_start_converts_to_its_first_text():
    # foliate reports a page that begins at a paragraph as "<p>,,/1:<end>"
    epub = FIXTURES / "alice-pg11.epub"
    xp = cfi_to_xpointer(epub, "epubcfi(/6/22!/4/2[pgepubid00011]/186,,/1:122)")
    assert xp == "/body/DocFragment[11]/body/div/p[92]/text().0"


@pytest.mark.parametrize("bad", [
    "", "epubcfi()", "epubcfi(/6/4)", "epubcfi(/6/999!/4/2/1:0)", "epubcfi(/6/4!/4/999/1:0)",
    "not a cfi", "epubcfi(/6/4!/4/2/1:999999)",
])
def test_unplaceable_cfi_is_refused(bad):
    assert cfi_to_xpointer(FIXTURES / "alice-pg11.epub", bad) is None


@pytest.mark.parametrize("bad", [
    "", "/body/DocFragment[999]/body/p/text().0", "/body/DocFragment[2]/body/nope/text().0",
    "/body/DocFragment[2]/body/div[1]/h2/text().99999", "12",
])
def test_unplaceable_xpointer_is_refused(bad):
    assert xpointer_to_cfi(FIXTURES / "alice-pg11.epub", bad) is None


def test_missing_file_is_refused(tmp_path):
    assert xpointer_to_cfi(tmp_path / "missing.epub", "/body/DocFragment[2]/body/p/text().0") is None


# Highlights KOReader made on a device: start and end XPointers to one range CFI and back.

def _device_highlights():
    return json.loads((FIXTURES / "alice-pg11.koreader-annotations.json").read_text())["annotations"]


def test_device_highlights_round_trip_as_ranges():
    from cps.progress_syncing.positions import cfi_range_to_xpointers, xpointers_to_cfi_range
    epub = FIXTURES / "alice-pg11.epub"
    expected = [
        "epubcfi(/6/10!/4/2[pgepubid00005]/76,/1:1,/3:18)",
        "epubcfi(/6/10!/4/2[pgepubid00005]/78,/1:1,/1:29)",
        # across two paragraphs: the common parent is the chapter's div
        "epubcfi(/6/10!/4/2[pgepubid00005],/78/1:108,/80/1:27)",
    ]
    for item, cfi in zip(_device_highlights(), expected):
        assert xpointers_to_cfi_range(epub, item["pos0"], item["pos1"]) == cfi
        assert cfi_range_to_xpointers(epub, cfi) == (item["pos0"], item["pos1"])


def test_range_helpers_refuse_what_they_cannot_place():
    from cps.progress_syncing.positions import cfi_range_to_xpointers, xpointers_to_cfi_range
    epub = FIXTURES / "alice-pg11.epub"
    assert cfi_range_to_xpointers(epub, "epubcfi(/6/10!/4/2/78/1:5)") is None  # a point
    assert cfi_range_to_xpointers(epub, "not a cfi") is None
    assert xpointers_to_cfi_range(epub, "/body/DocFragment[5]/body/div/p[37]/text().1",
                                  "/body/DocFragment[6]/body/div/p[2]/text().4") is None  # two chapters
    assert xpointers_to_cfi_range(epub, "/body/DocFragment[5]/body/nope", "/body/DocFragment[5]/body/nope") is None
