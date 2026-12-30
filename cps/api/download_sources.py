# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Download sources: search other apps you run and have them fetch books into the library.

CWA holds each source's address and API key and does all the calling; a source never calls
CWA. A download request is recorded in cwa.db (scripts/cwa_external_downloads.py) under a
``client_ref`` sent with the request. The source drops the finished file into the shared ingest
folder; once it reports the request delivered, CWA finds the imported book by the file names
the source reports, else by title and author. (A ``.cwa.json`` manifest naming the client_ref
beside the file still links it exactly, but no source needs to write one.)

Request states: queued -> downloading -> transferring -> importing -> in_library, or failed.
With "Approve requests first" on, a request from anyone but an admin starts as waiting_approval;
the source hears of it once an admin approves it, or it ends as declined.

A book no source has can be asked for by title (POST /downloads/ask). That request has no source and
stays waiting_approval until a matching book is imported, an admin links one, or it is declined.
A book on the Upcoming list (cps/api/upcoming.py) has a ``wanted_id`` and is ``looking`` until a source has it.
The leader web worker checks open requests every POLL_SECONDS whether or not anyone is
watching (start_poller), and fetching a request refreshes it too.

Once a requested book is in the library it goes on the requester's "Requested" shelf and,
when they asked for it, to their e-reader.
"""

import calendar
import json
import math
import os
import re
import time
import unicodedata
from datetime import datetime, timezone

from flask import jsonify, request
from sqlalchemy import func

import cwa_external_downloads as downloads

from . import api_v1, api_error
from .cwa import admin_only
from .. import book_filter, calibre_db, config, db, helper, libraries, logger, ub
from ..cw_login import current_user
from ..services import download_sources as sources
from ..services import wanted_match as match
from ..services.download_sources import SourceError
from ..shelf import next_shelf_order
from ..usermanagement import login_required_if_no_ano

log = logger.create()

MAX_QUERY = 200
MAX_SOURCES = 20
REFRESH_EVERY = 4  # seconds between status calls for one request
# Sources that write no import manifest: how often to look for the book once the source says the
# file was delivered, and how long after asking it to give up on it.
MATCH_EVERY = 15
MATCH_GIVE_UP = 24 * 3600
# How long to wait for a new book before taking one that was here before the request.
OLD_BOOK_AFTER = 300
_MOVING = (downloads.QUEUED, downloads.DOWNLOADING, downloads.TRANSFERRING)
REQUESTED_SHELF = "Requested"
POLL_SECONDS = 5  # background check of open requests, in the leader web worker
MAX_REFRESH = 25  # requests refreshed per call
MAX_REQUESTS_PER_HOUR = 20  # per user, admins excepted
MAX_REASON = 300
MAX_NOTE = 500


# ---------------------------------------------------------------------------
# Settings and permission
# ---------------------------------------------------------------------------

def _all():
    return sources.load_sources(config)


def _secrets():
    return sources.load_secrets(config)


def _find(source_id):
    return next((s for s in _all() if s["id"] == source_id), None)


def _usable(source):
    return bool(source and source.get("enabled") and source.get("url") and _secrets().get(source["id"], {}).get("key"))


def _usable_sources():
    secrets_by_id = _secrets()
    return [s for s in _all() if s.get("enabled") and s.get("url") and secrets_by_id.get(s["id"], {}).get("key")]


def may_download(user=None):
    user = user or current_user
    if not getattr(user, "is_authenticated", False) or user.is_anonymous:
        return False
    if user.limited() or not _usable_sources():
        return False
    return bool(user.role_admin() or (getattr(config, "config_download_uploaders", True) and user.role_upload()))


def may_ask(user=None):
    """May ask for a book by title: everyone who may use a source, children, or every signed-in
    user when the admin allows it."""
    user = user or current_user
    if not getattr(user, "is_authenticated", False) or user.is_anonymous:
        return False
    return bool(getattr(config, "config_download_ask_everyone", False)) or user.limited() or may_download(user)


def needs_approval(user=None):
    """An admin has to approve this user's requests before the source gets them."""
    return bool(getattr(config, "config_download_approval", False)) and not (user or current_user).role_admin()


def _adapter(source, overrides=None):
    return sources.build(source, _secrets().get(source["id"]), overrides)


def _guard(source_id):
    """(source, None) when the current user may use it, else (None, error response)."""
    source = _find(source_id)
    if not _usable(source):
        return None, api_error("source_not_found", "No such download source", 404)
    if not may_download():
        return None, api_error("forbidden", "You are not allowed to download books here", 403)
    return source, None


def _source_error(exc, source=None):
    name = (source or {}).get("name") or "The download source"
    if exc.code == "unreachable":
        return api_error("source_unreachable", exc.message, 502)
    if exc.code == "not_configured":
        return api_error("source_not_configured", exc.message, 400)
    if exc.code in ("auth", "NO_API_KEY", "INVALID_API_KEY") or exc.status == 401:
        return api_error("source_auth", "{} rejected CWA's API key. An admin needs to update it.".format(name), 502)
    if exc.code == "pick_file":  # the web app lists the files (download_sources_files)
        return api_error("pick_file", exc.message, 409)
    if exc.status in (400, 403, 404, 409, 422):
        # The source refused this request for a reason of its own: show it as it is.
        return api_error("source_refused", exc.message, 409)
    return api_error("source_error", exc.message, 502)


def _public(source):
    info = source.get("info") or {}
    return {"id": source["id"], "name": source.get("name") or "Download source", "kind": source.get("kind"),
            "kinds": info.get("kinds") or ["ebooks"], "scopes": info.get("scopes") or ["both"],
            "notice": info.get("notice"), "picks_files": sources.picks_files(source.get("kind"))}


def _admin_view(source, secrets_by_id):
    secret = secrets_by_id.get(source["id"], {})
    out = _public(source)
    out.update({"url": source.get("url") or "", "enabled": bool(source.get("enabled")),
                "key_set": bool(secret.get("key")),
                "options": source.get("options") or {}, "info": source.get("info")})
    return out


def _settings_payload():
    secrets_by_id = _secrets()
    return {"sources": [_admin_view(s, secrets_by_id) for s in _all()],
            "uploaders": bool(getattr(config, "config_download_uploaders", True)),
            "requested_shelf": bool(getattr(config, "config_download_requested_shelf", True)),
            "approval": bool(getattr(config, "config_download_approval", False)),
            "ask_everyone": bool(getattr(config, "config_download_ask_everyone", False)),
            "upcoming_everyone": bool(getattr(config, "config_upcoming_everyone", True)),
            "kinds": sources.kinds()}


@api_v1.route("/admin/download-sources")
@login_required_if_no_ano
@admin_only
def download_sources_get_settings():
    return jsonify(_settings_payload())


