# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Online metadata lookup for the edit page.

Wraps the same providers (cps/metadata_provider) and the same per-user and global
enablement as the classic /metadata/provider and /metadata/search routes, with the
edit permission the classic edit page needs. Results are normalized so a client can
apply them field by field to PATCH /books/:id.

Also what automatic fetching (cps/metadata_helper.py) changed on a book, with undo, and
the admin's run over existing books that lack something.
"""

import os
import re
import shutil
import time
from dataclasses import asdict
from datetime import datetime, timezone
from functools import partial

from flask import request, jsonify, url_for, copy_current_request_context
from flask_babel import get_locale
from sqlalchemy.exc import IntegrityError, InvalidRequestError, OperationalError
from sqlalchemy.orm.attributes import flag_modified

from . import api_v1, api_error
from .. import calibre_db, config, editbooks, fs, isoLanguages, logger, ub
from ..services import lookups, metadata_history
from ..cw_login import current_user
import value_rules  # scripts/value_rules.py

log = logger.create()

MAX_QUERY = 500


def _sm():
    # Imported lazily: loading it imports every provider module.
    from .. import search_metadata
    return search_metadata


def _providers():
    sm = _sm()
    sm.refresh_if_changed()
    return sm.cl


def _global_enabled():
    return _sm()._get_global_provider_enabled_map()


def _check_edit():
    if not (current_user.role_edit() or current_user.role_admin()):
        return api_error("forbidden", "You are not allowed to edit books", 403)
    return None


def _user_active():
    return (current_user.view_settings or {}).get("metadata", {}) or {}


def _provider_json(c, active, global_enabled):
    globally = bool(global_enabled.get(c.__id__, True))
    return {
        "id": c.__id__,
        "name": c.__name__,
        "active": bool(active.get(c.__id__, True)),
        "globally_enabled": globally,
    }


@api_v1.route("/metadata/providers")
def metadata_providers():
    denied = _check_edit()
    if denied:
        return denied
    active = _user_active()
    global_enabled = _global_enabled()
    return jsonify({"providers": [_provider_json(c, active, global_enabled) for c in _providers()]})


@api_v1.route("/metadata/providers/<provider_id>", methods=["PATCH"])
def metadata_provider_toggle(provider_id):
    denied = _check_edit()
    if denied:
        return denied
    provider = next((c for c in _providers() if c.__id__ == provider_id), None)
    if provider is None:
        return api_error("not_found", "No such metadata provider", 404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("active"), bool):
        return api_error("invalid_request", "active: Expected a boolean", 400)
    settings = dict(current_user.view_settings or {})
    active = dict(settings.get("metadata", {}) or {})
    active[provider_id] = payload["active"]
    settings["metadata"] = active
    current_user.view_settings = settings
    try:
        try:
            flag_modified(current_user, "view_settings")
        except AttributeError:
            pass
        ub.session.commit()
    except (InvalidRequestError, OperationalError) as exc:
        ub.session.rollback()
        log.error("Could not save metadata provider state: %s", exc)
        return api_error("database_error", "Could not save the provider setting", 500)
    return jsonify(_provider_json(provider, active, _global_enabled()))


def _language_codes(names, locale):
    codes = []
    rest = []
    for raw in names or []:
        if not isinstance(raw, str) or not raw.strip():
            continue
        value = raw.strip()
        code = None
        try:
            if len(value) == 3 and value.isalpha() and value.islower():
                code = value
            elif len(value) == 2 and value.isalpha():
                code = isoLanguages.get_lang3(value.lower()) or None
        except Exception:
            code = None
        if code:
            codes.append(code)
        else:
            rest.append(value)
    if rest:
        for loc in (locale, "en"):
            try:
                found = isoLanguages.get_language_code_from_name(loc, rest)
            except Exception:
                found = []
            codes.extend(found)
            if found:
                break
    out = []
    for c in codes:
        if c not in out:
            out.append(c)
    return out


def _distinct(values, separator):
    """The usable strings of a provider's list, once each: some repeat a tag, or only its case differs.
    "Fiction, General" as one tag and "Ann & Bob" as one author become two, as in calibre: the
    edit page can't save them as one."""
    out = {}
    for value in values or []:
        for part in re.split(separator, value) if isinstance(value, str) else ():
            if part.strip():
                out.setdefault(part.strip().casefold(), part.strip())
    return list(out.values())


