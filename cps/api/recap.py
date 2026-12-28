# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

""""Your year in books": a per-user recap built only from data CWA already keeps.

GET /api/v1/recap?year=2026&tz=-60
GET /api/v1/recap/teaser?tz=-60   {year, count} in recap season (December and January), else {year: null}

Sources, and what each can honestly say:

* read status (book_read_link): a book counts as finished in the year its status was last
  set to read. A bulk "mark as read" of old books therefore counts them in that year.
* activity log (cwa.db cwa_user_activity): reader opens, downloads and sends, one row each.
* highlights and bookmarks (reader_annotation.created), from the web reader, KOReader,
  Readest and Kobo.
* Kobo statistics: minutes spent per book, cumulative, only for books a Kobo synced.
* calibre 9 page counts, when the library has them.

Days are bucketed in the reader's time zone: `tz` is JavaScript's getTimezoneOffset()
(minutes behind UTC). Only the signed-in user's own data is read, and only books they
may see (the usual tag, language and archive filters).
"""

from collections import Counter
from datetime import date, datetime, timedelta, timezone

from flask import jsonify, request

from . import api_v1, api_error
from .page_counts import page_counts
from .serializers import author_name, cover_srcset, cover_url_for
from .. import calibre_db, db, logger, ub
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano

log = logger.create()

TOP_AUTHORS = 5
TOP_TAGS = 8
_ACTIVITY_EVENTS = ("READ", "DOWNLOAD", "EMAIL")
_MAX_TZ = 14 * 60


def _utc(value):
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00").replace(" ", "T"))
        except ValueError:
            return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def local_day(value, tz_minutes):
    """The reader's calendar day for a stored UTC time."""
    value = _utc(value)
    if value is None:
        return None
    return (value - timedelta(minutes=tz_minutes)).date()


def longest_streak(days):
    """(length, first day, last day) of the longest run of consecutive days."""
    best = (0, None, None)
    run_start = previous = None
    for day in sorted(set(days)):
        if previous is not None and day - previous == timedelta(days=1):
            pass
        else:
            run_start = day
        previous = day
        length = (day - run_start).days + 1
        if length > best[0]:
            best = (length, run_start, day)
    return best


def _top(counter, limit):
    return [{"name": name, "count": count}
            for name, count in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:limit]]


def shape_recap(year, books, activity_days, highlight_days, kobo_minutes):
    """The response body from plain data, so the rules can be tested without a library.

    books: dicts with id, title, authors, tags, series, series_index, language, pages,
           published (year or None), finished (date), cover_url, cover_srcset.
    activity_days / highlight_days: local dates of every event in the year (repeats kept).
    """
    books = sorted(books, key=lambda b: (b["finished"], b["title"].lower()))
    months = [0] * 12
    pages_by_month = [0] * 12
    authors, tags, series, languages = Counter(), Counter(), Counter(), Counter()
    for book in books:
        month = book["finished"].month - 1
        months[month] += 1
        pages_by_month[month] += book["pages"] or 0
        authors.update(set(book["authors"]))
        tags.update(set(book["tags"]))
        if book["series"]:
            series[book["series"]] += 1
        if book["language"]:
            languages[book["language"]] += 1

    activity_months = [0] * 12
    for day in activity_days:
        activity_months[day.month - 1] += 1

    finish_days = [b["finished"] for b in books]
    every_day = Counter(activity_days) + Counter(highlight_days) + Counter(finish_days)
    active = set(every_day)
    streak, streak_from, streak_to = longest_streak(active)
    weekdays = Counter(d.weekday() for d in finish_days + list(activity_days))

    with_pages = [b for b in books if b["pages"]]
    with_year = [b for b in books if b["published"]]

    def card(book):
        if book is None:
            return None
        return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in book.items() if k != "tags"}

    busiest = max(range(12), key=lambda m: (months[m], activity_months[m])) if any(months) or any(
        activity_months) else None
    return {
        "year": year,
        "finished": {
            "count": len(books),
            "pages": sum(b["pages"] for b in with_pages),
            "pages_known": len(with_pages),
            "books": [card(b) for b in books],
        },
        "months": months,
        "pages_by_month": pages_by_month,
        "activity_months": activity_months,
        "busiest_month": busiest,
        "busiest_weekday": weekdays.most_common(1)[0][0] if weekdays else None,
        "top_authors": _top(authors, TOP_AUTHORS),
        "authors_count": len(authors),
        "top_tags": _top(tags, TOP_TAGS),
        "series": _top(series, 50),
        "languages": _top(languages, 10),
        "longest": card(max(with_pages, key=lambda b: b["pages"]) if with_pages else None),
        "shortest": card(min(with_pages, key=lambda b: b["pages"]) if len(with_pages) > 1 else None),
        "oldest": card(min(with_year, key=lambda b: b["published"]) if with_year else None),
        "first": card(books[0] if books else None),
        "last": card(books[-1] if len(books) > 1 else None),
        "active_days": len(active),
        "calendar": {day.isoformat(): count for day, count in sorted(every_day.items())},
        "streak": {
            "days": streak,
            "from": streak_from.isoformat() if streak_from else None,
            "to": streak_to.isoformat() if streak_to else None,
        },
        "highlights": len(highlight_days),
        "kobo_minutes": kobo_minutes or None,
    }