_GLOBAL_SETTINGS = {"uploaders": "config_download_uploaders", "requested_shelf": "config_download_requested_shelf",
                    "approval": "config_download_approval", "ask_everyone": "config_download_ask_everyone",
                    "upcoming_everyone": "config_upcoming_everyone"}


@api_v1.route("/admin/download-sources", methods=["PATCH"])
@login_required_if_no_ano
@admin_only
def download_sources_update_settings():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    unknown = set(data) - set(_GLOBAL_SETTINGS)
    if unknown:
        return api_error("unknown_field", "Unknown setting: {}".format(sorted(unknown)[0]), 400)
    for key, attr in _GLOBAL_SETTINGS.items():
        if key in data:
            if not isinstance(data[key], bool):
                return api_error("invalid_value", "{} must be true or false".format(key), 400)
            setattr(config, attr, data[key])
    config.save()
    return jsonify(_settings_payload())


def _validate_source_body(data, source, creating):
    """Apply a create or update body to ``source`` (dict). Returns (key or None, error response or None)."""
    unknown = set(data) - {"kind", "name", "url", "key", "enabled", "options"}
    if unknown:
        return None, api_error("unknown_field", "Unknown setting: {}".format(sorted(unknown)[0]), 400)
    if creating:
        if data.get("kind") not in {k["kind"] for k in sources.kinds()}:
            return None, api_error("invalid_value", "kind must be one of the listed kinds", 400)
        source["kind"] = data["kind"]
    elif "kind" in data and data["kind"] != source.get("kind"):
        return None, api_error("invalid_value", "A source's kind can't change; add a new source instead", 400)
    if "name" in data:
        if not isinstance(data["name"], str) or not data["name"].strip() or len(data["name"]) > 60:
            return None, api_error("invalid_value", "name must be 1 to 60 characters", 400)
        source["name"] = data["name"].strip()
    if "url" in data:
        if not isinstance(data["url"], str) or (data["url"].strip() and not sources.valid_base_url(data["url"])):
            return None, api_error("invalid_value", "url must start with http:// or https://", 400)
        source["url"] = data["url"].strip().rstrip("/")
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            return None, api_error("invalid_value", "enabled must be true or false", 400)
        source["enabled"] = data["enabled"]
    if "options" in data:
        if not isinstance(data["options"], dict) or not all(
                isinstance(k, str) and isinstance(v, bool) for k, v in data["options"].items()):
            return None, api_error("invalid_value", "options must map names to true or false", 400)
        source["options"] = dict(list(data["options"].items())[:12])
    if "key" in data and not isinstance(data["key"], str):
        return None, api_error("invalid_value", "key must be a string", 400)
    return (data.get("key") or "").strip() or None, None


def _refresh_info(source, secret):
    """Ask the source what it offers and keep the answer with it. Errors are logged, not raised."""
    try:
        result = sources.build(source, secret).test()
        source["info"] = result.get("info")
    except SourceError as exc:
        log.info("Could not read download source %s's info: %s", source.get("name"), exc.message)


@api_v1.route("/admin/download-sources/sources", methods=["POST"])
@login_required_if_no_ano
@admin_only
def download_sources_add():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    all_sources, secrets_by_id = _all(), _secrets()
    if len(all_sources) >= MAX_SOURCES:
        return api_error("too_many", "CWA keeps at most {} download sources".format(MAX_SOURCES), 400)
    source = {"id": sources.new_source_id(all_sources), "enabled": False, "options": {}, "info": None}
    key, denied = _validate_source_body(data, source, creating=True)
    if denied:
        return denied
    source.setdefault("name", next(k["label"] for k in sources.kinds() if k["kind"] == source["kind"]))
    if key:
        secrets_by_id[source["id"]] = {"key": key}
    if source.get("enabled") and not (source.get("url") and key):
        return api_error("invalid_value", "Add the address and API key before turning it on", 400)
    if source.get("url") and key:
        _refresh_info(source, secrets_by_id.get(source["id"]))
    sources.store(config, all_sources + [source], secrets_by_id)
    log.info("%s added download source %s (%s)", current_user.name, source["name"], source["kind"])
    return jsonify(_settings_payload()), 201


@api_v1.route("/admin/download-sources/sources/<source_id>", methods=["PATCH"])
@login_required_if_no_ano
@admin_only
def download_sources_update(source_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    all_sources, secrets_by_id = _all(), _secrets()
    source = next((s for s in all_sources if s["id"] == source_id), None)
    if source is None:
        return api_error("source_not_found", "No such download source", 404)
    before = (source.get("url"), (secrets_by_id.get(source_id) or {}).get("key"))
    key, denied = _validate_source_body(data, source, creating=False)
    if denied:
        return denied
    if key:  # an empty key keeps the stored one
        secrets_by_id.setdefault(source_id, {})["key"] = key
    secret = secrets_by_id.get(source_id) or {}
    if source.get("enabled") and not (source.get("url") and secret.get("key")):
        return api_error("invalid_value", "Add the address and API key before turning it on", 400)
    if (source.get("url"), secret.get("key")) != before or not source.get("info"):
        if source.get("url") and secret.get("key"):
            _refresh_info(source, secret)
    sources.store(config, all_sources, secrets_by_id)
    return jsonify(_settings_payload())


@api_v1.route("/admin/download-sources/order", methods=["PUT"])
@login_required_if_no_ano
@admin_only
def download_sources_order():
    """Set the sources' order: {"order": [every source id]}. Search lists them in this order."""
    data = request.get_json(silent=True)
    order = data.get("order") if isinstance(data, dict) else None
    all_sources = _all()
    if not isinstance(order, list) or sorted(map(str, order)) != sorted(s["id"] for s in all_sources) \
            or len(set(order)) != len(order):
        return api_error("invalid_value", "order must list every download source id once", 400)
    by_id = {s["id"]: s for s in all_sources}
    sources.store(config, [by_id[i] for i in order], _secrets())
    return jsonify(_settings_payload())


@api_v1.route("/admin/download-sources/sources/<source_id>", methods=["DELETE"])
@login_required_if_no_ano
@admin_only
def download_sources_delete(source_id):
    all_sources = _all()
    kept = [s for s in all_sources if s["id"] != source_id]
    if len(kept) == len(all_sources):
        return api_error("source_not_found", "No such download source", 404)
    sources.store(config, kept, _secrets())
    log.info("%s removed download source %s", current_user.name, source_id)
    return jsonify(_settings_payload())


@api_v1.route("/admin/download-sources/test", methods=["POST"])
@login_required_if_no_ano
@admin_only
def download_sources_test():
    """Check a source: saved ({source}) or not ({kind, url, key}), or saved with unsaved url/key."""
    data = request.get_json(silent=True) or {}
    overrides = {k: data.get(k).strip() for k in ("url", "key") if isinstance(data.get(k), str) and data.get(k).strip()}
    if data.get("source"):
        source = _find(data["source"])
        if source is None:
            return api_error("source_not_found", "No such download source", 404)
    else:
        source = {"id": "", "kind": data.get("kind"), "name": "The download source"}
    if overrides.get("url") and not sources.valid_base_url(overrides["url"]):
        return api_error("invalid_value", "url must start with http:// or https://", 400)
    result = {"reachable": False, "key_valid": False, "ready": False, "detail": None, "info": None, "error": None}
    try:
        result.update(_adapter(source, overrides).test())
    except SourceError as exc:
        result["reachable"] = exc.code not in ("unreachable", "not_configured")
        result["error"] = "The source rejected the API key" if exc.code == "auth" or exc.status in (401, 403) \
            else exc.message
    return jsonify(result)


@api_v1.route("/download-sources")
@login_required_if_no_ano
def download_sources_list():
    """The sources this user may search, and what the web app needs around them."""
    allowed = may_download()
    return jsonify({
        "can_download": allowed,
        "sources": [_public(s) for s in _usable_sources()] if allowed else [],
        # CWA has somewhere to look by itself, also for people who can't search the sources.
        "searchable": bool(_usable_sources()),
        "can_send_to_ereader": bool(getattr(current_user, "kindle_mail", None)),
        "auto_send": bool(getattr(current_user, "auto_send_enabled", False)),
        "requested_shelf": bool(getattr(config, "config_download_requested_shelf", True)),
        "needs_approval": allowed and needs_approval(),
    })


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

def _main_title(title):
    """Without '(edition notes)' or ': subtitle'."""
    text = unicodedata.normalize("NFKC", title or "")
    return re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text).split(":")[0]


