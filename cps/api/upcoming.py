# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Upcoming list: books that aren't out yet, or that no source has yet.

A person adds a book with its release date (looked up with the metadata providers, or typed). From
that morning CWA searches the download sources, daily for two weeks and then weekly, until the
book arrives or everyone who wants it has cancelled.

- The book is one row in cwa_wanted_books, each person who wants it one row in
  cwa_external_downloads. That row is ``looking`` until a source gets it, then it moves on like
  any other download request (cps/api/download_sources.py). People who may not download by
  themselves start as ``waiting_approval``; one OK covers every later try.
- Only a sure match downloads by itself (cps/services/wanted_match.py). A likely one becomes the
  book's ``candidate`` and an admin answers "Is this it?".
- When a downloaded file turns out to be another book, that book is held on the Review page and
  the search goes on. A release that failed or was turned down is never tried again.
- Any import can end the wait, also an upload.

start_worker() runs all this in the leader web worker.
"""

import threading
import time
from datetime import datetime, timedelta, timezone
from functools import partial
from types import SimpleNamespace

from flask import copy_current_request_context, jsonify, request
from sqlalchemy import func

import book_review
import cwa_external_downloads as downloads
import cwa_series_news as series_books
import cwa_wanted_books as books

from . import api_v1, api_error
from . import download_sources as requests_api
from .cwa import admin_only
from .. import book_filter, calibre_db, config, constants, db, libraries, logger, ub
from ..cw_login import current_user
from ..services import download_sources as sources
from ..services import lookups, release_dates
from ..services import wanted_match as match
from ..services.download_sources import SourceError
from ..services.download_sources.shelfmark import EBOOK_FORMATS
from ..usermanagement import login_required_if_no_ano

log = logger.create()

MAX_BOOKS = 50  # per person, admins excepted
MAX_GRABS_PER_DAY = 20  # downloads that start by themselves
TICK_SECONDS = 30
MAX_ITEMS = 5  # search results per source whose files are looked at
_WAITING = (downloads.WAITING, downloads.LOOKING)


# ---------------------------------------------------------------------------
# Who may
# ---------------------------------------------------------------------------

def may_wait(user=None):
    """May put a book on the Upcoming list: every signed-in user, unless the admin turned that off."""
    user = user or current_user
    if not getattr(user, "is_authenticated", False) or user.is_anonymous:
        return False
    return bool(getattr(config, "config_upcoming_everyone", True)) or requests_api.may_ask(user)


def needs_ok(user=None):
    """An admin has to approve this user's books before CWA looks for them."""
    user = user or current_user
    return not user.role_admin() and (requests_api.needs_approval(user) or not requests_api.may_download(user))


def _denied():
    return None if may_wait() else api_error("forbidden", "You are not allowed to request books here", 403)


# ---------------------------------------------------------------------------
# Metadata providers
# ---------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc).astimezone()


def _date_providers():
    """The providers that are on and give a publication date."""
    from ..metadata_helper import _parse_metadata_providers_enabled, metadata_providers
    from cwa_db import CWA_DB
    enabled = _parse_metadata_providers_enabled(CWA_DB().get_cwa_settings().get("metadata_providers_enabled", "{}"))
    return [p for p in metadata_providers if p.active and enabled.get(p.__id__, True)
            and (p.provides is None or "published_date" in p.provides)]


def _language(value):
    """ISO 639-2 code for a language code or English name, else None."""
    from ..metadata_helper import _result_languages
    codes = _result_languages(SimpleNamespace(languages=[value])) if value else set()
    return next(iter(codes)) if len(codes) == 1 else None


def _record(provider, result):
    """A provider's search result in the shape release_dates works with."""
    when, rough = release_dates.parse(result.publishedDate)
    identifiers = result.identifiers or {}
    languages = {_language(x) for x in result.languages or []} - {None}
    series = (result.series or "").strip() if isinstance(result.series, str) else ""
    cover = result.cover if isinstance(result.cover, str) and result.cover.startswith("https://") else None
    return {"title": str(result.title or "").strip(), "authors": [a for a in result.authors or [] if isinstance(a, str) and a.strip()],
            "date": when, "rough": rough, "isbns": [i for i in [match.isbn(identifiers.get("isbn"))] if i],
            "cover": cover, "series": series or None,
            "series_index": str(result.series_index) if series and result.series_index not in (None, "") else None,
            "language": languages.pop() if len(languages) == 1 else None,
            "provider": provider.__id__, "provider_name": provider.__name__, "provider_id": str(result.id or "")}