# ---------------------------------------------------------------------------- reading

def _window(year, tz_minutes):
    """UTC bounds that cover the whole local year, widened by a day to be safe."""
    start = datetime(year, 1, 1) - timedelta(days=1)
    end = datetime(year + 1, 1, 1) + timedelta(days=1)
    return start, end


def _finished(user_id, year, tz_minutes):
    start, end = _window(year, tz_minutes)
    rows = (ub.session.query(ub.ReadBook.book_id, ub.ReadBook.last_modified)
            .filter(ub.ReadBook.user_id == user_id,
                    ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED,
                    ub.ReadBook.last_modified >= start, ub.ReadBook.last_modified < end)
            .all())
    found = {}
    for book_id, when in rows:
        day = local_day(when, tz_minutes)
        if day and day.year == year:
            found[book_id] = day
    return found


def _finish_years(user_id, tz_minutes):
    rows = (ub.session.query(ub.ReadBook.last_modified)
            .filter(ub.ReadBook.user_id == user_id,
                    ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED)
            .all())
    return sorted({d.year for (when,) in rows for d in [local_day(when, tz_minutes)] if d}, reverse=True)


def _book_cards(finished):
    if not finished:
        return []
    ids = list(finished)
    books = []
    for start in range(0, len(ids), 900):
        books.extend(calibre_db.session.query(db.Books)
                     .filter(calibre_db.common_filters(allow_show_archived=True))
                     .filter(db.Books.id.in_(ids[start:start + 900]))
                     .all())
    pages = page_counts([b.id for b in books])
    cards = []
    for book in books:
        series = (book.series or [None])[0]
        language = (book.languages or [None])[0]
        pubdate = getattr(book, "pubdate", None)
        published = pubdate.year if pubdate and pubdate.year > 101 else None
        cards.append({
            "id": book.id,
            "title": book.title,
            "authors": [author_name(a) for a in db._ordered_authors(book)],
            "tags": [t.name for t in book.tags],
            "series": series.name if series else None,
            "series_index": book.series_index if series else None,
            "language": language.lang_code if language else None,
            "pages": pages.get(book.id),
            "published": published,
            "finished": finished[book.id],
            "cover_url": cover_url_for(book, "md"),
            "cover_srcset": cover_srcset(book),
        })
    return cards


def _activity_days(user_id, year, tz_minutes):
    start, end = _window(year, tz_minutes)
    days = []
    try:
        from cwa_db import CWA_DB
        cwa_db = CWA_DB()
        marks = ", ".join("?" for _ in _ACTIVITY_EVENTS)
        rows = cwa_db.cur.execute(
            f"SELECT timestamp FROM cwa_user_activity WHERE user_id = ? AND event_type IN ({marks}) "
            "AND timestamp >= ? AND timestamp < ?",
            (user_id, *_ACTIVITY_EVENTS, start.strftime("%Y-%m-%d %H:%M:%S"),
             end.strftime("%Y-%m-%d %H:%M:%S"))).fetchall()
        days = [d for (when,) in rows for d in [local_day(when, tz_minutes)] if d and d.year == year]
    except Exception as e:  # no cwa.db outside the image, or an old schema
        log.debug("Recap: no activity log: %s", e)
    started = (ub.session.query(ub.ReadBook.last_time_started_reading)
               .filter(ub.ReadBook.user_id == user_id,
                       ub.ReadBook.last_time_started_reading >= start,
                       ub.ReadBook.last_time_started_reading < end)
               .all())
    days.extend(d for (when,) in started for d in [local_day(when, tz_minutes)] if d and d.year == year)
    return days