def _norm_title(title):
    """The main title in lower case, no accents, in any script."""
    text = unicodedata.normalize("NFKD", _main_title(title))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return re.sub(r"[\W_]+", " ", text).strip()


def _surnames(names):
    out = set()
    for name in names:
        parts = re.sub(r"\d+", " ", _norm_title(name.replace(",", " "))).split()
        if parts:
            out.add(parts[-1])
            if "," in name:  # "Herbert, Frank"
                out.add(_norm_title(name.split(",")[0]))
    return out


def _isbn(value):
    digits = re.sub(r"[^0-9Xx]", "", value or "")
    return digits.upper() if len(digits) in (10, 13) else None


@book_filter.whole_library()  # or a book hidden from the user would later pass for a new one
def _newest_book_id():
    return calibre_db.session.query(func.max(db.Books.id)).scalar() or 0


def find_in_library(title, authors, isbn=None, whole_library=False, after_id=None):
    """The id of a library book that is very likely this one, else None. ``whole_library`` skips the
    signed-in user's view restrictions (for background matching, where there is no user).
    ``after_id`` looks only at books added after that one."""
    if whole_library:
        with book_filter.whole_library():
            return _find_in_library(title, authors, isbn, after_id=after_id)
    return _find_in_library(title, authors, isbn, calibre_db.common_filters(True), after_id)


def _find_in_library(title, authors, isbn=None, restriction=None, after_id=None):
    isbn = _isbn(isbn)
    base = calibre_db.session.query(db.Books)
    if restriction is not None:
        base = base.filter(restriction)
    if after_id is not None:
        base = base.filter(db.Books.id > after_id)
    if isbn:
        hit = (base.join(db.Identifiers, db.Identifiers.book == db.Books.id)
               .filter(func.lower(db.Identifiers.type) == "isbn",
                       func.replace(func.replace(db.Identifiers.val, "-", ""), " ", "") == isbn)
               .first())
        if hit:
            return hit.id
    wanted = _norm_title(title)
    if len(wanted) < 2:
        return None
    # As lower() writes it in calibre's database: in Latin letters. Not from ``wanted``, because
    # without its accent a letter can be written differently ("ё" is "io", "е" is "e").
    first_word = db.lcase(re.search(r"[^\W_]+", _main_title(title)).group()).strip()
    wanted_authors = _surnames(authors)
    for book in base.filter(func.lower(db.Books.title).like("%{}%".format(first_word))).limit(200):
        if _norm_title(book.title) != wanted:
            continue
        if not wanted_authors or wanted_authors & _surnames(
                [a.name.replace("|", ",") for a in book.authors]):  # calibre keeps a comma in a name as "|"
            return book.id
    return None


@api_v1.route("/download-sources/<source_id>/search", methods=["POST"])
@login_required_if_no_ano
def download_sources_search(source_id):
    source, denied = _guard(source_id)
    if denied:
        return denied
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    query = data.get("q")
    if not isinstance(query, str) or not query.strip():
        return api_error("invalid_value", "q must be a non-empty string", 400)
    if len(query) > MAX_QUERY:
        return api_error("invalid_value", "q is too long", 400)
    kind = data.get("kind", "ebooks")
    scope = data.get("scope", "both")
    page = data.get("page", 1)
    if kind not in sources.KINDS:
        return api_error("invalid_value", "kind must be ebooks or audiobooks", 400)
    if scope not in sources.SCOPES:
        return api_error("invalid_value", "scope must be both, title or author", 400)
    if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= 100:
        return api_error("invalid_value", "page must be a whole number from 1 to 100", 400)
    try:
        result = _adapter(source).search(query.strip(), kind=kind, page=page, scope=scope)
    except SourceError as exc:
        return _source_error(exc, source)
    items, own = [], libraries.own(current_user)
    found = [item for item in map(sources.clean_item, result["items"]) if item]
    for item in sources.unique(found, lambda i: i["id"]):
        item["in_library"] = find_in_library(item["title"], item["authors"], item["isbn"])
        # In CWA, but not in your own library: offered as "Add it" instead of a second download.
        item["mine"] = own is None or not item["in_library"] or bool(libraries.of_book(item["in_library"], [own]))
        items.append(item)
    return jsonify({"items": items, "page": page, "found": result["found"], "has_more": result["has_more"],
                    "source": _public(source)})


@api_v1.route("/download-sources/<source_id>/files", methods=["POST"])
@login_required_if_no_ano
def download_sources_files(source_id):
    """Every file a source has for one search result, for a person to choose from. The id of one goes
    back as ``file_id`` with the request or the approval."""
    source, denied = _guard(source_id)
    if denied:
        return denied
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    item_id, title = data.get("item_id"), data.get("title")
    if not isinstance(item_id, str) or not sources.ID_RE.match(item_id):
        return api_error("invalid_value", "item_id must be a source's result id", 400)
    kind = data.get("kind") if data.get("kind") in sources.KINDS else "ebooks"
    authors = data.get("authors") if isinstance(data.get("authors"), list) else []
    if not sources.picks_files(source.get("kind")):
        return api_error("not_supported", "This source has one file per result", 400)
    try:
        found = _adapter(source).releases(
            {"id": item_id, "title": title[:500] if isinstance(title, str) else "",
             "authors": [a for a in authors if isinstance(a, str)][:20]}, kind)
    except SourceError as exc:
        return _source_error(exc, source)
    return jsonify({"items": [{k: f.get(k) for k in ("id", "title", "authors", "format", "language", "size", "availability")}
                              for f in sources.unique(found, lambda f: f["id"])]})