def _records(provider, results):
    out = []
    for result in results or []:
        try:
            out.append(_record(provider, result))
        except Exception as exc:  # community providers may return anything
            log.debug("Skipping a malformed record from %s: %s", provider.__id__, exc)
    return out


def _ask_providers(query, language):
    """(records, whether any provider answered), outside a request."""
    from ..metadata_helper import _search
    records, answered = [], False
    for provider in _date_providers():
        results, ok = _search(provider, query, language)
        answered = answered or ok
        records.extend(_records(provider, results))
    return records, answered


def check_date(wanted):
    """Ask the providers for a book's release date again. Returns the row."""
    now = _now()
    records, answered = _ask_providers(" ".join([wanted["title"]] + wanted["authors"][:1]), wanted["language"])
    if not answered:
        return books.update(wanted["id"], next_check=books.stamp(now + timedelta(days=1)))
    announced = series_books.announced(wanted["provider_id"]) if wanted["provider"] == "hardcover" else None
    if announced:
        # It wasn't out when it was announced; some catalogues have made-up dates for such books.
        records = [r for r in records if not r["date"] or r["date"].isoformat() >= announced[:10]]
    when, rough, provider, isbns = release_dates.for_book(wanted, records)
    changes = {"isbns": sorted(set(wanted["isbns"]) | set(isbns))}
    if when is not None and (when.isoformat(), int(rough)) != (wanted["release_date"], wanted["date_rough"]):
        log.info("Release date of '%s' is now %s (was %s, from %s)", wanted["title"], when,
                 wanted["release_date"] or "unknown", provider)
        changes.update(release_date=when.isoformat(), date_rough=int(rough), date_source=provider)
        changes["next_try"] = books.stamp(release_dates.first_try(dict(wanted, **changes), now))
    next_check = release_dates.next_check(dict(wanted, **changes), now)
    return books.update(wanted["id"], next_check=books.stamp(next_check) if next_check else None, **changes)


# ---------------------------------------------------------------------------
# Searching the sources
# ---------------------------------------------------------------------------

_IMPORTABLE = set(constants.EXTENSIONS_UPLOAD)


_BEST = (False, 0)


def _rank(formats, release=None):
    """Which of several right files to take, lowest first: one somebody still offers, then the
    format that reads best. A PDF of an EPUB book is a last resort."""
    formats = {str(f).lower().lstrip(".") for f in formats if f}
    places = [i for i, f in enumerate(EBOOK_FORMATS) if f in formats]
    return ((release or {}).get("seeders") == 0, places[0] if places else len(EBOOK_FORMATS))


def _finds(source, adapter, wanted):
    """What a source has that could be the book, as (grade, reason, find, rank), best first."""
    query = " ".join([wanted["title"]] + wanted["authors"][:1])[:requests_api.MAX_QUERY]
    items = [i for i in (sources.clean_item(r) for r in adapter.search(query, kind=wanted["kind"])["items"]) if i]
    out, looked = [], 0
    for item in items:
        same = match.grade_book(wanted, item["title"], item["authors"], [item["isbn"]], (item["series"] or {}).get("index"))
        if same[0] == match.NO or not item["requestable"]:
            continue
        find = {"source": source["id"], "item": {k: item[k] for k in ("id", "title", "authors", "isbn")},
                "title": item["title"], "authors": item["authors"], "release": None}
        if not adapter.has_releases:
            language = (match.SURE, "") if same[1] == "same ISBN" else match.grade_language(wanted, _language(item["language"]))
            grade = match.worst(same, language, match.grade_formats(item["formats"], _IMPORTABLE))
            out.append((*grade, dict(find, key="{}:{}".format(source["id"], item["id"]),
                                     format=", ".join(item["formats"]), size=item["size"]),
                        _rank(item["formats"])))
            continue
        looked += 1
        if looked > MAX_ITEMS:
            break
        for release in adapter.releases(item, wanted["kind"]):
            language = _language(release["language"]) or match.language_in_name(wanted, release["title"])
            grade = match.worst(same, match.grade_release(wanted, release["title"], release["authors"]),
                                match.grade_language(wanted, language),
                                match.grade_formats([release["format"]], _IMPORTABLE))
            out.append((*grade, dict(find, key="{}:{}".format(source["id"], release["id"]), title=release["title"],
                                     format=release["format"], size=release.get("size"), release=release["raw"]),
                        _rank([release["format"]], release["raw"])))
    out = [f for f in out if f[0] != match.NO and f[2]["key"] not in wanted["rejected"]]
    return sorted(out, key=lambda f: (-f[0], f[3]))  # stable: a source's own order decides between equals