def _normalize(record, static_cover, locale):
    data = asdict(record) if not isinstance(record, dict) else dict(record)
    source = data.get("source") or {}
    cover = data.get("cover") or None
    if cover and (cover == static_cover or cover.endswith("generic_cover.svg")):
        cover = None
    try:
        rating = float(data.get("rating") or 0)
    except (TypeError, ValueError):
        rating = 0
    try:
        series_index = float(data.get("series_index")) if data.get("series_index") not in (None, "") else None
    except (TypeError, ValueError):
        series_index = None
    raw_langs = [x for x in (data.get("languages") or []) if isinstance(x, str)]
    return {
        "id": str(data.get("id", "")),
        "title": data.get("title") or "",
        "authors": _distinct(data.get("authors"), "&"),
        "description": data.get("description") or "",
        "publisher": data.get("publisher") or None,
        "publishedDate": data.get("publishedDate") or None,
        "tags": _distinct(data.get("tags"), ","),
        # Providers report 0-5 stars; the library stores 0-10.
        "rating": rating,
        "series": data.get("series") or None,
        "series_index": series_index,
        "languages": _language_codes(raw_langs, locale),
        "language_names": raw_langs,
        "identifiers": {str(k): str(v) for k, v in (data.get("identifiers") or {}).items() if v not in (None, "")},
        "cover_url": cover,
        "url": data.get("url") or None,
        "source": {
            "id": source.get("id") or "",
            "name": source.get("description") or source.get("id") or "",
            "link": source.get("link") or "",
        },
    }


@api_v1.route("/metadata/search", methods=["POST"])
def metadata_search_api():
    denied = _check_edit()
    if denied:
        return denied
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("query"), str):
        return api_error("invalid_request", "query: Expected a string", 400)
    query = payload["query"].strip()
    if not query:
        return api_error("invalid_request", "query: A search term is required", 400)
    if len(query) > MAX_QUERY:
        return api_error("invalid_request", "query: Too long", 400)
    wanted = payload.get("providers")
    if wanted is not None and (not isinstance(wanted, list) or not all(isinstance(p, str) for p in wanted)):
        return api_error("invalid_request", "providers: Expected a list of provider ids", 400)

    book_language = payload.get("language")
    if book_language is not None and (not isinstance(book_language, str) or len(book_language) > 16):
        return api_error("invalid_request", "language: Expected a language code", 400)

    active = _user_active()
    global_enabled = _global_enabled()
    locale = str(get_locale() or "en")
    static_cover = url_for("static", filename="generic_cover.svg")
    chosen = [c for c in _providers()
              if bool(global_enabled.get(c.__id__, True))
              and (c.__id__ in wanted if wanted is not None else active.get(c.__id__, True))]

    results, failed, blocked = [], [], []
    outcome = None
    if chosen:
        by_id = {c.__id__: c for c in chosen}
        outcome = lookups.run_lookups(
            [(c.__id__, partial(copy_current_request_context(c.search), query, static_cover, locale,
                                **lookups.language_kwargs(c, book_language)))
             for c in chosen])
        for provider_id, exc in outcome.failed.items():
            log.warning("Metadata provider %s failed: %s", by_id[provider_id].__class__.__name__, exc)
            failed.append(provider_id)
        for provider_id in outcome.timed_out:
            log.warning("Metadata provider %s gave no answer in time", provider_id)
            failed.append(provider_id)
        for provider_id in outcome.busy:
            log.warning("Metadata provider %s skipped: earlier searches to it are still running", provider_id)
            failed.append(provider_id)
        blocked = [key for key, reason in outcome.refused.items()
                   if reason == lookups.BLOCKED and not outcome.done.get(key)]
        # A provider that is down, over its limit (Google without a key) or refuses the token
        # mostly returns an empty list, which must not read as "no match".
        for provider_id, records in outcome.done.items():
            reason = outcome.refused.get(provider_id) or getattr(by_id[provider_id], "last_error", None)
            if reason and reason != lookups.BLOCKED and not records:
                log.warning("Metadata provider %s gave no answer: %s", provider_id, reason)
                failed.append(provider_id)
        rules = value_rules.load(known=value_rules.known_in(os.path.join(config.config_calibre_dir, "metadata.db")))
        for c in chosen:
            for record in outcome.done.get(c.__id__) or []:
                if not record:
                    continue
                try:
                    item = _normalize(record, static_cover, locale)
                except Exception as exc:
                    log.debug("Skipping malformed metadata record from %s: %s", c.__id__, exc)
                    continue
                item["provider"] = c.__id__
                # What the editor sees is what gets saved, so the rules come first. Not counted:
                # most results are never used.
                item.update(rules.clean_found(item))
                results.append(item)
    return jsonify({
        "query": query,
        "providers": [c.__id__ for c in chosen],
        "failed": sorted(failed),
        "blocked": sorted(blocked),
        "timed_out": sorted((outcome.timed_out + outcome.busy) if outcome else []),
        "results": results,
    })