def _file_id(data):
    """The file somebody chose, or None to let the source pick one."""
    value = data.get("file_id") if isinstance(data, dict) else None
    return value if isinstance(value, str) and 0 < len(value) <= 128 else None


# ---------------------------------------------------------------------------
# Downloads
# ---------------------------------------------------------------------------

def _source_names():
    return {s["id"]: s.get("name") or "Download source" for s in _all()}


def _held(row):
    """The book is in, but hidden until an admin approves it on the Review page."""
    import book_review
    return (row["state"] == downloads.IN_LIBRARY and not row.get("delivered") and bool(row["book_id"])
            and book_review.is_held(row["book_id"]))


def _can_cancel(row):
    """A download under way, by its requester or an admin; one that still waits for an admin, by its
    requester (admins decline it). Books on the Upcoming list are taken off that list instead."""
    if row["wanted_id"]:
        return False
    return row["state"] in _MOVING or (row["state"] == downloads.WAITING and row["user_id"] == current_user.id)


def _serialize(row, names=None):
    names = names if names is not None else _source_names()
    held = _held(row)
    return {
        "id": row["id"],
        # None: asked for by title, no source has it.
        "source": None if row["source"] == downloads.ASKED
        else {"id": row["source"], "name": names.get(row["source"], "Removed source")},
        "note": row["note"],
        # On the Upcoming list: CWA looks for it once it is approved.
        "upcoming": bool(row["wanted_id"]),
        "item_id": row["source_id"],
        "title": row["title"],
        "authors": [a for a in row["authors"].split(" & ") if a] if row["authors"] else [],
        "kind": row["kind"],
        "state": "in_review" if held else row["state"],
        "progress": row["progress"],
        "eta_seconds": row["eta_seconds"],
        "book_id": None if held else row["book_id"],
        "error": row["error"],
        "can_cancel": _can_cancel(row),
        "send_to_ereader": bool(row.get("send_to_ereader")),
        "user": {"id": row["user_id"], "name": row["user_name"]},
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _map_status(row, status, name="The download source"):
    """A source's status report -> changes to our request row."""
    if status is None and row["state"] == downloads.IMPORTING:
        return {}  # delivered already; the source may forget it
    if status is None:
        return {"state": downloads.FAILED, "error": "{} no longer knows this download".format(name)}
    if not isinstance(status, dict):
        return {}
    progress = status.get("progress")
    eta = status.get("eta_seconds")
    known = isinstance(progress, (int, float)) and not isinstance(progress, bool) and math.isfinite(progress)
    changes = {"progress": min(max(float(progress), 0.0), 1.0) if known else row["progress"],
               "eta_seconds": eta if isinstance(eta, int) and not isinstance(eta, bool) else None}
    error = status.get("error")[:300] if isinstance(status.get("error"), str) and status.get("error") else None
    state = sources.REMOTE_STATES.get(str(status.get("state")))
    if state == downloads.FAILED:
        changes.update(state=downloads.FAILED, error=error or "{} could not deliver the book".format(name))
    elif state == downloads.IMPORTING:
        changes.update(state=downloads.IMPORTING, error=None, progress=1, eta_seconds=None,
                       delivered_at=row["delivered_at"] or downloads.now())
    elif state:
        # A source may report a problem that doesn't stop the download; show it beside the state.
        changes.update(state=state, error=error)
    else:  # unknown: keep the state, say why
        changes["error"] = error
    files = status.get("files")
    if isinstance(files, list):
        names = [os.path.basename(f)[:255] for f in files if isinstance(f, str) and f.strip()][:20]
        if names:
            changes["files"] = json.dumps(names)
    return changes


def _book_for_files(row):
    """The library book one of the request's delivered files became, from the record ingest
    keeps of each imported file's name (cwa_original_uploads). None when unknown."""
    try:
        names = json.loads(row.get("files") or "[]")
    except ValueError:
        return None
    if not names:
        return None
    book_id = _new_book_for_files(row, names)
    if book_id:
        return book_id
    import original_uploads
    marks = ",".join("?" * len(names))
    with original_uploads._cwa() as cwa:
        hits = cwa.execute("SELECT book_id, book_uuid FROM cwa_original_uploads WHERE filename IN ({}) "
                           "ORDER BY rowid DESC".format(marks), names).fetchall()
    for book_id, book_uuid in hits:
        book = calibre_db.session.query(db.Books.id).filter(db.Books.id == book_id, db.Books.uuid == book_uuid).first()
        if book:
            return int(book_id)
    return None


def _new_book_for_files(row, names):
    """The book that arrived after the request and came from one of these files. The person may have
    chosen a file with another title than the request, and the source may have changed the name a little."""
    after = row.get("after_book_id")
    if after is None:
        return None
    import original_uploads
    with original_uploads._cwa() as cwa:
        imported = cwa.execute("SELECT book_id, book_uuid, filename FROM cwa_original_uploads WHERE book_id > ? "
                               "ORDER BY book_id", (after,)).fetchall()
    wanted = [match.words(n) for n in names]
    new = calibre_db.session.query(db.Books).filter(db.Books.id > after)
    for book_id, uuid, filename in imported:
        if match.words(filename) in wanted and new.filter(db.Books.id == book_id, db.Books.uuid == uuid).first():
            return int(book_id)
    # The source gave the file a name of its own: the new book whose title and author are in the release's name.
    best = (match.NO, None)
    for book in new.order_by(db.Books.id.desc()).limit(50):
        described = {"title": book.title, "authors": [a.name.replace("|", ",") for a in book.authors]}
        for name in names:
            stem = os.path.splitext(name)[0]
            if match.surnames(described["authors"]) & set(match.words(stem)):
                best = max(best, (match.grade_release(described, stem)[0], book.id), key=lambda g: g[0])
    return best[1]


# How long handing a request over to its source may take, with Shelfmark's slow file search.
HAND_OVER = 600


def _being_handed_over(row, age):
    """The source is being asked right now, so it doesn't know the request yet."""
    return row["state"] == downloads.QUEUED and not row["remote_id"] and age < HAND_OVER


def _refresh(rows, match_now=False):
    """Bring active requests up to date from their sources; returns the rows as they are now."""
    now = time.time()
    out, refreshed, adapters, silent = [], 0, {}, set()
    by_id = {s["id"]: s for s in _usable_sources()}
    for row in rows:
        source = by_id.get(row["source"])
        # Delivered, but the source hasn't said yet which file that was.
        unnamed = row["state"] == downloads.IMPORTING and not row["files"] and source \
            and sources.matches_by_title(source.get("kind"))
        stale = row["state"] in _MOVING or unnamed
        if stale and source and refreshed < MAX_REFRESH and source["id"] not in silent:
            age = now - _seconds(row["updated_at"])
            every = REFRESH_EVERY
            if (age >= every or row["progress"] is None) and not _being_handed_over(row, age):
                refreshed += 1
                try:
                    adapter = adapters.get(source["id"]) or adapters.setdefault(source["id"], _adapter(source))
                    changes = _map_status(row, adapter.status(row["client_ref"], row["remote_id"]),
                                          source.get("name") or "The download source")
                    if changes:
                        # Unless somebody cancelled it while the source was answering.
                        row = downloads.update(row["id"], only_from=row["state"], **changes)
                except SourceError as exc:
                    log.debug("Status of download request %s failed: %s", row["id"], exc)
                    if exc.code == "unreachable":  # the others would each wait for it as well
                        silent.add(source["id"])
                except Exception as exc:  # an answer nobody expected must not stop the other requests
                    log.warning("Status of download request %s failed: %s", row["id"], exc)
        # A source that was removed or turned off can't say how it went, but its file may still arrive.
        gone = source is None and row["state"] in _MOVING and row["remote_id"]
        if gone or (row["state"] == downloads.IMPORTING and not row["book_id"]
                    and (source is None or sources.matches_by_title(source.get("kind")))):
            row = _match_import(row, now, match_now)
        if row["wanted_id"] and row["state"] == downloads.FAILED:
            from .upcoming import give_back
            row = give_back(row, row["error"] or "The download failed")
        elif row["wanted_id"] and row["state"] in _MOVING \
                and _asked_ago(row, now) > MATCH_GIVE_UP:
            # Nobody watches this one. If it does arrive later, the import still ends the wait.
            from .upcoming import give_back
            row = give_back(row, "The download didn't finish within a day")
        if row["state"] == downloads.IN_LIBRARY and not row.get("delivered") and row["book_id"]:
            deliver(row)
            if row["wanted_id"]:  # it may have been the wrong book
                row = downloads.get(row["id"])
        out.append(row)
    return out


def _seconds(stamp):
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))