def try_book(wanted):
    """Search the sources for one book. Downloads the best sure match, keeps a likely one for an admin.
    Returns "downloading", "candidate", "nothing" or "unreachable"."""
    now = _now()
    sure, likely, failed, answered = [], None, None, False
    for source in requests_api._usable_sources():
        if wanted["kind"] not in requests_api._public(source)["kinds"]:
            continue
        try:
            finds = _finds(source, requests_api._adapter(source), wanted)
        except SourceError as exc:
            log.info("Searching %s for '%s' failed: %s", source.get("name"), wanted["title"], exc.message)
            failed = "{}: {}".format(source.get("name") or "The download source", exc.message)[:300]
            continue
        except Exception:   # one source's odd answer must not keep the others from being asked
            log.exception("Searching %s for '%s' failed", source.get("name"), wanted["title"])
            failed = "{}: The search failed".format(source.get("name") or "The download source")[:300]
            continue
        answered = True
        if finds and finds[0][0] == match.SURE:
            sure.append(finds[0])
            if finds[0][3] == _BEST:
                break                       # no other source can do better
        elif finds and likely is None:
            likely = dict(finds[0][2], reason=finds[0][1], found_at=books.stamp(now))
    if sure and books.count_grabbed(books.stamp(now - timedelta(days=1))) >= MAX_GRABS_PER_DAY:
        books.update(wanted["id"], next_try=books.stamp(now + timedelta(hours=1)),
                     last_error="Found, but CWA already started {} downloads today".format(MAX_GRABS_PER_DAY))
        return "nothing"
    for __, __, find, __ in sorted(sure, key=lambda f: f[3]):   # stable: the admin's order of sources
        if grab(wanted, find):
            return "downloading"
        wanted = books.get(wanted["id"])
    if not answered:
        books.update(wanted["id"], next_try=books.stamp(now + timedelta(hours=1)), last_error=failed)
        return "unreachable"
    changes = {"next_try": books.stamp(release_dates.next_try(wanted, now)), "last_try": books.stamp(now),
               "tries": wanted["tries"] + 1, "last_error": failed}
    if likely and not wanted["candidate"]:
        changes["candidate"] = likely
        log.info("'%s' may be on %s as '%s'; an admin has to say (%s)", wanted["title"], likely["source"],
                 likely["title"], likely["reason"])
    books.update(wanted["id"], **changes)
    return "candidate" if likely else "nothing"


def grab(wanted, find, confirmed=False):
    """Have a source download a find, on behalf of whoever has waited longest. False when it refused."""
    source = requests_api._find(find["source"])
    waiting = downloads.list_wanted(wanted["id"], states=(downloads.LOOKING,))
    if not waiting or not requests_api._usable(source):
        return False
    row = downloads.move(waiting[0]["id"], (downloads.LOOKING,), downloads.QUEUED)
    if row is None:
        return False
    books.update(wanted["id"], release_key=find["key"], confirmed=int(confirmed), candidate=None,
                 grabbed_at=books.now(), last_error=None)
    row = downloads.update(row["id"], source=source["id"], source_id=find["item"]["id"],
                           client_ref=downloads.new_client_ref(), started_at=downloads.now())
    extra = {"release": find["release"]} if find["release"] else {}
    try:
        added = requests_api._adapter(source).request(find["item"], row["client_ref"], row["user_name"],
                                                      kind=wanted["kind"], **extra)
    except SourceError as exc:
        # A refusal is about this release; anything else may work next time.
        refused = exc.status in (400, 403, 404, 409, 422)
        give_back(row, "{}: {}".format(source.get("name") or "The download source", exc.message)[:300], reject=refused)
        return False
    downloads.update(row["id"], remote_id=added["remote_id"], state=downloads.DOWNLOADING, progress=0.0)
    log.info("Found '%s' on %s; downloading it for request %s", wanted["title"], source["id"], row["id"])
    return True