def _highlight_days(user_id, year, tz_minutes):
    start, end = _window(year, tz_minutes)
    try:
        from ..progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
        ensure_reader_annotation_table(ub.session.get_bind())
        from ..progress_syncing.highlights import without_synced_copies
        rows = (ub.session.query(ReaderAnnotation)
                .filter(ReaderAnnotation.user_id == user_id, ReaderAnnotation.kind == "highlight",
                        ReaderAnnotation.deleted.is_(None),
                        ReaderAnnotation.created >= start, ReaderAnnotation.created < end)
                .all())
        rows = without_synced_copies(user_id, rows)
    except Exception as e:
        log.debug("Recap: no highlights: %s", e)
        return []
    return [d for a in rows for d in [local_day(a.created, tz_minutes)] if d and d.year == year]


def _kobo_minutes(user_id, year):
    start, end = datetime(year, 1, 1), datetime(year + 1, 1, 1)
    rows = (ub.session.query(ub.KoboStatistics.spent_reading_minutes)
            .join(ub.KoboReadingState, ub.KoboStatistics.kobo_reading_state_id == ub.KoboReadingState.id)
            .filter(ub.KoboReadingState.user_id == user_id,
                    ub.KoboStatistics.last_modified >= start, ub.KoboStatistics.last_modified < end)
            .all())
    return sum(m or 0 for (m,) in rows)


@api_v1.route("/recap")
@login_required_if_no_ano
def recap():
    if not current_user.is_authenticated or current_user.is_anonymous:
        return api_error("unauthorized", "Sign in to see your year in books", 401)
    tz_minutes = max(-_MAX_TZ, min(_MAX_TZ, request.args.get("tz", 0, type=int) or 0))
    today = local_day(datetime.now(timezone.utc), tz_minutes)  # still last year in parts of the world
    year = request.args.get("year", today.year, type=int)
    if year is None or not 1970 <= year <= today.year + 1:
        return api_error("invalid_year", "year must be a four-digit year", 400)
    user_id = int(current_user.id)

    finished = _finished(user_id, year, tz_minutes)
    body = shape_recap(year, _book_cards(finished), _activity_days(user_id, year, tz_minutes),
                       _highlight_days(user_id, year, tz_minutes), _kobo_minutes(user_id, year))
    years = set(_finish_years(user_id, tz_minutes))
    years.add(today.year)
    body["years"] = sorted(years, reverse=True)
    body["user"] = {"name": current_user.name}
    return jsonify(body)


def season_year(today):
    """The year a recap banner offers: this year in December, last year in January, else None."""
    if today.month == 12:
        return today.year
    if today.month == 1:
        return today.year - 1
    return None


@api_v1.route("/recap/teaser")
@login_required_if_no_ano
def recap_teaser():
    """Cheap check for the library banner: is there a recap worth showing right now?"""
    if not current_user.is_authenticated or current_user.is_anonymous:
        return jsonify({"year": None, "count": 0})
    tz_minutes = max(-_MAX_TZ, min(_MAX_TZ, request.args.get("tz", 0, type=int) or 0))
    today = (datetime.now(timezone.utc) - timedelta(minutes=tz_minutes)).date()
    year = season_year(today)
    if year is None:
        return jsonify({"year": None, "count": 0})
    ids = list(_finished(int(current_user.id), year, tz_minutes))
    count = 0
    for start in range(0, len(ids), 900):
        count += (calibre_db.session.query(db.Books.id)
                  .filter(calibre_db.common_filters(allow_show_archived=True))
                  .filter(db.Books.id.in_(ids[start:start + 900]))
                  .count())
    return jsonify({"year": year, "count": count})
