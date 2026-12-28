# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Tells people when the next book in a series they own is announced.

Once a week CWA asks Hardcover what comes next in the library's series and keeps the answers in
cwa.db (scripts/cwa_series_news.py); Apple Books then checks the dates, one book at a time. Nothing
is downloaded: a person puts a book on their Upcoming list (cps/api/upcoming.py), or says they
aren't interested.

What a person sees depends on their books: the lowest announced volume above the newest one they
have, for every series, only those they read from, or only those they follow. Books that were
already announced when CWA first looked at a series are listed, but aren't news and send no message.

start_worker() runs the check in the leader web worker. It needs a Hardcover token for the server.
"""

import threading
import time
from datetime import date, datetime, timedelta, timezone

from flask import jsonify, request
from sqlalchemy.orm.attributes import flag_modified

import cwa_external_downloads as downloads
import cwa_series_news as store
import cwa_wanted_books as books

from . import api_v1, api_error
from . import upcoming
from .serializers import author_name
from .. import book_filter, calibre_db, config, db, libraries, logger, ub
from ..cw_login import current_user
from ..services import hardcover_ids, release_dates, series_match
from ..services import wanted_match as match
from ..usermanagement import login_required_if_no_ano

log = logger.create()

WHICH = ("all", "read", "follow")
WEEK = timedelta(days=7)
RETRY = timedelta(hours=6)       # after Hardcover gave no answer
LOOK_AGAIN = timedelta(days=30)  # for a series Hardcover didn't know
TICK_SECONDS = 30
BOOKS_ASKED = 3                  # of each series, to recognise it by
PER_REQUEST = 100                # titles or ids
SERIES_PER_REQUEST = 25
REQUEST_GAP = 1.2                # seconds; Hardcover allows 60 requests a minute
KEEP_LEFT = 300                  # of the day's requests, for everything else that uses Hardcover


# ---------------------------------------------------------------------------
# The weekly check
# ---------------------------------------------------------------------------

def _provider(provider_id):
    """A metadata provider, if it is on."""
    from ..metadata_helper import _parse_metadata_providers_enabled, metadata_providers
    from cwa_db import CWA_DB
    enabled = _parse_metadata_providers_enabled(CWA_DB().get_cwa_settings().get("metadata_providers_enabled", "{}"))
    return next((p for p in metadata_providers if p.__id__ == provider_id and p.active
                 and enabled.get(provider_id, True)), None)


def _hardcover():
    """(provider, None), or (None, why CWA can't ask Hardcover): "off" or "token"."""
    provider = _provider("hardcover")
    if provider is None:
        return None, "off"
    return (provider, None) if provider.server_token() else (None, "token")


class NoAnswer(Exception):
    pass


def _asked(provider, call, *args):
    """One polite request to Hardcover."""
    if provider.daily_left is not None and provider.daily_left < KEEP_LEFT:
        provider.daily_left = None  # asked again at the next try, when the day may be over
        raise NoAnswer("Hardcover's requests for today are nearly used up")
    found = call(*args)
    if provider.last_error:
        raise NoAnswer(provider.last_error)
    time.sleep(REQUEST_GAP)
    return found


def _library_series():
    """{series id: name} of every series that has a book."""
    return dict(calibre_db.session.query(db.Series.id, db.Series.name).join(db.books_series_link).distinct().all())


def _owned(series_ids):
    """{series id: its newest books, as series_match wants them}, without the ones that wait for review."""
    out = {}
    ids = sorted(series_ids)
    for start in range(0, len(ids), 200):
        found = (calibre_db.session.query(db.books_series_link.c.series, db.Books)
                 .join(db.Books, db.Books.id == db.books_series_link.c.book)
                 .filter(db.books_series_link.c.series.in_(ids[start:start + 200]), db.CalibreDB.not_held())
                 .order_by(db.Books.series_index.desc(), db.Books.id).all())
        for series_id, book in found:
            mine = out.setdefault(series_id, [])
            if len(mine) < BOOKS_ASKED:
                hardcover_id = next((i.val for i in book.identifiers if i.type == "hardcover-id" and str(i.val).isdigit()), None)
                mine.append({"title": book.title, "authors": [author_name(a) for a in book.authors],
                             "index": book.series_index, "hardcover_id": int(hardcover_id) if hardcover_id else None})
    return out


def _chunks(items, size):
    items = sorted(items)
    return [items[i:i + size] for i in range(0, len(items), size)]


def _recognise(provider, names):
    """Find these library series on Hardcover: {series id: Hardcover's id or None}."""
    owned = _owned(names)
    found = []
    ids = {b["hardcover_id"] for mine in owned.values() for b in mine if b["hardcover_id"]}
    for chunk in _chunks(ids, PER_REQUEST):
        found += _asked(provider, provider.series_of, chunk, [], [])
    matches = {i: series_match.find_series(names[i], owned.get(i, []), found) for i in names}
    # The rest by title.
    rest = [i for i in names if matches[i] is None and owned.get(i)]
    for start in range(0, len(rest), 25):
        titles, authors, some = set(), set(), rest[start:start + 25]
        for book in (b for i in some for b in owned[i]):
            titles |= {t for t in (book["title"], book["title"].partition(":")[0].strip()) if t}
            titles |= {t.replace("'", "’") for t in titles}
            authors |= hardcover_ids.author_spellings(book["authors"])
        listed = _asked(provider, provider.series_of, [], sorted(titles), sorted(authors))
        matches.update({i: series_match.find_series(names[i], owned[i], listed) for i in some})
    return matches


def check_series():
    """Ask Hardcover what comes next in every series of the library. Raises NoAnswer; what was
    stored until then stays, and the next try goes on from there."""
    provider, why = _hardcover()
    if provider is None:
        return why
    names = _library_series()
    store.sync(names)
    now = datetime.now(timezone.utc)
    known = store.series()
    ago = store.stamp(now - LOOK_AGAIN)
    unknown = {i: names[i] for i, s in known.items()
               if s["looked_up"] is None or (s["hardcover_id"] is None and s["looked_up"] < ago)}
    for some in _chunks(unknown, 200):
        store.set_match(_recognise(provider, {i: unknown[i] for i in some}))
    due = store.stamp(now - WEEK + RETRY)
    by_id = {}
    for series_id, s in store.series().items():
        if s["hardcover_id"] and (s["checked"] is None or s["checked"] < due):
            by_id.setdefault(s["hardcover_id"], []).append(series_id)
    for some in _chunks(by_id, SERIES_PER_REQUEST):
        links = {}
        for link in _asked(provider, provider.series_books, some):
            links.setdefault(link["series_id"], []).append(link)
        for hardcover_id in some:
            listed = series_match.next_books(links.get(hardcover_id, []), date.today())
            for series_id in by_id[hardcover_id]:
                store.store(series_id, listed)
    return None


def check_date(news):
    """Ask Apple Books for one announced book's date. Returns False when it gave no answer."""
    from ..metadata_helper import _search
    provider = _provider("itunes")
    records = []
    if provider is not None:
        found, answered = _search(provider, " ".join([news["title"]] + news["authors"][:1]))
        if not answered:
            return False
        records = upcoming._records(provider, found)
    store.date_checked(news["id"], series_match.better_date(news, records))
    return True


def run_due():
    """One step of the week's work: the check, then a date per tick, then the messages."""
    now = datetime.now(timezone.utc)
    if (store.state("next") or "") <= store.stamp(now):
        try:
            why = check_series()
        except NoAnswer as exc:
            log.info("Could not look for new books in the library's series: %s", exc)
            store.set_state("problem", "answer")
            store.set_state("next", store.stamp(now + RETRY))
            return
        store.set_state("problem", why)
        store.set_state("next", store.stamp(now + (RETRY if why else WEEK)))
        if why is None:
            store.set_state("last", store.stamp(now))
            store.set_state("tell", "1")
        return
    if store.state("problem") in ("off", "token") and _hardcover()[1] is None:
        store.set_state("next", store.stamp(now))  # somebody just added the token
        return
    waiting = store.undated_check(store.state("last") or "")
    if waiting:
        if check_date(waiting):
            return
        # Apple Books doesn't answer. After a day the messages go out without it.
        if (store.state("last") or "") > store.stamp(now - timedelta(days=1)):
            return
        store.date_checked(waiting["id"])
        return
    if store.state("tell"):
        store.set_state("tell", None)
        tell_people(store.untold())


def tell_people(news):
    """One message each, about the news in the series they hear about."""
    if not news:
        return 0
    from ..services import notifications
    from ..services import notification_events as events
    fresh, sent = {n["id"] for n in news}, 0
    for user in ub.session.query(ub.User).filter(ub.User.notifications.isnot(None)).all():
        if not upcoming.may_wait(user) or not notifications.user_services(user):
            continue
        try:
            mine = [n for n in list_news(user) if n["id"] in fresh]
            if mine:
                sent += notifications.tell(user, "series", {"link": "/upcoming", "list": lambda mine=mine: (
                    events.listed([events.series_line(n) for n in mine], len(mine), MOST_LINES))})
        except Exception as exc:  # noqa: BLE001 - one person's trouble must not keep the message from the rest
            ub.session.rollback()
            log.warning("Could not tell %s about their series: %s", user.name, exc)
    return sent


MOST_LINES = 10
_worker = None


def start_worker(app):
    """Run run_due() in this process while it leads the web workers."""
    global _worker
    if _worker is not None and _worker.is_alive():
        return _worker
    from ..services import scheduler_leader

    def loop():
        while True:
            time.sleep(TICK_SECONDS)
            if not scheduler_leader.is_leader():
                continue
            try:
                with app.app_context():
                    run_due()
            except Exception as exc:  # never let a bad tick stop the worker
                log.warning("Looking for news about series failed: %s", exc)

    _worker = threading.Thread(target=loop, name="cwa-series-news", daemon=True)
    _worker.start()
    return _worker


# ---------------------------------------------------------------------------
# What one person sees
# ---------------------------------------------------------------------------

def _settings(user):
    """{which, seen}: the person's choice, and when they last looked at the list."""
    saved = (user.view_settings or {}).get("series_news") or {}
    return {"which": saved.get("which") if saved.get("which") in WHICH else "all", "seen": saved.get("seen") or ""}


def _save_settings(user, **changes):
    # Another tab may have changed it since this request began.
    user = ub.session.query(ub.User).filter(ub.User.id == user.id).populate_existing().one()
    saved = dict(user.view_settings or {})
    saved["series_news"] = dict(saved.get("series_news") or {}, **changes)
    user.view_settings = saved
    flag_modified(user, "view_settings")
    ub.session.commit()


def _have(user, series_ids):
    """{series id: {"index": newest volume, "titles", "read", "language"}} of the books this
    person has: the ones in their own library where people have one, else all they may see."""
    out, own = {}, libraries.default(user)
    limits = [db.CalibreDB._restrictions(user, notify=False), db.CalibreDB.not_held()]
    if own is not None:
        limits.append(libraries.holds(own))
    column = config.config_read_column
    ids = sorted(set(series_ids))
    with book_filter.whole_library():
        for start in range(0, len(ids), 500):
            found = (calibre_db.session.query(db.books_series_link.c.series, db.Books)
                     .join(db.Books, db.Books.id == db.books_series_link.c.book)
                     .filter(db.books_series_link.c.series.in_(ids[start:start + 500]), *limits).all())
            for series_id, book in found:
                mine = out.setdefault(series_id, {"index": 0, "titles": [], "books": set(), "newest": None})
                mine["books"].add(book.id)
                mine["titles"].append(book.title)
                try:
                    index = float(book.series_index or 0)
                except ValueError:
                    index = 0
                if index >= mine["index"]:
                    mine.update(index=index, newest=book)
        read = _read_books(user, {b for mine in out.values() for b in mine["books"]}, column)
        for mine in out.values():
            mine["read"] = bool(mine["books"] & read)
            languages = [x.lang_code for x in mine.pop("newest").languages]
            mine["language"] = languages[0] if len(languages) == 1 and languages[0] != "und" else None
    return out


def _read_books(user, book_ids, column):
    """Which of these books the person has finished or begun."""
    if not book_ids:
        return set()
    if column and column in db.cc_classes:
        marks = db.cc_classes[column]
        relation = getattr(db.Books, "custom_column_{}".format(column))
        found = calibre_db.session.query(db.Books.id).filter(relation.any(marks.value == True))  # noqa: E712
        return {i for (i,) in found} & book_ids
    found = ub.session.query(ub.ReadBook.book_id).filter(
        ub.ReadBook.user_id == user.id, ub.ReadBook.read_status != ub.ReadBook.STATUS_UNREAD)
    return {i for (i,) in found} & book_ids


def _hears(which, chosen, read):
    """Whether a person is told about a series."""
    if chosen is not None:
        return chosen
    return which == "all" or (which == "read" and read)


def _listed(user):
    """Keys and Hardcover ids of the books on the person's Upcoming list, or declined there."""
    rows = [r for r in downloads.list_wanted(user_id=user.id)
            if r["state"] not in downloads.FINAL_STATES or r["state"] == downloads.DECLINED]
    wanted = books.get_many(r["wanted_id"] for r in rows).values()
    return {w["provider_id"] for w in wanted if w["provider"] == "hardcover"}, \
        {(tuple(match.title_words(w["title"])), a) for w in wanted for a in match.surnames(w["authors"])}


def next_for(user, series_id=None):
    """{series id: (announced book, what the person has of the series)}: the volume after their newest one."""
    news = store.news(series_id)
    have = _have(user, [n["series_id"] for n in news] or ([series_id] if series_id is not None else []))
    out = {i: (None, mine) for i, mine in have.items()}
    for n in news:  # by position
        mine = have.get(n["series_id"])
        if mine is None or out[n["series_id"]][0] or n["position"] <= mine["index"]:
            continue
        if any(match.title_words(t) == match.title_words(n["title"]) for t in mine["titles"]):
            continue  # it is here already, with another number
        out[n["series_id"]] = (n, mine)
    return out


def list_news(user):
    """The next books this person hears about, the next one out first."""
    settings, chosen, hidden = _settings(user), store.choices(user.id), store.hidden(user.id)
    ids, titles = _listed(user)
    out, seen = [], set()
    for series_id, (n, mine) in next_for(user).items():
        if n is None or n["provider_id"] in hidden or n["provider_id"] in ids or n["provider_id"] in seen:
            continue
        if not _hears(settings["which"], chosen.get(series_id), mine["read"]):
            continue
        words = tuple(match.title_words(n["title"]))
        if any((words, a) in titles for a in match.surnames(n["authors"])):
            continue
        seen.add(n["provider_id"])  # one book can be next in two series
        out.append(dict(n, language=mine["language"], new=not n["known"] and n["found"] > settings["seen"]))
    out.sort(key=lambda n: (n["release_date"] is None, n["release_date"] or "", n["title"]))
    names = _names([n["series_id"] for n in out])
    return [dict(n, series=names.get(n["series_id"], "")) for n in out]


def count_new(user):
    """How many of them this person hasn't seen. Cheap when nothing was announced lately."""
    if not upcoming.may_wait(user):
        return 0
    seen = _settings(user)["seen"]
    if not any(not n["known"] and n["found"] > seen for n in store.news()):
        return 0
    return sum(n["new"] for n in list_news(user))


def _names(series_ids):
    known = store.series()
    return {i: known[i]["name"] for i in series_ids if i in known}


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def _json(n):
    return {"id": n["id"], "title": n["title"], "authors": n["authors"], "cover": n["cover"],
            "series": {"id": n["series_id"], "name": n["series"]}, "position": int(n["position"]),
            "language": n["language"], "provider": "hardcover", "provider_id": n["provider_id"],
            "release_date": n["release_date"], "date_rough": bool(n["date_rough"]), "date_source": n["date_source"],
            "out": release_dates.is_out(n, upcoming._now()), "new": n.get("new", False)}


def _problem():
    """Why there is no news, for admins: "off", "token" or "answer"."""
    if not current_user.role_admin():
        return None
    return _hardcover()[1] or ("answer" if store.state("problem") == "answer" else None)


@api_v1.route("/series-news")
@login_required_if_no_ano
def series_news():
    """The announced next books in your series, and which series you hear about."""
    denied = upcoming._denied()
    if denied:
        return denied
    return jsonify({"items": [_json(n) for n in list_news(current_user)], "which": _settings(current_user)["which"],
                    "checked": store.state("last"), "problem": _problem()})


@api_v1.route("/series-news", methods=["PATCH"])
@login_required_if_no_ano
def series_news_settings():
    """{which: "all"|"read"|"follow"} and/or {seen: true}, which clears the "New" marks."""
    denied = upcoming._denied()
    if denied:
        return denied
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data or set(data) - {"which", "seen"}:
        return api_error("invalid_body", "Expected {which, seen}", 400)
    changes = {}
    if "which" in data:
        if data["which"] not in WHICH:
            return api_error("invalid_value", "which must be one of: " + ", ".join(WHICH), 400)
        changes["which"] = data["which"]
    if "seen" in data:
        if data["seen"] is not True:
            return api_error("invalid_value", "seen must be true", 400)
        changes["seen"] = store.now()
    _save_settings(current_user, **changes)
    return jsonify({"which": _settings(current_user)["which"]})


@api_v1.route("/series-news/<int:news_id>/hidden", methods=["PUT", "DELETE"])
@login_required_if_no_ano
def series_news_hide(news_id):
    """Not interested in this book, or interested after all."""
    denied = upcoming._denied()
    if denied:
        return denied
    n = store.get(news_id)
    if n is None or not _have(current_user, [n["series_id"]]):
        return api_error("not_found", "This book is no longer announced", 404)
    store.hide(current_user.id, n["provider_id"], request.method == "PUT")
    return "", 204


@api_v1.route("/series-news/series/<int:series_id>", methods=["GET", "PUT"])
@login_required_if_no_ano
def series_news_of(series_id):
    """One series: whether you hear about it, and its next book. PUT {on} follows it or turns it off."""
    denied = upcoming._denied()
    if denied:
        return denied
    book, mine = next_for(current_user, series_id).get(series_id, (None, None))
    if mine is None:
        return api_error("not_found", "This series was not found", 404)
    if request.method == "PUT":
        data = request.get_json(silent=True)
        on = data.get("on") if isinstance(data, dict) else None
        if not isinstance(on, bool):
            return api_error("invalid_value", "on must be true or false", 400)
        store.choose(current_user.id, series_id, on)
    on = _hears(_settings(current_user)["which"], store.choices(current_user.id).get(series_id), mine["read"])
    waits = False
    if book is not None:
        ids, titles = _listed(current_user)
        waits = book["provider_id"] in ids or any(
            (tuple(match.title_words(book["title"])), a) in titles for a in match.surnames(book["authors"]))
        if not on or book["provider_id"] in store.hidden(current_user.id):
            book = None
    return jsonify({"on": on, "available": _hardcover()[1] is None, "waiting": waits, "next": book and _json(
        dict(book, series=_names([series_id]).get(series_id, ""), language=mine["language"]))})