def give_back(row, why, reject=True):
    """A download for the Upcoming list came to nothing: look on tomorrow. Returns the request."""
    wanted = books.get(row["wanted_id"])
    changes = {"release_key": None, "confirmed": 0, "last_error": why,
               "next_try": books.stamp(release_dates.morning(_now().date() + timedelta(days=1)))}
    if reject and wanted["release_key"]:
        changes["rejected"] = wanted["rejected"] + [wanted["release_key"]]
    books.update(wanted["id"], **changes)
    log.info("Still looking for '%s': %s", wanted["title"], why)
    return downloads.update(row["id"], state=downloads.LOOKING, source=downloads.ASKED, source_id="", remote_id=None,
                            client_ref=downloads.new_client_ref(), files=None, error=None, book_id=None,
                            progress=None, eta_seconds=None, started_at=None, delivered_at=None,
                            delivered=0)


# ---------------------------------------------------------------------------
# The book in the library
# ---------------------------------------------------------------------------

def _grade_library_book(wanted, book):
    isbns = [i.val for i in book.identifiers if (i.type or "").lower() == "isbn"]
    index = book.series_index if book.series else None
    grade = match.grade_book(wanted, book.title, [a.name.replace("|", ",") for a in book.authors], isbns, index)
    languages = {x.lang_code for x in book.languages} - {"und"}
    if wanted["language"] and languages and wanted["language"] not in languages:
        return match.NO, "another language"
    return grade


@book_filter.whole_library()  # somebody else's request may be what looks
def find_book(row):
    """The id of a library book, added since the request, that surely is the one waited for."""
    wanted = books.get(row["wanted_id"])
    query = calibre_db.session.query(db.Books).filter(db.Books.id > (row["after_book_id"] or 0))
    known = [i for i in wanted["isbns"]]
    if known:
        hits = query.join(db.Identifiers, db.Identifiers.book == db.Books.id).filter(
            func.lower(db.Identifiers.type) == "isbn",
            func.replace(func.replace(db.Identifiers.val, "-", ""), " ", "").in_(known)).limit(10).all()
        hit = next((b for b in hits if _grade_library_book(wanted, b)[0] == match.SURE), None)
        if hit:
            return hit.id
    # SQLite only ignores case for ASCII letters, so look for a word made of those where there is one.
    plain = [w for w in match.title_words(wanted["title"]) if w.isascii() and w in wanted["title"].lower()]
    if plain:
        query = query.filter(func.lower(db.Books.title).like("%{}%".format(max(plain, key=len))))
    for book in query.order_by(db.Books.id.desc()).limit(500):
        if _grade_library_book(wanted, book)[0] == match.SURE:
            return book.id
    return None


def is_wrong_book(row):
    """A file CWA picked by itself turned out to be another book: hide that book and look on."""
    if not row.get("wanted_id") or row["source"] == downloads.ASKED or not row["book_id"]:
        return False
    wanted = books.get(row["wanted_id"])
    if wanted is None or wanted["confirmed"]:
        return False
    book = calibre_db.get_book(row["book_id"])
    if book is None:
        return False  # not readable yet; looked at again on delivery
    grade, reason = _grade_library_book(wanted, book)
    if grade != match.NO:
        return False
    book_review.hold_one(book.id, book.uuid)
    give_back(row, "The download was another book (“{}”: {}). It is hidden on the Review page.".format(
        book.title[:120], reason))
    return True


def settle_others(row):
    """One person's book arrived: it is there for everyone else who waits for it. A child whom no
    adult has said yes to keeps waiting for that answer: this must not be a way around it."""
    for other in downloads.list_wanted(row["wanted_id"], states=_WAITING):
        if other["state"] == downloads.WAITING:
            person = ub.session.query(ub.User).filter(ub.User.id == other["user_id"]).first()
            if person is not None and person.limited():
                continue
        requests_api._fulfil(other, row["book_id"])


# ---------------------------------------------------------------------------
# The worker
# ---------------------------------------------------------------------------