def _asked_ago(row, now):
    """Seconds since the source was asked for this download."""
    return now - _seconds(row.get("started_at") or row["created_at"])


# A requester who may not see the new book still has a finished request.
@book_filter.whole_library()
def _match_import(row, now, match_now=False):
    """A delivered file with no import manifest: find the book it became, by the file names the
    source reported, else by title and author. Gives up MATCH_GIVE_UP after the source was asked."""
    if not match_now and now - _seconds(row["updated_at"]) < MATCH_EVERY:
        return row
    try:
        book_id = _book_for_files(row)
        if not book_id:
            authors = [a for a in (row.get("authors") or "").split(" & ") if a]
            if row["wanted_id"]:
                from .upcoming import find_book
                book_id = find_book(row)
            else:
                after = row.get("after_book_id")
                book_id = find_in_library(row.get("title") or "", authors, whole_library=True, after_id=after)
                if not book_id and after is not None and row["state"] == downloads.IMPORTING \
                        and now - _seconds(row["delivered_at"] or row["updated_at"]) > OLD_BOOK_AFTER:
                    # The file became part of a book that was here before.
                    book_id = find_in_library(row.get("title") or "", authors, whole_library=True)
    except Exception as exc:  # the library may be busy; try again on the next refresh
        log.warning("Looking for download request %s in the library failed: %s", row["id"], exc)
        return row
    if book_id:
        log.info("Download request %s matched library book %s", row["id"], book_id)
        return downloads.update(row["id"], state=downloads.IN_LIBRARY, book_id=book_id, error=None)
    if _asked_ago(row, now) > MATCH_GIVE_UP:
        why = "The file was delivered but no matching book reached the library" \
            if row["state"] == downloads.IMPORTING else "Its download source was removed or turned off"
        return downloads.update(row["id"], state=downloads.FAILED, error=why)
    # Touch the row so the next look waits MATCH_EVERY again.
    return downloads.update(row["id"], error=None) if row["state"] == downloads.IMPORTING else row


def _visible(row):
    return row is not None and (_decides(row) or row["user_id"] == current_user.id)


def _decides(row):
    """Administrators answer every request, a child's named adults that child's."""
    return current_user.role_admin() or row["user_id"] in libraries.approver_of(current_user)


def _wanted_libraries(data):
    """The libraries a request body names, or None. Raises libraries.NotATarget."""
    return libraries.checked_targets(current_user, data["libraries"]) if data.get("libraries") is not None else None


@api_v1.route("/downloads", methods=["POST"])
@login_required_if_no_ano
def downloads_request():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    source, denied = _guard(data.get("source") if isinstance(data.get("source"), str) else "")
    if denied:
        return denied
    item_id = data.get("item_id")
    if isinstance(item_id, int) and not isinstance(item_id, bool):
        item_id = str(item_id)
    if not isinstance(item_id, str) or not sources.ID_RE.match(item_id):
        return api_error("invalid_value", "item_id must be a source's result id", 400)
    try:
        library_ids = _wanted_libraries(data)
    except libraries.NotATarget as exc:
        return api_error("invalid_library", str(exc), 400)
    title = data.get("title")[:500] if isinstance(data.get("title"), str) else ""
    authors = [a for a in data.get("authors", []) if isinstance(a, str)][:20] \
        if isinstance(data.get("authors"), list) else []
    isbn = data.get("isbn") if isinstance(data.get("isbn"), str) else None
    kind = data.get("kind") if data.get("kind") in sources.KINDS else "ebooks"
    send_to_ereader = data.get("send_to_ereader", False)
    if not isinstance(send_to_ereader, bool):
        return api_error("invalid_value", "send_to_ereader must be true or false", 400)
    if send_to_ereader and not current_user.kindle_mail:
        return api_error("no_ereader_email", "Add your e-reader email in your profile first", 400)
    if not current_user.role_admin() and downloads.count_recent(current_user.id, 3600) >= MAX_REQUESTS_PER_HOUR:
        return api_error("rate_limited", "That's {} requests in the last hour. Try again later.".format(
            MAX_REQUESTS_PER_HOUR), 429)
    if title and not data.get("force"):
        existing = find_in_library(title, authors, isbn)
        if existing:
            return jsonify({"error": {"code": "already_in_library", "message": "This book is already in the library",
                                      "book_id": existing}}), 409

    waits = needs_approval()
    if waits:
        asked = downloads.find_waiting(current_user.id, source["id"], item_id, kind)
        if asked:
            return jsonify({"download": _serialize(asked), "duplicate": True, "message": None}), 202
    row = downloads.add(user_id=current_user.id, user_name=current_user.name, source=source["id"],
                        source_id=item_id, title=title, authors=" & ".join(authors)[:500], kind=kind,
                        send_to_ereader=send_to_ereader, isbn=isbn[:40] if isbn else None,
                        state=downloads.WAITING if waits else downloads.QUEUED, after_book_id=_newest_book_id(),
                        libraries=library_ids)
    if waits:
        log.info("%s asked for item %s of download source %s; request %s waits for an admin", current_user.name,
                 item_id, source["id"], row["id"])
        return jsonify({"download": _serialize(row), "duplicate": False, "message": None}), 202
    try:
        row, added = _hand_over(row, source, _file_id(data))
    except SourceError as exc:
        if exc.code == "pick_file":  # not a failed download: the person chooses a file next
            downloads.remove(row["id"], (downloads.QUEUED,))
            return _source_error(exc, source)
        downloads.update(row["id"], state=downloads.FAILED, error=exc.message[:300])
        return _source_error(exc, source)
    return jsonify({"download": _serialize(row), "duplicate": added["duplicate"], "message": added["message"]}), 202


