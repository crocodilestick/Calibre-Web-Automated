# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which series on Hardcover it is, and what comes next in it (cps/services/series_match.py).
The rows are shortened answers Hardcover gave on 26 December 2026."""

import importlib.util
import sys
import types
from datetime import date
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SERVICES = Path(__file__).resolve().parents[2] / "cps" / "services"
_pkg = types.ModuleType("series_under_test")
_pkg.__path__ = [str(SERVICES)]
sys.modules["series_under_test"] = _pkg
for _name in ("wanted_match", "release_dates", "series_match"):
    _spec = importlib.util.spec_from_file_location("series_under_test." + _name, SERVICES / (_name + ".py"))
    _module = importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name] = _module
    setattr(_pkg, _name, _module)
    _spec.loader.exec_module(_module)
sm = sys.modules["series_under_test.series_match"]

TODAY = date(2026, 12, 26)


def link(position, title, released=None, readers=10, author="A. Writer", details=None, compilation=False, **book):
    return {"series_id": 1, "position": position, "details": details or str(position), "compilation": compilation,
            "book": dict({"id": hash((position, title)) % 9999, "title": title, "release_date": released, "users_count": readers,
                          "canonical_id": None, "compilation": False, "is_partial_book": False, "image": {"url": "https://x.test/1.jpg"},
                          "contributions": [{"contribution": "Author", "author": {"name": author}},
                                            {"contribution": "Narrator", "author": {"name": "V. Oice"}}]}, **book)}


def nexts(*links):
    return [(b["position"], b["title"], b["release_date"], b["date_rough"]) for b in sm.next_books(links, TODAY)]


def test_the_volume_after_everything_that_is_out():
    assert nexts(link(10, "Stone and Sky", "2025-07-08"), link(9.2, "Tobi and Vani"), link(11, "In High Places", "2027-07-06", 2)) == [
        (11, "In High Places", "2027-07-06", 0)]
    found = sm.next_books([link(1, "In High Places", "2027-07-06")], TODAY)[0]
    assert found["authors"] == ["A. Writer"] and found["cover"] and found["date_source"] == "hardcover"


def test_the_role_may_be_missing():
    assert sm.next_books([link(1, "One", contributions=[{"contribution": None, "author": {"name": "A. Writer"}}])], TODAY)


def test_an_undated_entry_below_a_released_volume_is_no_news():
    assert nexts(link(4, "El Sistema de Scadrial"), link(7, "The Lost Metal", "2022-11-15"),
                 link(8, "Ghostbloods 1", "2028-12-01")) == [(8, "Ghostbloods 1", "2028-12-01", 1)]


@pytest.mark.parametrize("odd", [
    link(6, "Untitled", "2027-09-07"), link(6, "Untitled Stormlight Archive #6", "2031-12-01"),
    link(6, "Set", compilation=True), link(6, "Set", details="4-6"), link(5.1, "Bonus Chapter"),
    link(6, "Mistborn: História", canonical_id=5), link(6, "Half", is_partial_book=True), link(6, "Nobody's", contributions=[])])
def test_what_is_never_announced(odd):
    assert nexts(link(5, "Five", "2024-01-02"), odd) == []


def test_the_entry_most_people_have_wins():
    assert nexts(link(4, "La Thorn", readers=0), link(4, "The Thorn of Emberlain", readers=927)) == [
        (4, "The Thorn of Emberlain", None, 0)]


def test_guessed_dates_are_rough():
    assert nexts(link(3, "The Doors of Stone", "2030-01-01")) == [(3, "The Doors of Stone", "2030-01-01", 1)]
    assert nexts(link(3, "Soon", "2027-01-01")) == [(3, "Soon", "2027-01-01", 1)]


def test_a_book_that_just_came_out_still_shows():
    assert nexts(link(3, "Just Out", "2026-12-01")) == [(3, "Just Out", "2026-12-01", 0)]
    assert nexts(link(3, "Long Out", "2026-09-01")) == []


def book(title, author, *series):
    return {"title": title, "contributions": [{"author": {"name": author}}],
            "book_series": [{"position": p, "series": {"id": i, "name": n, "canonical_id": None}} for i, n, p in series]}


def own(title, author, index):
    return {"title": title, "authors": [author], "index": index, "hardcover_id": None}


BRINGER = book("Light Bringer", "Pierce Brown", (1033, "Red Rising Saga", 6), (195550, "Iron Gold", 3))
METAL = book("The Lost Metal", "Brandon Sanderson", (10825, "Wax & Wayne", 4), (5452, "The Mistborn Saga", 7), (5497, "The Cosmere", 27))


@pytest.mark.parametrize("name, owned, found, expected", [
    ("Red Rising", [own("Light Bringer", "Pierce Brown", 6)], [BRINGER], 1033),
    ("Iron Gold", [own("Light Bringer", "Pierce Brown", 3)], [BRINGER], 195550),
    ("Mistborn", [own("The Lost Metal", "Brandon Sanderson", 7)], [METAL], 5452),
    ("Wax and Wayne", [own("The Lost Metal", "Brandon Sanderson", 4)], [METAL], 10825),
    # Another name and one book: too little to go by.
    ("Best of 2023", [own("The Lost Metal", "Brandon Sanderson", 7)], [METAL], None),
    # Another writer's book of that title.
    ("Red Rising", [own("Light Bringer", "Somebody Else", 6)], [BRINGER], None),
    # A translation: Hardcover would announce the original.
    ("Red Rising", [own("Das dunkle Zeitalter", "Pierce Brown", 6)], [BRINGER], None),
])
def test_recognises_the_series(name, owned, found, expected):
    assert sm.find_series(name, owned, found) == expected



def test_the_id_counts_when_names_differ():
    heroes = dict(book("Heroes: The Greek Myths Reimagined", "Stephen Fry", (1122, "Stephen Fry's Great Mythology", 2)), id=463873)
    mine = dict(own("Heroes: The Greek Myths Reimagined", "Stephen Fry", 2), hardcover_id=463873)
    assert sm.find_series("Stephen Fry's Greek Myths", [mine], [heroes]) == 1122
    assert sm.find_series("Stephen Fry's Greek Myths", [dict(mine, hardcover_id=None)], [heroes]) is None
    first = dict(book("Dune", "Frank Herbert", (9, "Dune", 1)), id=5)
    assert sm.find_series("SF Masterworks", [dict(own("Dune", "Frank Herbert", 1), hardcover_id=5)], [first]) is None


def test_the_id_forgives_the_title_but_not_a_translation():
    volume = dict(book("Heartstopper: Volume Four", "Alice Oseman", (3, "Heartstopper", 4)), id=549811)
    assert sm.find_series("Heartstopper", [dict(own("Heartstopper #4", "Alice Oseman", 4), hardcover_id=549811)], [volume]) == 3
    bringer = dict(BRINGER, id=8)
    assert sm.find_series("Red Rising", [dict(own("Das dunkle Zeitalter", "Pierce Brown", 6), hardcover_id=8)], [bringer]) is None


def test_names_without_extra_spaces():
    assert sm.next_books([link(1, "Final  Cut", author="Amy     James")], TODAY)[0]["authors"] == ["Amy James"]


NEWS = {"title": "In High Places", "authors": ["Ben Aaronovitch"], "position": 11, "found": "2026-12-26T00:00:00Z"}


def record(when, title="In High Places", author="Ben Aaronovitch", rough=False):
    return {"title": title, "authors": [author], "date": when and date.fromisoformat(when), "rough": rough, "isbns": [],
            "series_index": None, "language": None, "provider": "itunes"}


def test_the_shop_date_counts():
    assert sm.better_date(NEWS, [record("2027-07-08")]) == {"release_date": "2027-07-08", "date_rough": 0, "date_source": "itunes"}


@pytest.mark.parametrize("records", [
    [], [record(None)], [record("2027-01-01", rough=True)], [record("2005-01-10")],
    [record("2027-07-08", author="Harry Turtledove")], [record("2027-07-08", title="Die magische Verschwörung")]])
def test_dates_that_belong_to_something_else(records):
    assert sm.better_date(NEWS, records) == {}