def _recover():
    """Requests whose download failed, or broke off before a source was asked, go back to looking."""
    for row in downloads.list_wanted(states=(downloads.FAILED,)):
        give_back(row, row["error"] or "The download failed")
    old = books.stamp(datetime.now(timezone.utc) - timedelta(minutes=10))
    for row in downloads.list_wanted(states=(downloads.QUEUED,)):
        if row["source"] == downloads.ASKED and row["updated_at"] < old:
            give_back(row, "The download was interrupted", reject=False)


def run_due():
    """Check the release dates and search for the books whose time has come."""
    _recover()
    for wanted in books.due_checks():
        try:
            check_date(wanted)
        except Exception as exc:  # noqa: BLE001 - one book must not stop the others
            log.warning("Checking the release date of '%s' failed: %s", wanted["title"], exc)
            books.update(wanted["id"], next_check=books.stamp(_now() + timedelta(days=1)))
    due = books.due_tries()
    if not due:
        return 0
    requests_api.match_asked()
    has_sources = bool(requests_api._usable_sources())
    tried = 0
    for wanted in due:
        wanted = books.get(wanted["id"])
        try:
            if not has_sources or not downloads.list_wanted(wanted["id"], states=(downloads.LOOKING,)):
                books.update(wanted["id"], next_try=books.stamp(release_dates.next_try(wanted, _now())))
                continue
            try_book(wanted)
            tried += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("Looking for '%s' failed: %s", wanted["title"], exc)
            books.update(wanted["id"], next_try=books.stamp(_now() + timedelta(hours=1)), last_error="The search failed")
    return tried


_worker = None


def start_worker(app):
    """Run run_due() in this process while it leads the web workers. A thread of its own: one
    release search can take two minutes, and the download poller must not wait for it."""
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
                log.warning("Looking for upcoming books failed: %s", exc)

    _worker = threading.Thread(target=loop, name="cwa-upcoming-books", daemon=True)
    _worker.start()
    return _worker


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

def _provider_names():
    from ..metadata_helper import metadata_providers
    return {p.__id__: p.__name__ for p in metadata_providers}


def _book_json(wanted, names, admin=False):
    source = wanted["date_source"]
    out = {
        "id": wanted["id"], "title": wanted["title"], "authors": wanted["authors"], "language": wanted["language"],
        "kind": wanted["kind"], "series": wanted["series"], "series_index": wanted["series_index"],
        "cover": wanted["cover"], "release_date": wanted["release_date"], "date_rough": bool(wanted["date_rough"]),
        "date_source": source,
        "date_source_name": names.get(source, source) if source not in (None, release_dates.TYPED, release_dates.OUT) else None,
        "out": release_dates.is_out(wanted, _now()), "next_try": wanted["next_try"], "last_try": wanted["last_try"],
        "tries": wanted["tries"], "searchable": bool(requests_api._usable_sources()),
    }
    if admin:
        candidate = wanted["candidate"]
        out["last_error"] = wanted["last_error"]
        out["candidate"] = candidate and {
            "title": candidate["title"], "authors": candidate["authors"], "format": candidate["format"],
            "size": candidate["size"], "reason": candidate["reason"], "found_at": candidate["found_at"],
            "source": requests_api._source_names().get(candidate["source"], "Removed source")}
    return out


def _entry(row, wanted, names):
    """One person's place on the list."""
    return {"id": row["id"], "state": row["state"], "book": _book_json(wanted, names),
            "send_to_ereader": bool(row["send_to_ereader"]), "created_at": row["created_at"],
            "reason": row["error"] if row["state"] == downloads.DECLINED else None}


def _due_first(wanted):
    return (wanted["release_date"] is None, wanted["release_date"] or "", wanted["id"])


