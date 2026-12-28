# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""When a book comes out, from the metadata providers, and when CWA looks for it.

Providers disagree: one gives an edition's date, another the book's first one, and some fill in
1 January when they only know the year. The earliest date wins, and a lone 1 January counts as
"some time that year" (``rough``).
"""

import re
from datetime import date, datetime, timedelta

from . import wanted_match as match

DAILY_FOR = timedelta(days=14)  # tries are daily this long, then weekly
CLOSE_TO_RELEASE = timedelta(days=14)  # the date is checked daily this close to it, else weekly
WEEK = timedelta(days=7)
HOUR = 6  # server time
TYPED, OUT = "typed", "out"  # date_source: a person typed it; a person says the book is already out

_DATE = re.compile(r"^(\d{4})(?:-(\d{1,2})(?:-(\d{1,2}))?)?(?:[T ].*)?$")


def parse(value):
    """(date, rough) for what a provider reports, or (None, False)."""
    found = _DATE.match(str(value or "").strip())
    if not found:
        return None, False
    year, month, day = (int(p) if p else None for p in found.groups())
    try:
        parsed = date(year, month or 1, day or 1)
    except ValueError:
        return None, False
    if not 1000 <= year <= 2100:
        return None, False
    return parsed, (parsed.month, parsed.day) == (1, 1)


def earliest(records):
    """The record whose date to believe, as (date, rough, record), or (None, False, None)."""
    dated = [(r["date"], r["rough"], r) for r in records if r.get("date")]
    # Two providers that agree on 1 January mean it.
    dated = [(d, rough and len({r["provider"] for other, __, r in dated if other == d}) < 2, r)
             for d, rough, r in dated]
    return min(dated, key=lambda x: (x[0].year, x[1], x[0]), default=(None, False, None))


def group(records):
    """Provider results put together per book, in the order they came."""
    books = {}
    for record in records:
        if not record["title"] or not record["authors"]:
            continue
        books.setdefault(match.key(record["title"], record["authors"]), []).append(record)
    out = []
    for same in books.values():
        when, rough, source = earliest(same)
        first = source or same[0]
        filled = {k: next((r[k] for r in [first] + same if r.get(k)), None)
                  for k in ("cover", "series", "series_index", "language")}
        out.append(dict(filled, title=first["title"], authors=first["authors"], provider=first["provider"],
                        provider_name=first["provider_name"], provider_id=first["provider_id"],
                        isbns=sorted({i for r in same for i in r["isbns"]}),
                        date=when, rough=rough))
    return out


def for_book(wanted, records):
    """What the providers say about a wanted book: (date, rough, provider id, isbns)."""
    same = [r for r in records
            if match.grade_book(wanted, r["title"], r["authors"], r["isbns"], r["series_index"])[0] == match.SURE
            and match.grade_language(wanted, r["language"])[0] != match.NO]
    when, rough, source = earliest(same)
    return when, rough, source["provider"] if source else None, sorted({i for r in same for i in r["isbns"]})


# ---- when to look -------------------------------------------------------------------

def morning(day):
    """HOUR o'clock on ``day``, server time."""
    return datetime(day.year, day.month, day.day, HOUR).astimezone()


def _date(wanted):
    return date.fromisoformat(wanted["release_date"]) if wanted.get("release_date") else None


def is_out(wanted, now):
    """Out, as far as anyone knows: the date has come, or a person said so."""
    day = _date(wanted)
    if day is None:
        return wanted.get("date_source") == OUT
    if wanted.get("date_rough"):
        return day.year < now.year
    return day <= now.date()


def first_try(wanted, now):
    """When to search first: on the morning of the release, or now when that has passed or isn't known."""
    day = _date(wanted)
    return max(now, morning(day)) if day else now


def next_try(wanted, now):
    """When to search again after a search that found nothing."""
    created = datetime.fromisoformat(wanted["created_at"].replace("Z", "+00:00")).astimezone().date()
    since = max(_date(wanted) or created, created)
    daily = is_out(wanted, now) and now.date() - since < DAILY_FOR
    return morning(now.date() + (timedelta(days=1) if daily else WEEK))


def next_check(wanted, now):
    """When to ask the providers for the date again; None when it is settled."""
    if wanted.get("date_source") in (TYPED, OUT) or is_out(wanted, now):
        return None
    day = _date(wanted)
    if day is None or wanted.get("date_rough"):
        return now + WEEK
    left = day - now.date()
    return now + (timedelta(days=1) if left <= CLOSE_TO_RELEASE else min(WEEK, left - CLOSE_TO_RELEASE))
