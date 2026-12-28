# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Looks for the news that isn't about a request: failed imports, books in Review, a new CWA, new books.

run() is one look, by the process that leads the web workers. It compares what is there with
``.cwa_notifications.json`` in the config folder, so importing knows nothing about notifications.
What it finds is written down before it is sent: a crash loses a message, it never repeats one.
The first look ever writes everything down and says nothing.
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import func

from .. import book_filter, calibre_db, cwa_release, db, libraries, logger, paths, ub
from . import notification_events as events

log = logger.create()

SETTLE = 60                # so that a batch becomes one message
FAILED_EVERY = 10 * 60
REVIEW_EVERY = 60 * 60
MOST_FILES = 5
MOST_BOOKS = 10
EVERY = ("off", "day", "week")
NO_DIGEST = {"every": "off", "day": 4, "hour": 18}  # Friday evening, once somebody picks "week"


def _file():
    return paths.config_path(".cwa_notifications.json")


def _read():
    try:
        with open(_file(), encoding="utf-8") as f:
            found = json.load(f)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _write(state):
    """False when it can't be saved. Then nothing may be sent: it would be sent again every few seconds."""
    tmp = _file() + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, _file())
        return True
    except OSError as exc:
        log.warning("Could not save what notifications were sent: %s", exc)
        return False


def valid_digest(value):
    return (isinstance(value, dict) and set(value) == set(NO_DIGEST) and value["every"] in EVERY
            and all(type(value[k]) is int for k in ("day", "hour"))
            and 0 <= value["day"] <= 6 and 0 <= value["hour"] <= 23)


# --- what is new ------------------------------------------------------------------------
# Each takes the state, changes it, and returns [(event, values)].

def _due(state, name, now, every):
    """Whether the news collected under ``name`` has waited long enough, and the last message too."""
    return now - state[name + "_since"] >= SETTLE and now - state.get(name + "_sent", 0) >= every


def _failed_imports(state, now):
    folder = paths.processed_books_dir("failed")
    try:
        changed = os.stat(folder).st_mtime_ns
        if changed != state.get("failed_mtime"):
            names = sorted(e.name for e in os.scandir(folder) if e.is_file() and not e.name.startswith("."))
            known = state.get("failed_known")
            if known is not None:
                fresh = sorted(set(names) - set(known))
                if fresh and not state.get("failed_new"):
                    state["failed_since"] = now
                state["failed_new"] = state.get("failed_new", []) + fresh
            # Some systems date folders in steps: a file that comes in the same step as this look
            # would leave the date as it is. So a fresh date isn't trusted yet.
            settled = time.time_ns() - changed > 2_000_000_000
            state["failed_known"], state["failed_mtime"] = names, changed if settled else None
    except FileNotFoundError:
        state.setdefault("failed_known", [])
    except OSError as exc:
        log.debug("The folder of failed imports can't be read: %s", exc)
    names = state.get("failed_new")
    if not names or not _due(state, "failed", now, FAILED_EVERY):
        return []
    state["failed_new"], state["failed_sent"] = [], now
    return [("import_failed", {"count": len(names), "list": lambda: events.listed(names[:MOST_FILES], len(names),
                                                                                  MOST_FILES)})]


def _to_review(state, now):
    review = ub.BookReview
    newest = ub.session.query(func.max(review.id)).scalar() or 0
    if "review_id" not in state:
        state["review_id"] = newest
    if newest <= state["review_id"]:
        state.pop("review_since", None)
        return []
    state.setdefault("review_since", now)
    if not _due(state, "review", now, REVIEW_EVERY):
        return []
    count = ub.session.query(func.count(review.id)).filter(review.id > state["review_id"],
                                                           review.reviewed_at.is_(None)).scalar()
    state["review_id"] = newest
    del state["review_since"]
    if not count:
        return []
    state["review_sent"] = now
    return [("review", {"count": count, "link": "/admin/review"})]


def _new_version(state, _now):
    found = cwa_release.notice()
    latest = found["latest_version"] if found["update_available"] else ""
    if state.get("version") == latest:
        return []
    first = "version" not in state
    state["version"] = latest
    if first or not latest:
        return []
    return [("update", {"version": latest, "installed": cwa_release.constants.INSTALLED_VERSION,
                        "link": "/admin/updates"})]


# --- the digest -------------------------------------------------------------------------

def last_slot(digest, now):
    """When this digest was last due, in seconds. Hours are the server's, as for its nightly tasks."""
    local = datetime.fromtimestamp(now)
    slot = local.replace(hour=digest["hour"], minute=0, second=0, microsecond=0)
    if digest["every"] == "week":
        slot -= timedelta(days=(slot.weekday() - digest["day"]) % 7)
    if slot > local:
        slot -= timedelta(days=7 if digest["every"] == "week" else 1)
    return slot.timestamp()


def new_books(user, since, until):
    """(how many, the newest of them as lines) for the books that came in between and that ``user`` may
    see. Without a user: that everybody may see. Admins get no books other people keep to themselves."""
    reader = SimpleNamespace(id=user.id if user else None, name=user.name if user else "", limited=lambda: False,
                             role_admin=lambda: False)
    limits = [db.CalibreDB._restrictions(user, notify=False)] if user else []
    if user is None or user.role_admin():
        limits.append(libraries.restriction(reader))
    with book_filter.whole_library():
        found = calibre_db.session.query(db.Books).filter(
            db.Books.timestamp > datetime.fromtimestamp(since, timezone.utc).replace(tzinfo=None),
            db.Books.timestamp <= datetime.fromtimestamp(until, timezone.utc).replace(tzinfo=None),
            db.CalibreDB.not_held(), *limits)
        count = found.count()
        books = found.order_by(db.Books.timestamp.desc(), db.Books.id.desc()).limit(MOST_BOOKS).all() if count else []
        return count, [", ".join([b.title] + [a.name.replace("|", ",") for a in b.authors[:1]]) for b in books]


def _digests(state, now, readers):
    """[(reader, values)]. ``readers``: {key: (user or None, digest)} for everyone a digest can reach."""
    before = state.get("digests", {})
    state["digests"], out = {}, []
    for key, (user, digest) in readers.items():
        last = before.get(key, now)  # turned on just now: starts with the next book
        if last < last_slot(digest, now):
            try:
                count, lines = new_books(user, last, now)
            except Exception as exc:  # noqa: BLE001 - tried again at the next look
                log.warning("Could not list the new books for a digest: %s", exc)
                state["digests"][key] = last
                continue
            last = now
            if count:
                out.append((key, {"count": count, "link": "/", "list":
                                  lambda lines=lines, count=count: events.listed(lines, count, MOST_BOOKS)}))
        state["digests"][key] = last
    return out


def run(readers, now=None):
    """(news for admins as [(event, values)], digests as [(reader key, values)])."""
    now = time.time() if now is None else now
    state = _read()
    before = json.dumps(state, sort_keys=True)
    news = []
    for look in (_failed_imports, _to_review, _new_version):
        try:
            news += look(state, now)
        except Exception as exc:  # noqa: BLE001 - one of them must not stop the others
            ub.session.rollback()
            log.warning("Looking for news to send failed: %s", exc)
    digests = _digests(state, now, readers)
    if json.dumps(state, sort_keys=True) != before and not _write(state):
        return [], []
    return news, digests