@api_v1.route("/upcoming")
@login_required_if_no_ano
def upcoming_list():
    """The books you wait for, the next one out first, then the ones an admin declined."""
    denied = _denied()
    if denied:
        return denied
    rows = downloads.list_wanted(user_id=current_user.id)
    wanted = books.get_many(r["wanted_id"] for r in rows)
    names = _provider_names()
    latest = {wanted[r["wanted_id"]]["key"]: r["id"] for r in rows}  # asked again: the old answer goes
    rows = [r for r in rows if r["state"] not in downloads.FINAL_STATES
            or (r["state"] == downloads.DECLINED and latest[wanted[r["wanted_id"]]["key"]] == r["id"])]
    rows.sort(key=lambda r: (r["state"] == downloads.DECLINED, *_due_first(wanted[r["wanted_id"]])))
    return jsonify({"items": [_entry(r, wanted[r["wanted_id"]], names) for r in rows], "needs_approval": needs_ok(),
                    "can_send_to_ereader": bool(getattr(current_user, "kindle_mail", None)),
                    "auto_send": bool(getattr(current_user, "auto_send_enabled", False)),
                    "requested_shelf": bool(getattr(config, "config_download_requested_shelf", True))})


@api_v1.route("/upcoming/lookup", methods=["POST"])
@login_required_if_no_ano
def upcoming_lookup():
    """Find a book and its release date: {q, language?}. Books that aren't out yet come first,
    then the ones whose whole title was typed."""
    denied = _denied()
    if denied:
        return denied
    data = request.get_json(silent=True)
    query = data.get("q") if isinstance(data, dict) else None
    if not isinstance(query, str) or not query.strip() or len(query) > requests_api.MAX_QUERY:
        return api_error("invalid_value", "q must be 1 to {} characters".format(requests_api.MAX_QUERY), 400)
    language = _language(data.get("language")) if isinstance(data.get("language"), str) else None
    providers = _date_providers()
    outcome = lookups.run_lookups([
        (p.__id__, partial(copy_current_request_context(p.search), query.strip(), "", "en",
                           **lookups.language_kwargs(p, language))) for p in providers])
    records = [r for p in providers for r in _records(p, outcome.done.get(p.__id__))]
    today = _now().date()
    found = release_dates.group(records)
    asked = set(match.words(query))

    def place(book):
        if book["date"] and book["date"] > today:
            return 0
        if set(match.title_words(book["title"])) <= asked:
            return 1  # typed in full, so it is the one meant
        return 2 if book["date"] is None else 3
    found.sort(key=place)
    items = []
    for book in found[:20]:
        when, rough = book.pop("date"), book.pop("rough")
        items.append(dict(book, release_date=when.isoformat() if when else None, date_rough=rough,
                          out=release_dates.is_out({"release_date": when and when.isoformat(), "date_rough": rough}, _now()),
                          in_library=requests_api.find_in_library(book["title"], book["authors"], next(iter(book["isbns"]), None))))
    return jsonify({"items": items, "asked": [p.__name__ for p in providers],
                    "answered": any(outcome.answered(p.__id__) for p in providers)})


def _typed_date(value):
    """(YYYY-MM-DD, None) or (None, error response)."""
    try:
        when = datetime.strptime(value, "%Y-%m-%d").date() if isinstance(value, str) else None
    except ValueError:
        when = None
    if when is None or not 1000 <= when.year <= 2100:
        return None, api_error("invalid_value", "release_date must be a date such as 2027-03-31", 400)
    return when.isoformat(), None


def _schedule(wanted):
    """next_try and next_check for a book whose date was just set."""
    now = _now()
    check = release_dates.next_check(wanted, now)
    return {"next_try": books.stamp(release_dates.first_try(wanted, now)),
            "next_check": books.stamp(check) if check else None}


def _text(data, name, longest, fallback=None):
    value = data.get(name)
    return value.strip()[:longest] or fallback if isinstance(value, str) else fallback


