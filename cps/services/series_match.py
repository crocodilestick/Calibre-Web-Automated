# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which series on Hardcover is this one, and which of its books come next?

Hardcover lists translations, box sets, split editions, bonus chapters and made-up entries beside
the real volumes, and puts one book in several series ("Light Bringer" is Red Rising 6 and Iron
Gold 3). So a series is recognised by the place its books have in it, and a next book has to be a
whole volume, with a title, after everything that is out.

Standard library only.
"""

import re
from collections import Counter
from datetime import date, timedelta

from . import wanted_match as match
from . import release_dates

STILL_NEWS = timedelta(days=60)  # a book that came out this recently still shows
ROUGH_AFTER = 2                  # years ahead: such dates are guesses, only their year is shown
_NO_TITLE = re.compile(r"\b(untitled|unnamed|unknown title|title tba|tba|tbd|to be announced)\b", re.IGNORECASE)
_NAME_NOISE = frozenset(("the", "a", "an", "series", "saga", "trilogy", "chronicles", "chronicle", "cycle", "sequence",
                         "novels", "books"))


def _name(text):
    found = match.words(text)
    return tuple(w for w in found if w not in _NAME_NOISE) or tuple(found)


def _place(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def same_book(owned, found):
    """Whether a Hardcover book is one the library has, under the same title. A translation isn't:
    Hardcover would announce the original, in a language these readers don't have the series in."""
    want, have = match.title_words(owned["title"]), match.title_words(found.get("title"))
    if want != have and want != match.title_words(str(found.get("title")).partition(":")[0]) \
            and have != match.title_words(owned["title"].partition(":")[0]):
        return False
    names = [c["author"]["name"] for c in found.get("contributions") or [] if c.get("author")]
    return bool(match.surnames(owned["authors"]) & match.surnames(names))


def _by_id(owned, found):
    """The library knows the book by Hardcover's id, and the title agrees at least in part
    ("Heartstopper #4", "Heartstopper: Volume 4"). With no word in common it is a translation."""
    words = set(match.title_words(owned["title"])) & set(match.title_words(found.get("title")))
    return bool(owned.get("hardcover_id") and owned["hardcover_id"] == found.get("id") and any(len(w) > 3 for w in words))


def find_series(name, owned, found):
    """The Hardcover id of a library series, or None. ``owned``: its books as {title, authors, index,
    hardcover_id}; ``found``: Hardcover books with their book_series."""
    votes, names = Counter(), {}
    for book in owned:
        seen = set()
        for other in found:
            sure = _by_id(book, other)
            if not sure and not same_book(book, other):
                continue
            for link in other.get("book_series") or []:
                series = link.get("series") or {}
                key = series.get("canonical_id") or series.get("id")
                if not key or key in seen:
                    continue
                named = _name(series.get("name")) == _name(name)
                placed = _place(link.get("position")) is not None and _place(link["position"]) == _place(book["index"])
                if named or placed:
                    seen.add(key)
                    names[key] = named
                    # A book known by its id, further on in the series, is enough by itself. The first
                    # one isn't: number 1 of a publisher's list is number 1 somewhere else too.
                    votes[key] += (4 if sure and _place(book["index"]) >= 2 else 2) * placed + 3 * named
    if not votes:
        return None
    best = votes.most_common()
    # Two series that fit equally well: neither is sure.
    if len(best) > 1 and best[0][1] == best[1][1]:
        return None
    # One book in the right place proves little when the series has another name.
    return best[0][0] if names[best[0][0]] or best[0][1] >= 4 else None


def _volume(link):
    """The volume number of a real, whole book, else None."""
    book, place = link.get("book") or {}, _place(link.get("position"))
    if place is None or place <= 0 or place != int(place):
        return None
    if link.get("compilation") or book.get("compilation") or book.get("is_partial_book") or book.get("canonical_id"):
        return None
    # "4-6" is a set, even where nobody marked it as one.
    return None if re.search(r"\d\s*[-–&,]\s*\d", str(link.get("details") or "")) else int(place)


# What Hardcover calls the people who wrote a book, beside translators, narrators and illustrators.
_WRITERS = ("author", "co-author", "primary author")


def next_books(links, today):
    """The volumes that come after everything that is out, one per number, as rows for
    cwa_series_news. ``links``: a series' book_series on Hardcover."""
    volumes = {}
    for link in links:
        place = _volume(link)
        if place is not None:
            readers = link["book"].get("users_count") or 0
            if place not in volumes or readers > volumes[place][0]:
                volumes[place] = (readers, link["book"])
    dated = {place: release_dates.parse(book.get("release_date")) for place, (__, book) in volumes.items()}
    out = max((p for p, (when, __) in dated.items() if when and when < today - STILL_NEWS), default=0)
    found = []
    for place in sorted(p for p in volumes if p > out):
        book, (when, rough) = volumes[place][1], dated[place]
        authors = [" ".join(c["author"]["name"].split()) for c in book.get("contributions") or []
                   if c.get("author") and str(c.get("contribution") or "author").strip().lower() in _WRITERS]
        title = " ".join(str(book.get("title") or "").split())
        if not title or not authors or _NO_TITLE.search(title):
            continue
        cover = (book.get("image") or {}).get("url")
        found.append({
            "provider_id": str(book["id"]), "title": title, "authors": list(dict.fromkeys(authors)), "position": place,
            "cover": cover if str(cover).startswith("https://") else None,
            "release_date": when.isoformat() if when else None,
            "date_rough": int(bool(when) and (rough or when.year >= today.year + ROUGH_AFTER)),
            "date_source": "hardcover" if when else None})
    return found


def better_date(news, records):
    """What another provider knows about an announced book's date, as changes to its row."""
    wanted = dict(news, series_index=news["position"], isbns=[], language=None)
    floor = date.fromisoformat(news["found"][:10]) - STILL_NEWS
    # It wasn't out when it was found, so an older date belongs to something else.
    records = [r for r in records if r.get("date") and r["date"] >= floor and not r["rough"]]
    when, rough, provider, __ = release_dates.for_book(wanted, records)
    if when is None or rough:
        return {}
    return {"release_date": when.isoformat(), "date_rough": 0, "date_source": provider}