# ── automatic fetching: what it changed, undo, and the run over existing books ─────

_FIELD_OF = {"published_date": "pubdate"}      # change log name -> PATCH /books name, where they differ


def _editable_book(book_id):
    """(book, None), or (None, error response)."""
    denied = _check_edit()
    if denied:
        return None, denied
    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
    if not book:
        return None, api_error("not_found", "Book not found", 404)
    return book, None


def _fetch_json(row, book):
    if row is None:
        return None
    current = metadata_history.snapshot(book)
    return {
        "id": row["id"],
        "fetched_at": datetime.fromtimestamp(row["fetched_at"], timezone.utc).isoformat(),
        "providers": row["providers"],
        "changes": [{"field": c["field"], "old": c["old"], "new": c["new"], "provider": c["provider"],
                     "edited_since": not metadata_history.still_as_fetched(c, current)
                     if c["field"] not in ("tags", "identifiers") else False,
                     "kept_cover": bool(c.get("kept"))}
                    for c in row["changes"] if not c.get("undone")],
    }


@api_v1.route("/books/<int:book_id>/metadata-fetch")
def book_metadata_fetch(book_id):
    book, error = _editable_book(book_id)
    if error:
        return error
    return jsonify({"fetch": _fetch_json(metadata_history.latest_change(book.id, book.uuid), book)})


@api_v1.route("/books/<int:book_id>/metadata-fetch/undo", methods=["POST"])
def book_metadata_fetch_undo(book_id):
    """Put back what automatic fetching changed, except fields edited since. ``fields``
    limits it to some of them."""
    book, error = _editable_book(book_id)
    if error:
        return error
    row = metadata_history.latest_change(book.id, book.uuid)
    payload = request.get_json(silent=True)
    if row is None or not isinstance(payload, dict) or payload.get("id") != row["id"]:
        return api_error("not_found", "There is no such change to undo", 404)
    fields = payload.get("fields")
    if fields is not None and not (isinstance(fields, list) and fields and all(isinstance(f, str) for f in fields)):
        return api_error("invalid_request", "'fields' must be a list of field names", 400)
    try:
        kept = undo_fetch(book, row, fields)
    except (InvalidRequestError, OperationalError, IntegrityError) as exc:
        calibre_db.session.rollback()
        log.error("Could not undo the metadata fetch of book %s: %s", book_id, exc)
        return api_error("database_error", "Database error while restoring the book", 500)
    except _UndoFailed as exc:
        calibre_db.session.rollback()
        return api_error("update_failed", str(exc), 500)
    return jsonify({"kept": kept})


class _UndoFailed(Exception):
    pass


def undo_fetch(book, row, fields=None):
    """Undo one row of the change log (metadata_history.latest_change), or only some of its
    fields. Tags and identifiers added by hand since stay. Returns the fields left alone
    because someone edited them; raises when the book can't be saved."""
    changes = [c for c in row["changes"] if not c.get("undone") and (fields is None or c["field"] in fields)]
    kept = _undo(book, changes) if changes else []
    metadata_history.mark_undone(row["id"], None if fields is None else set(fields) - set(kept))
    return kept