@api_v1.route("/upcoming", methods=["POST"])
@login_required_if_no_ano
def upcoming_add():
    """Wait for a book: {title, authors, language?, release_date?, date_source?, out?, isbns?, cover?,
    series?, series_index?, provider?, provider_id?, note?, send_to_ereader?, force?}.

    ``date_source`` is the provider the date came from; without it the date counts as typed and
    providers don't change it. ``out`` says the book is out already but no source has it."""
    denied = _denied()
    if denied:
        return denied
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    title = _text(data, "title", 500)
    authors = [a.strip()[:200] for a in data["authors"] if isinstance(a, str) and a.strip()][:20] \
        if isinstance(data.get("authors"), list) else []
    if not title or not authors:
        return api_error("invalid_value", "Fill in the title and the author", 400)
    send_to_ereader = data.get("send_to_ereader", False)
    if not isinstance(send_to_ereader, bool):
        return api_error("invalid_value", "send_to_ereader must be true or false", 400)
    if send_to_ereader and not current_user.kindle_mail:
        return api_error("no_ereader_email", "Add your e-reader email in your profile first", 400)
    try:
        library_ids = requests_api._wanted_libraries(data)
    except libraries.NotATarget as exc:
        return api_error("invalid_library", str(exc), 400)
    provider = _text(data, "date_source", 60)
    provider = provider if provider in _provider_names() else None
    when, rough, source = None, False, None
    if data.get("release_date"):
        when, error = _typed_date(data["release_date"])
        if error:
            return error
        rough, source = bool(provider and data.get("date_rough") is True), provider or release_dates.TYPED
    elif data.get("out") is True:
        source = release_dates.OUT
    language = _language(_text(data, "language", 40))
    isbns = sorted({match.isbn(i) for i in data["isbns"][:20]} - {None}) if isinstance(data.get("isbns"), list) else []

    mine = [r for r in downloads.list_wanted(user_id=current_user.id) if r["state"] not in downloads.FINAL_STATES]
    key = match.key(title, authors, language)
    wanted = books.find_open(key)
    already = next((r for r in mine if wanted and r["wanted_id"] == wanted["id"]), None)
    if already:
        return jsonify({"entry": _entry(already, wanted, _provider_names()), "duplicate": True}), 200
    if not current_user.role_admin() and len(mine) >= MAX_BOOKS:
        return api_error("too_many", "You can wait for {} books at a time. Cancel one first.".format(MAX_BOOKS), 409)
    if not data.get("force"):
        existing = requests_api.find_in_library(title, authors, next(iter(isbns), None))
        if existing:
            return jsonify({"error": {"code": "already_in_library", "message": "This book is already in the library",
                                      "book_id": existing}}), 409
    if wanted is None:
        cover = _text(data, "cover", 1000)
        fields = {"language": language, "isbns": isbns, "series": _text(data, "series", 300),
                  "series_index": _text(data, "series_index", 20),
                  "cover": cover if cover and cover.startswith("https://") else None,
                  "provider": _text(data, "provider", 60), "provider_id": _text(data, "provider_id", 200),
                  "release_date": when, "date_rough": int(rough), "date_source": source}
        fields.update(_schedule(dict(fields, created_at=books.now())))
        wanted = books.add(key=key, title=title, authors=authors, **fields)
    waits = needs_ok()
    row = downloads.add(
        user_id=current_user.id, user_name=current_user.name, source=downloads.ASKED, source_id="", title=title,
        authors=" & ".join(authors)[:500], isbn=next(iter(isbns), None), send_to_ereader=send_to_ereader,
        state=downloads.WAITING if waits else downloads.LOOKING, wanted_id=wanted["id"],
        note=_text(data, "note", requests_api.MAX_NOTE),
        after_book_id=requests_api._newest_book_id(), libraries=library_ids)
    log.info("%s waits for '%s' (request %s)", current_user.name, title, row["id"])
    return jsonify({"entry": _entry(row, wanted, _provider_names()), "duplicate": False}), 201


def _own_row(request_id, states=_WAITING):
    """(row, wanted, error response): a request on the list that is yours, or anyone's for an admin."""
    row = downloads.get(request_id)
    if row is None or not row["wanted_id"] or not requests_api._visible(row):
        return None, None, api_error("not_found", "This book is not on the list", 404)
    if row["state"] not in states:
        return None, None, api_error("too_late", "This book is already on its way", 409)
    return row, books.get(row["wanted_id"]), None


@api_v1.route("/upcoming/<int:request_id>", methods=["PATCH"])
@login_required_if_no_ano
def upcoming_update(request_id):
    """Type the release date: {release_date}; null goes back to what the providers say."""
    row, wanted, error = _own_row(request_id)
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) != {"release_date"}:
        return api_error("invalid_body", "Expected {release_date}", 400)
    others = [r for r in downloads.list_wanted(wanted["id"], states=_WAITING) if r["user_id"] != current_user.id]
    if others and not current_user.role_admin():
        return api_error("shared", "Someone else waits for this book too. Ask an admin to change its date.", 409)
    if data["release_date"] is None:
        changes = {"release_date": None, "date_rough": 0, "date_source": None}
        changes.update(_schedule(dict(wanted, **changes)), next_check=books.now())
    else:
        when, error = _typed_date(data["release_date"])
        if error:
            return error
        changes = {"release_date": when, "date_rough": 0, "date_source": release_dates.TYPED}
        changes.update(_schedule(dict(wanted, **changes)))
    return jsonify(_entry(row, books.update(wanted["id"], **changes), _provider_names()))