@api_v1.route("/downloads/ask", methods=["POST"])
@login_required_if_no_ano
def downloads_ask():
    """Ask an admin for a book by title: {title, author?, note?, send_to_ereader?, force?}."""
    if not may_ask():
        return api_error("forbidden", "You are not allowed to request books here", 403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    text = {}
    for key, longest in (("title", 500), ("author", 500), ("note", MAX_NOTE)):
        value = data.get(key) or ""
        if not isinstance(value, str) or len(value) > longest:
            return api_error("invalid_value", "{} must be text of at most {} characters".format(key, longest), 400)
        text[key] = value.strip()
    try:
        library_ids = _wanted_libraries(data)
    except libraries.NotATarget as exc:
        return api_error("invalid_library", str(exc), 400)
    if not text["title"]:
        return api_error("invalid_value", "Which book? Fill in the title", 400)
    send_to_ereader = data.get("send_to_ereader", False)
    if not isinstance(send_to_ereader, bool):
        return api_error("invalid_value", "send_to_ereader must be true or false", 400)
    if send_to_ereader and not current_user.kindle_mail:
        return api_error("no_ereader_email", "Add your e-reader email in your profile first", 400)
    for asked in downloads.list_asked(current_user.id):
        if asked["wanted_id"]:
            continue
        if (asked["title"].casefold(), asked["authors"].casefold()) == (text["title"].casefold(),
                                                                        text["author"].casefold()):
            return jsonify({"download": _serialize(asked), "duplicate": True}), 202
    if not current_user.role_admin() and downloads.count_recent(current_user.id, 3600) >= MAX_REQUESTS_PER_HOUR:
        return api_error("rate_limited", "That's {} requests in the last hour. Try again later.".format(
            MAX_REQUESTS_PER_HOUR), 429)
    # A child gets the same answer whether the book is here or not; the adult who answers sees it.
    if not data.get("force") and not current_user.limited():
        existing = find_in_library(text["title"], [text["author"]] if text["author"] else [])
        if existing:
            return jsonify({"error": {"code": "already_in_library", "message": "This book is already in the library",
                                      "book_id": existing}}), 409
    row = downloads.add(user_id=current_user.id, user_name=current_user.name, source=downloads.ASKED, source_id="",
                        title=text["title"], authors=text["author"], note=text["note"],
                        send_to_ereader=send_to_ereader, state=downloads.WAITING,
                        after_book_id=_newest_book_id(), libraries=library_ids)
    log.info("%s asked for a book by title (request %s)", current_user.name, row["id"])
    return jsonify({"download": _serialize(row), "duplicate": False}), 202


def _fulfil(row, book_id):
    """The book a request asked for is here. Returns the row, or None when it was settled already."""
    row = downloads.move(row["id"], (downloads.WAITING, downloads.LOOKING), downloads.IN_LIBRARY, book_id=book_id)
    if row is not None:
        deliver(row)
        row = downloads.get(row["id"])
    return row


def match_asked():
    """Settle requests for a book by title whose book has been added since. Needs an author: a title
    alone could be another book. Returns how many were settled."""
    from .upcoming import find_book
    done = 0
    for row in downloads.list_asked():
        if not row["authors"]:
            continue
        try:
            child = ub.session.query(ub.User).filter(ub.User.id == row["user_id"]).first()
            if child is not None and child.limited() and row["state"] == downloads.WAITING:
                # Only a book somebody has let them have, or asking would open every new one.
                with book_filter.whole_library():
                    book_id = _find_in_library(row["title"], [row["authors"]],
                                               restriction=calibre_db._restrictions(child, notify=False))
                if book_id:
                    done += _fulfil(row, book_id) is not None
                continue
            book_id = find_book(row) if row["wanted_id"] else find_in_library(
                row["title"], [row["authors"]], whole_library=True, after_id=row["after_book_id"] or 0)
            if book_id and _fulfil(row, book_id):
                log.info("Request %s matched library book %s", row["id"], book_id)
                done += 1
        except Exception as exc:  # the library may be busy; the next import tries again
            log.warning("Looking for requested book %s in the library failed: %s", row["id"], exc)
    return done


@api_v1.route("/downloads/<int:request_id>/link", methods=["POST"])
@login_required_if_no_ano
def downloads_link(request_id):
    """Say which library book ({book_id}) a request for a book by title is about."""
    data = request.get_json(silent=True)
    book_id = data.get("book_id") if isinstance(data, dict) else None
    if not isinstance(book_id, int) or isinstance(book_id, bool):
        return api_error("invalid_value", "book_id must be a book's id", 400)
    row = downloads.get(request_id)
    if row is None or not _decides(row) or row["source"] != downloads.ASKED:
        return api_error("not_found", "No such request", 404)
    if calibre_db.get_book(book_id) is None:
        return api_error("not_found", "No such book", 404)
    row = _fulfil(row, book_id)
    if row is None:
        return _decided_already()
    log.info("%s linked request %s to book %s", current_user.name, request_id, book_id)
    return jsonify(_serialize(row))


def _hand_over(row, source, file_id=None):
    """Ask the source for a recorded request, or for one file of it. Returns (row, the source's
    answer); raises SourceError."""
    adapter = _adapter(source)
    item = {"id": row["source_id"], "title": row["title"], "isbn": row["isbn"],
            "authors": [a for a in row["authors"].split(" & ") if a]}
    chosen = {}
    if file_id and adapter.has_releases:
        # Looked up again, so that only a file the source lists itself can be sent to it.
        found = next((f for f in adapter.releases(item, row["kind"]) if f["id"] == file_id), None)
        if found is None:
            raise SourceError("not_found", "That file is no longer listed. Choose another one.", 404)
        chosen["release"] = found["raw"]
    added = adapter.request(item, row["client_ref"], row["user_name"], kind=row["kind"], **chosen)
    log.info("Asked download source %s for item %s for %s (request %s)", source["id"], row["source_id"],
             row["user_name"], row["id"])
    return downloads.update(row["id"], remote_id=added["remote_id"], state=downloads.DOWNLOADING, progress=0.0,
                            error=None, started_at=downloads.now()), added


_DECIDABLE = (downloads.WAITING, downloads.DECLINED)  # a declined request can still be approved


def _decided_already():
    return api_error("already_decided", "This request was already approved or declined", 409)


@api_v1.route("/downloads/<int:request_id>/approve", methods=["POST"])
@login_required_if_no_ano
@admin_only
def downloads_approve(request_id):
    """Send a waiting (or declined) request to its source. When the source refuses or can't be
    reached, the request goes back to where it was, so it can be tried again."""
    before = downloads.get(request_id)
    if before is None:
        return api_error("not_found", "No such download", 404)
    if before["state"] not in _DECIDABLE:
        return _decided_already()
    if before["wanted_id"]:
        row = downloads.move(request_id, (before["state"],), downloads.LOOKING)
        if row is None:
            return _decided_already()
        log.info("%s approved request %s for an upcoming book", current_user.name, request_id)
        return jsonify(_serialize(row))
    if before["source"] == downloads.ASKED:
        return api_error("no_source", "No source has this book. Add it to the library, or link one", 409)
    source = _find(before["source"])
    if not _usable(source):
        return api_error("source_not_found", "This request's download source was removed or turned off", 409)
    row = downloads.move(request_id, (before["state"],), downloads.QUEUED)
    if row is None:
        return _decided_already()
    try:
        row, __ = _hand_over(row, source, _file_id(request.get_json(silent=True)))
    except Exception as exc:
        downloads.update(request_id, state=before["state"], error=before["error"])
        if isinstance(exc, SourceError):
            return _source_error(exc, source)
        raise
    log.info("%s approved download request %s", current_user.name, request_id)
    return jsonify(_serialize(row))


@api_v1.route("/downloads/<int:request_id>/decline", methods=["POST"])
@login_required_if_no_ano
def downloads_decline(request_id):
    """Turn a waiting request down. Body: {reason?}, shown to the person who asked."""
    data = request.get_json(silent=True) or {}
    reason = data.get("reason") if isinstance(data, dict) else 0
    if reason is not None and not isinstance(reason, str):
        return api_error("invalid_value", "reason must be text", 400)
    reason = (reason or "").strip()
    if len(reason) > MAX_REASON:
        return api_error("invalid_value", "Keep the reason under {} characters".format(MAX_REASON), 400)
    asked = downloads.get(request_id)
    if asked is None or not _decides(asked):
        return api_error("not_found", "No such download", 404)
    row = downloads.move(request_id, (downloads.WAITING,), downloads.DECLINED, error=reason or None)
    if row is None:
        return _decided_already()
    log.info("%s declined download request %s", current_user.name, request_id)
    return jsonify(_serialize(row))


@api_v1.route("/downloads/<int:request_id>/cancel", methods=["POST"])
@login_required_if_no_ano
def downloads_cancel(request_id):
    """Stop a request, at its source too. A source that can't be told to stop may still deliver the book."""
    before = downloads.get(request_id)
    if not _visible(before):
        return api_error("not_found", "No such download", 404)
    if not _can_cancel(before):
        return api_error("not_cancellable", "This request can't be cancelled any more", 409)
    waiting = before["state"] == downloads.WAITING
    if not waiting and not before["remote_id"] and before["state"] == downloads.QUEUED:
        return api_error("still_sending", "This request is still being sent. Try again in a moment", 409)
    who = None if before["user_id"] == current_user.id else "Cancelled by {}".format(current_user.name)
    # First here, so that the next status check doesn't report the stopped download as failed.
    row = downloads.move(request_id, (before["state"],), downloads.CANCELLED, error=who)
    if row is None:
        return api_error("not_cancellable", "This request has just moved on. Look again", 409)
    source = _find(before["source"])
    if not waiting and _usable(source):
        stopped = False
        try:
            stopped = _adapter(source).cancel(before["client_ref"], before["remote_id"])
        except SourceError as exc:
            return _source_error(exc, source)
        finally:
            if stopped is False:
                downloads.update(request_id, only_from=downloads.CANCELLED, state=before["state"],
                                 error=before["error"])
        if stopped is False:
            return api_error("not_cancellable", "The download has already finished", 409)
        if stopped is None:
            note = "{} can't be told to stop, so the book may still arrive".format(source.get("name") or "The source")
            row = downloads.update(request_id, only_from=downloads.CANCELLED,
                                   error=". ".join(t for t in (who, note) if t))
    log.info("%s cancelled download request %s", current_user.name, request_id)
    return jsonify(_serialize(row))


@api_v1.route("/downloads")
@login_required_if_no_ano
def downloads_list():
    """Your requests, newest first (?all=1: the ones you answer too). ?active=1 lists only
    those a source is working on, ?waiting=1 only those nobody has answered yet (for who answers them with
    ``in_library``, a book that looks the same) and ?waiting=0 all but those. ?children=1: only
    what the children this account answers for asked; ?children=0: nothing they asked."""
    everyone = request.args.get("all") in ("1", "true")
    only_children = request.args.get("children") in ("1", "true")
    children = libraries.approver_of(current_user) if everyone and not current_user.role_admin() else set()
    limit = min(max(request.args.get("limit", 50, type=int) or 50, 1), 200)
    offset = max(request.args.get("offset", 0, type=int) or 0, 0)
    if current_user.role_admin():
        match_asked()  # catches a book whose import couldn't tell the web app
    waiting = {"1": True, "0": False}.get(request.args.get("waiting"))
    whose = current_user.id
    if everyone:
        whose = None if current_user.role_admin() else {current_user.id} | children
    if only_children:
        everyone, whose = True, libraries.answers_for(current_user)
        children = whose
    leave_out = libraries.answers_for(current_user) if request.args.get("children") in ("0", "false") else ()
    rows, total = downloads.list_requests(whose, but=leave_out, limit=limit, offset=offset, waiting=waiting,
                                          active_only=request.args.get("active") in ("1", "true"))
    rows = _refresh(rows)
    names = _source_names()
    items = [_serialize(r, names) for r in rows]
    if waiting and (current_user.role_admin() or children):
        for item, row in zip(items, rows):
            item["in_library"] = find_in_library(row["title"], item["authors"], row["isbn"],
                                                 whole_library=current_user.role_admin())
    return jsonify({"items": items, "total": total,
                    "active": sum(1 for r in rows if r["state"] not in downloads.IDLE_STATES)})


@api_v1.route("/downloads/<int:request_id>")
@login_required_if_no_ano
def downloads_status(request_id):
    row = downloads.get(request_id)
    if not _visible(row):
        return api_error("not_found", "No such download", 404)
    return jsonify(_serialize(_refresh([row])[0]))


# ---------------------------------------------------------------------------
# After the import: Requested shelf and e-reader
# ---------------------------------------------------------------------------

def _requested_shelf(user):
    shelf = (ub.session.query(ub.Shelf)
             .filter(ub.Shelf.user_id == user.id, ub.Shelf.name == REQUESTED_SHELF, ub.Shelf.is_public == 0)
             .first())
    if shelf is None:
        shelf = ub.Shelf(name=REQUESTED_SHELF, is_public=0, user_id=user.id)
        ub.session.add(shelf)
        ub.session.flush()
    return shelf


def _shelve(user, book_id):
    shelf = _requested_shelf(user)
    linked = (ub.session.query(ub.BookShelf)
              .filter(ub.BookShelf.shelf == shelf.id, ub.BookShelf.book_id == book_id).first())
    if linked is None:
        shelf.books.append(ub.BookShelf(shelf=shelf.id, book_id=book_id, order=next_shelf_order(shelf.id)))
        shelf.last_modified = datetime.now(timezone.utc)
    ub.session.commit()


def _send_to_ereader(user, book):
    """Queue the same email the book page's Send to e-reader button sends. Returns an error or None."""
    options = helper.check_send_to_ereader(book) or []
    if not options:
        return "no format of this book can be sent to an e-reader"
    option = options[0]
    return helper.send_mail(book.id, option["format"], int(option["convert"]), user.kindle_mail,
                            config.get_book_path(), user.name, user.kindle_mail_subject)


def _is_new(row, book):
    """Whether this request brought the book. One that was here before stays hidden from accounts
    that may not see it: asking for a book must not be a way around that."""
    if row["source"] == downloads.ASKED:  # an admin linked it, or it came later
        return True
    return row["after_book_id"] is not None and book.id > row["after_book_id"]


def _may_see(user, book):
    """Whether a child's account has the book, which deliver() reads whatever the account may see."""
    return not user.limited() or calibre_db.session.query(db.Books.id).filter(
        db.Books.id == book.id, calibre_db._restrictions(user, notify=False)).first() is not None


@book_filter.whole_library()  # or a book hidden from whoever refreshes the list would never settle
def deliver(row):
    """Run a newly imported request's post-import steps once: shelf it, email it if asked.

    Returns True when the steps ran (now or earlier), False when the book isn't readable yet
    or waits for review, and a later call should try again.
    """
    if row.get("delivered"):
        return True
    if row.get("wanted_id"):
        from .upcoming import is_wrong_book, settle_others
        if is_wrong_book(row):
            return False
    if _held(row):
        return False
    if not downloads.claim_delivery(row["id"]):
        return True  # someone else took it
    try:
        user = ub.session.query(ub.User).filter(ub.User.id == row["user_id"]).first()
        if user is None:
            return True
        book = calibre_db.get_book(row["book_id"])
        if book is None:
            # This process hasn't seen the new book yet (its library session predates the import).
            downloads.release_delivery(row["id"])
            return False
        was_new_there = user.auto_send_enabled and libraries.device_library(user) is not None \
            and not libraries.of_book(book.id, [libraries.device_library(user)])
        try:
            if _is_new(row, book) or not user.limited():
                libraries.place_requested(user, book, json.loads(row["libraries"]) if row["libraries"] else None)
        except Exception as exc:  # noqa: BLE001 - the book is in either way
            ub.session.rollback()
            log.warning("Could not put book %s into %s's library: %s", book.id, user.name, exc)
        if getattr(config, "config_download_requested_shelf", True):
            try:
                _shelve(user, book.id)
            except Exception as exc:  # noqa: BLE001 - the book is in the library either way
                ub.session.rollback()
                log.warning("Could not put book %s on %s's Requested shelf: %s", book.id, user.name, exc)
        # Auto-send already emails every new book to people who turned it on; don't send twice.
        if row.get("send_to_ereader") and user.kindle_mail and (was_new_there or not user.auto_send_enabled) \
                and _may_see(user, book):
            error = _send_to_ereader(user, book)
            if error:
                log.warning("Could not send requested book %s to %s's e-reader: %s", book.id, user.name, error)
            else:
                log.info("Sending requested book %s to %s's e-reader", book.id, user.name)
        if row.get("wanted_id"):
            settle_others(row)
        return True
    except Exception:
        downloads.release_delivery(row["id"])
        raise


def check_open_requests():
    """Refresh every open request now, matching delivered files to new books right away, and
    books people asked for by title.
    Returns how many requests are in the library afterwards."""
    match_asked()
    rows, __ = downloads.list_requests(None, limit=200, active_only=True)
    return sum(1 for r in _refresh(rows, match_now=True) if r["state"] == downloads.IN_LIBRARY)


_poller = None


def start_poller(app):
    """Check open requests every POLL_SECONDS in this process while it leads the web workers
    (cps/services/scheduler_leader.py), so requests move on with nobody watching. Idle when no
    request is open: one small cwa.db query per tick."""
    global _poller
    if _poller is not None and _poller.is_alive():
        return _poller
    import threading
    from ..services import scheduler_leader

    def loop():
        while threading.current_thread() is _poller:  # ends when replaced, so tests can stop it
            time.sleep(POLL_SECONDS)
            if not scheduler_leader.is_leader():
                continue
            try:
                if not downloads.has_open():
                    continue
                with app.app_context():
                    check_open_requests()
            except Exception as exc:  # never let a bad tick stop the poller
                log.warning("Checking open download requests failed: %s", exc)

    _poller = threading.Thread(target=loop, name="cwa-download-requests", daemon=True)
    _poller.start()
    return _poller


def deliver_pending(client_ref=None, book_ids=None):
    """Post-import steps for one request (by client_ref), for the requests that became
    ``book_ids``, or for every request still waiting."""
    rows = [downloads.get_by_ref(client_ref)] if client_ref else downloads.undelivered(book_ids=book_ids)
    done = 0
    for row in rows:
        if row and row["state"] == downloads.IN_LIBRARY and row["book_id"] and deliver(row):
            done += 1
    return done