def _undo(book, changes):
    """Restore the old values the way an edit on the edit page saves them. Returns the
    fields left alone."""
    from . import edit
    request_start = time.monotonic()
    calibre_db.create_functions(config)
    current = metadata_history.snapshot(book)
    kept, form, cover = [], {}, None
    added_tags, added_identifiers, removed_identifiers = set(), {}, {}
    for change in changes:
        name, old = change["field"], change["old"]
        if name == "tags":
            added_tags = set(change["new"]) - set(old)
        elif name == "identifiers":
            added_identifiers = {k: (v, old.get(k)) for k, v in change["new"].items() if old.get(k) != v}
            removed_identifiers = {k: v for k, v in old.items() if k not in change["new"]}
        elif not metadata_history.still_as_fetched(change, current):
            kept.append(name)
        elif name == "cover":
            cover = change
        elif name == "title":
            form["title"] = old or "Unknown"
        elif name == "authors":
            form["authors"] = " & ".join(old or ["Unknown"])
        elif name == "description":
            form["comments"] = old
        elif name == "series":
            form["series"] = old["name"] if old else ""
            form["series_index"] = (old["index"] if old else "") or "1.0"
        elif name == "rating":
            form["rating"] = str(old / 2) if old else ""
        else:
            form[_FIELD_OF.get(name, name)] = old
    if added_identifiers or removed_identifiers:
        rows = {k: v for k, v in removed_identifiers.items() if k not in current["identifiers"]}
        for ident_type, value in current["identifiers"].items():
            fetched, before = added_identifiers.get(ident_type, (None, None))
            if value == fetched and fetched is not None:
                value = before
            if value:
                rows[ident_type] = value
        for position, (ident_type, value) in enumerate(rows.items()):
            form["identifier-type-{}".format(position)] = ident_type
            form["identifier-val-{}".format(position)] = value
        form["identifiers"] = True
    changed_fields = dict(form)
    modified, message = edit._apply_edit(book, form)
    if message:
        raise _UndoFailed(str(message))
    if added_tags:
        # Not through the form: it splits tags at commas, and some have one.
        for tag in [t for t in book.tags if t.name in added_tags]:
            book.tags.remove(tag)
            modified = True
        changed_fields["tags"] = ",".join(t.name for t in book.tags)
    refresh_cover = False
    if cover is not None:
        restored = _restore_cover(book, cover)
        if restored:
            modified = refresh_cover = True
            changed_fields["cover_url"] = ""
        else:
            kept.append("cover")
    editbooks.commit_book_edit(book, changed_fields, modified, request_start, refresh_cover)
    return kept


def _restore_cover(book, change):
    """Bring back the replaced cover, or take a fetched one off a book that had none."""
    if not change["old"]:
        book.has_cover = 0
        return True
    kept = metadata_history.kept_cover(book.id)
    if not change.get("kept") or not os.path.isfile(kept) or config.config_use_google_drive:
        return False
    try:
        with fs.write_then_replace(os.path.join(config.get_book_path(), book.path, "cover.jpg")) as tmp:
            shutil.copyfile(kept, tmp)
        return True
    except OSError as exc:
        log.error("Could not restore the cover of book %s: %s", book.id, exc)
        return False


def _gap_run(store, kind):
    """The run over books with gaps as Settings shows it, or None when there never was one."""
    jobs = store.list(kind=kind, limit=1)
    if not jobs:
        return None
    job = jobs[0]
    totals = metadata_history.run_totals("gaps", job.payload.get("started") or 0)
    return {"running": job.state in ("queued", "running", "cancel_requested"),
            "stopping": job.state == "cancel_requested", "state": job.state,
            "total": max(int(job.payload.get("total") or 0), totals["tried"]), **totals}


def _gap_status():
    from cwa_db import CWA_DB
    from ..metadata_helper import enabled_fields
    from ..services import task_jobs
    waiting = len(metadata_history.books_with_gaps(enabled_fields(CWA_DB().get_cwa_settings())))
    jobs = task_jobs._jobs_module()
    return {"available": task_jobs.worker_alive(), "waiting": waiting,
            "run": _gap_run(task_jobs.store(), jobs.METADATA_GAPS_KIND)}


def _admin_denied():
    if not current_user.role_admin():
        return api_error("forbidden", "Only an admin can do this", 403)
    return None


@api_v1.route("/admin/metadata/gaps")
def metadata_gaps_status():
    return _admin_denied() or jsonify(_gap_status())


@api_v1.route("/admin/metadata/gaps", methods=["POST"])
def metadata_gaps_start():
    denied = _admin_denied()
    if denied:
        return denied
    from ..services import task_jobs
    status = _gap_status()
    if not status["available"]:
        return api_error("no_worker", "The background worker isn't running, so nothing can be fetched", 503)
    if status["waiting"] and not (status["run"] and status["run"]["running"]):
        jobs = task_jobs._jobs_module()
        task_jobs.store().enqueue(jobs.METADATA_GAPS_KIND, {"started": time.time(), "total": status["waiting"]},
                                  lane=jobs.LANE_FETCH, priority=-10, created_by=current_user.name)
    return jsonify(_gap_status()), 202


@api_v1.route("/admin/metadata/gaps", methods=["DELETE"])
def metadata_gaps_stop():
    denied = _admin_denied()
    if denied:
        return denied
    from ..services import task_jobs
    store = task_jobs.store()
    for job in store.list(kind=task_jobs._jobs_module().METADATA_GAPS_KIND, limit=1):
        store.request_cancel(job.id)
    return jsonify(_gap_status())