@api_v1.route("/upcoming/<int:request_id>", methods=["DELETE"])
@login_required_if_no_ano
def upcoming_cancel(request_id):
    """Stop waiting for a book, or clear one an admin declined."""
    states = _WAITING + (downloads.DECLINED,)
    row, wanted, error = _own_row(request_id, states)
    if error:
        return error
    if not downloads.remove(request_id, states):
        return api_error("too_late", "This book is already on its way", 409)
    # An earlier answer about the same book would take its place on the list.
    old = downloads.list_wanted(user_id=row["user_id"], states=(downloads.DECLINED,))
    theirs = books.get_many(r["wanted_id"] for r in old)
    for r in old:
        if theirs[r["wanted_id"]]["key"] == wanted["key"]:
            downloads.remove(r["id"], (downloads.DECLINED,))
    log.info("%s took '%s' off %s's list", current_user.name, wanted["title"], row["user_name"])
    return "", 204


@api_v1.route("/admin/upcoming")
@login_required_if_no_ano
@admin_only
def upcoming_all():
    """Every book somebody waits for, with who does. Finds that need an answer come first."""
    rows = [r for r in downloads.list_wanted() if r["state"] not in downloads.FINAL_STATES]
    wanted = books.get_many(r["wanted_id"] for r in rows)
    names = _provider_names()
    people = {}
    for r in rows:
        people.setdefault(r["wanted_id"], []).append(
            {"id": r["id"], "state": r["state"], "user": {"id": r["user_id"], "name": r["user_name"]}})
    # Books nobody has approved yet are in the list of waiting requests.
    shown = [w for i, w in wanted.items() if any(p["state"] != downloads.WAITING for p in people[i])]
    shown.sort(key=lambda w: (w["candidate"] is None, *_due_first(w)))
    return jsonify({"items": [dict(_book_json(w, names, admin=True), people=people[w["id"]]) for w in shown]})


def _looking(wanted_id):
    wanted = books.get(wanted_id)
    if wanted is None or not downloads.list_wanted(wanted_id, states=(downloads.LOOKING,)):
        return None, api_error("not_found", "CWA isn't looking for this book", 404)
    return wanted, None


@api_v1.route("/admin/upcoming/<int:wanted_id>/search", methods=["POST"])
@login_required_if_no_ano
@admin_only
def upcoming_search_now(wanted_id):
    """Search for a book within the next half minute, whatever its release date."""
    wanted, error = _looking(wanted_id)
    if error:
        return error
    if not requests_api._usable_sources():
        return api_error("no_source", "Add a download source first", 409)
    return jsonify(_book_json(books.update(wanted["id"], next_try=books.now()), _provider_names(), admin=True)), 202


@api_v1.route("/admin/upcoming/<int:wanted_id>/answer", methods=["POST"])
@login_required_if_no_ano
@admin_only
def upcoming_answer(wanted_id):
    """"Is this it?" for the book's candidate: {yes}. A no means it is never offered again."""
    data = request.get_json(silent=True)
    yes = data.get("yes") if isinstance(data, dict) else None
    if not isinstance(yes, bool):
        return api_error("invalid_value", "yes must be true or false", 400)
    wanted, error = _looking(wanted_id)
    if error:
        return error
    candidate = wanted["candidate"]
    if not candidate:
        return api_error("already_decided", "This was already answered", 409)
    if yes:
        if not grab(wanted, candidate, confirmed=True):
            why = books.get(wanted_id)["last_error"]
            books.update(wanted_id, candidate=None)
            return api_error("source_refused", why or "The download source is gone or turned off", 409)
    else:
        books.update(wanted_id, candidate=None, rejected=wanted["rejected"] + [candidate["key"]])
    log.info("%s said %s to '%s' for '%s'", current_user.name, "yes" if yes else "no", candidate["title"], wanted["title"])
    return jsonify(_book_json(books.get(wanted_id), _provider_names(), admin=True))
