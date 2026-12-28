# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""My reading: one person's own statistics, from their reading sessions.

GET /api/v1/reading-stats?zone=Europe/Berlin&tz=-60
PUT /api/v1/reading-stats/goal   {"books": 24} or {"books": null}

Hours come from ``reading_session`` (progress_syncing/sessions.py). A day counts for the streak
when a session, a reader opening or a highlight fell on it. Finished books follow the read
status, as in the recap. Days and hours are the reader's own: ``zone`` is an IANA name, ``tz``
(JavaScript's getTimezoneOffset) stands in when the server doesn't know it.

Only the signed-in user's data is read; nobody else, admins included, has a route to it.
"""

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import jsonify, request

from . import api_v1, api_error
from .recap import _MAX_TZ, longest_streak
from .serializers import author_name, cover_srcset, cover_url_for
from .. import calibre_db, db, logger, ub
from ..cw_login import current_user
from ..progress_syncing.models import ReadingSession
from ..progress_syncing.sessions import ensure_table
from ..usermanagement import login_required_if_no_ano

log = logger.create()

TOP_BOOKS = 8
TOP_TAGS = 8
MAX_GOAL = 1000


def reader_zone(name, tz_minutes):
    try:
        if name:
            return ZoneInfo(name)
    except Exception:  # unknown name, or no time zone data on this machine
        pass
    return timezone(-timedelta(minutes=max(-_MAX_TZ, min(_MAX_TZ, tz_minutes or 0))))


def _local(value, zone):
    return value.replace(tzinfo=timezone.utc).astimezone(zone)


def spread(started, ended, seconds, zone):
    """``[(day, hour, seconds)]`` in the reader's zone: a sitting past the hour or past midnight
    is shared out by the clock time it spent on each side."""
    span = (ended - started).total_seconds()
    if span <= 0:
        at = _local(started, zone)
        return [(at.date(), at.hour, seconds)]
    out = []
    at = started
    while at < ended:
        local = _local(at, zone)
        # To the next full hour. Zones off by half an hour have those at :30 UTC, which this follows.
        step = 3600 - (local.minute * 60 + local.second)
        until = min(ended, at + timedelta(seconds=step))
        out.append((local.date(), local.hour, seconds * (until - at).total_seconds() / span))
        at = until
    return out


def _month(day):
    return "{:%Y-%m}".format(day)


def _last_months(today, count=12):
    year, month = today.year, today.month
    out = []
    for __ in range(count):
        out.append("{:04d}-{:02d}".format(year, month))
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return out[::-1]


def shape_stats(today, sessions, active_days, finished_days, tags_of, zone):
    """The body from plain data, so the rules can be tested without a library.

    sessions: dicts with book_id, source, started, ended (naive UTC), seconds, timed.
    active_days: days with other signs of reading. finished_days: a day per finished book.
    tags_of: {book id: [tag, ...]} of the books the reader may see.
    """
    since = today - timedelta(days=364)
    days, sources, tags, months = Counter(), Counter(), Counter(), Counter()
    clock = [[0.0] * 24 for __ in range(7)]
    read_days = set()
    total = 0
    by_book = defaultdict(lambda: {"seconds": 0, "sittings": 0, "last": None})
    recent = 0
    for s in sessions:
        total += s["seconds"]
        if s["timed"]:
            parts = spread(s["started"], s["ended"], s["seconds"], zone)
        else:
            parts = [(_local(s["ended"], zone).date(), None, s["seconds"])]
        for day, hour, seconds in parts:
            read_days.add(day)
            months[_month(day)] += seconds
            if day < since:
                continue
            days[day] += seconds
            if hour is not None:
                clock[day.weekday()][hour] += seconds
        last_day = parts[-1][0]
        if last_day < since:
            continue
        recent += 1
        sources[s["source"]] += s["seconds"]
        if s["book_id"]:
            for tag in tags_of.get(s["book_id"], ()):
                tags[tag] += s["seconds"]
            book = by_book[s["book_id"]]
            book["seconds"] += s["seconds"]
            book["sittings"] += 1
            book["last"] = max(book["last"] or last_day, last_day)

    everything = {d for d in read_days | set(active_days) if d <= today}
    length, start, end = longest_streak(everything)
    current = 0
    day = today if today in everything else today - timedelta(days=1)
    while day in everything:
        current += 1
        day -= timedelta(days=1)

    finished = Counter(_month(d) for d in finished_days)
    monday = today - timedelta(days=today.weekday())
    week = [days[monday + timedelta(days=i)] for i in range(7)]
    # The same weekdays a week earlier, so a Tuesday isn't held against a whole week.
    before = sum(days[monday + timedelta(days=i - 7)] for i in range(today.weekday() + 1))
    year_days = {d: s for d, s in days.items() if s >= 1}
    return {
        "today": today.isoformat(),
        "from": since.isoformat(),
        "streak": {"current": current, "today": today in everything, "longest": length,
                   "from": start.isoformat() if start else None, "to": end.isoformat() if end else None},
        "week": {"days": [round(s) for s in week], "seconds": round(sum(week)), "before": round(before)},
        "days": {d.isoformat(): round(days[d])
                 for d in sorted(set(year_days) | {d for d in everything if d >= since})},
        "clock": [[round(s) for s in row] for row in clock],
        "months": [{"month": m, "seconds": round(months[m]), "finished": finished[m]} for m in _last_months(today)],
        "sources": [{"source": k, "seconds": v} for k, v in sources.most_common()],
        "tags": [{"name": k, "seconds": v}
                 for k, v in sorted(tags.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:TOP_TAGS]],
        "books": sorted(({"id": i, "seconds": b["seconds"], "sittings": b["sittings"], "last": b["last"].isoformat()}
                         for i, b in by_book.items()), key=lambda b: (-b["seconds"], b["id"])),
        "year_seconds": round(sum(days.values())),
        "sittings": recent,
        "total_seconds": total,
        "finished_this_year": sum(1 for d in finished_days if d.year == today.year),
    }


# ---------------------------------------------------------------------------- reading

def _sessions(user_id):
    ensure_table()
    rows = ub.session.query(ReadingSession.book_id, ReadingSession.source, ReadingSession.started,
                            ReadingSession.ended, ReadingSession.seconds, ReadingSession.timed) \
        .filter(ReadingSession.user_id == user_id)
    return [dict(zip(("book_id", "source", "started", "ended", "seconds", "timed"), row)) for row in rows]


def _utc_day(value, zone):
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace(" ", "T"))
        except ValueError:
            return None
    if value.tzinfo is not None:
        return value.astimezone(zone).date()
    return _local(value, zone).date()


def _active_days(user_id, zone):
    """Days a book was opened in the web reader or highlighted: reading from before sessions were kept."""
    found = set()
    try:
        from cwa_db import CWA_DB
        found.update(_utc_day(when, zone) for (when,) in CWA_DB().cur.execute(
            "SELECT timestamp FROM cwa_user_activity WHERE user_id = ? AND event_type = 'READ'", (user_id,)))
    except Exception as e:  # no cwa.db outside the image, or an old schema
        log.debug("Reading stats: no activity log: %s", e)
    try:
        from ..progress_syncing.models import ReaderAnnotation, ensure_reader_annotation_table
        ensure_reader_annotation_table(ub.session.get_bind())
        found.update(_utc_day(when, zone) for (when,) in ub.session.query(ReaderAnnotation.created).filter(
            ReaderAnnotation.user_id == user_id, ReaderAnnotation.deleted.is_(None)))
    except Exception as e:
        ub.session.rollback()
        log.debug("Reading stats: no highlights: %s", e)
    return found - {None}


def _finished_days(user_id, zone):
    rows = ub.session.query(ub.ReadBook.last_modified).filter(
        ub.ReadBook.user_id == user_id, ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED)
    return [d for (when,) in rows for d in [_utc_day(when, zone)] if d]


def _undated_kobo(user_id, dated):
    """Seconds a Kobo's totals hold beyond the sessions made from them: read before CWA kept sessions."""
    rows = (ub.session.query(ub.KoboReadingState.book_id, ub.KoboStatistics.spent_reading_minutes)
            .join(ub.KoboStatistics, ub.KoboStatistics.kobo_reading_state_id == ub.KoboReadingState.id)
            .filter(ub.KoboReadingState.user_id == user_id))
    return sum(max(0, (minutes or 0) * 60 - dated[book_id]) for book_id, minutes in rows)


def _visible_books(ids):
    books = {}
    for start in range(0, len(ids), 900):
        for book in (calibre_db.session.query(db.Books)
                     .filter(calibre_db.common_filters(allow_show_archived=True))
                     .filter(db.Books.id.in_(ids[start:start + 900]))):
            books[book.id] = book
    return books


def _goal(user):
    goal = user.get_view_property("reading", "goal")
    return goal if isinstance(goal, int) and 0 < goal <= MAX_GOAL else None


def _signed_in():
    return current_user.is_authenticated and not current_user.is_anonymous


@api_v1.route("/reading-stats")
@login_required_if_no_ano
def reading_stats():
    if not _signed_in():
        return api_error("unauthorized", "Sign in to see your reading", 401)
    user_id = int(current_user.id)
    zone = reader_zone(request.args.get("zone"), request.args.get("tz", 0, type=int))
    today = datetime.now(zone).date()
    sessions = _sessions(user_id)
    books = _visible_books(sorted({s["book_id"] for s in sessions if s["book_id"]}))
    body = shape_stats(today, sessions, _active_days(user_id, zone), _finished_days(user_id, zone),
                       {i: [t.name for t in b.tags] for i, b in books.items()}, zone)

    dated = Counter()
    for s in sessions:
        if s["source"] == "kobo" and s["book_id"]:
            dated[s["book_id"]] += s["seconds"]
    body["undated_seconds"] = _undated_kobo(user_id, dated)
    body["total_seconds"] += body["undated_seconds"]

    shown = [b for b in body["books"] if b["id"] in books][:TOP_BOOKS]
    for item in shown:
        book = books[item["id"]]
        item.update(title=book.title, authors=[author_name(a) for a in db._ordered_authors(book)],
                    cover_url=cover_url_for(book, "md"), cover_srcset=cover_srcset(book))
    body["books"] = shown
    body["goal"] = {"year": today.year, "books": _goal(current_user), "finished": body.pop("finished_this_year"),
                    "year_share": round((today - date(today.year, 1, 1)).days / 365, 3)}
    return jsonify(body)


@api_v1.route("/reading-stats/goal", methods=["PUT"])
@login_required_if_no_ano
def reading_goal():
    if not _signed_in():
        return api_error("unauthorized", "Sign in to set a goal", 401)
    body = request.get_json(silent=True)
    books = body.get("books") if isinstance(body, dict) else 0
    if books is not None and (isinstance(books, bool) or not isinstance(books, int) or not 1 <= books <= MAX_GOAL):
        return api_error("invalid_goal", "books must be a whole number from 1 to {}, or null".format(MAX_GOAL), 400)
    current_user.set_view_property("reading", "goal", books)
    return jsonify({"books": books})
