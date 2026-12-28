# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Review page: books ingest added, what looks off about them, and what the automatic
metadata fetch changed (admin only).

Rows come from scripts/book_review.py, what the fetch did from its change log
(cps/services/metadata_history.py). Going back to the file's values runs the same save
as the edit page, so folders, change logs and the enforcer follow as for any other edit.
"""

import json
import os
import shutil
import time
from datetime import datetime, timezone

from flask import jsonify, request, send_file
from markupsafe import Markup
from sqlalchemy.exc import InterfaceError, InvalidRequestError, OperationalError, IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.datastructures import FileStorage

import book_review
import cwa_external_downloads
import cwa_wanted_books

from . import api_v1, api_error, paging
from .bulk import MAX_BULK_IDS, _book_ids
from .cwa import admin_only
from .download_sources import deliver_pending
from .edit import _Invalid, _apply_edit, _form_values, _rollback
from .hardcover import count_waiting as count_hardcover
from .libraries import count_child_requests, count_child_uploads
from .serializers import serialize_book_list_item, serialize_pagination, site_path
from .. import calibre_db, config, db, editbooks, helper, libraries, logger, ub
from ..cw_login import current_user
from ..metadata_helper import apply_closest
from ..pagination import Pagination
from ..services import metadata_history as history
from ..services.worker import WorkerThread
from ..tasks.auto_send import TaskAutoSend
from ..usermanagement import login_required_if_no_ano

log = logger.create()

FILE, FETCHED = "file", "fetched"
# In the order the page shows them.
FLAGS = ("weak_match", "no_match", "possible_duplicate", "missing_basics", "no_cover")
ACTIONS = ("approve", "restore", "apply_match")
FIELDS = ("cover", "title", "authors", "series", "publisher", "published_date", "tags", "rating", "identifiers",
          "description")


def _json(value):
    try:
        data = json.loads(value) if value else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _join():
    """Rows whose book is still in this library."""
    return (db.Books.id == ub.BookReview.book_id) & (db.Books.uuid == ub.BookReview.book_uuid)


def _duplicates(book_ids):
    from cwa_db import CWA_DB
    from ..duplicate_index import books_with_duplicates
    try:
        settings = CWA_DB().get_cwa_settings()
        if not settings.get("duplicate_detection_enabled", 1):
            return set()
        return books_with_duplicates(settings, book_ids, user_id=current_user.id)
    except Exception as exc:  # noqa: BLE001 - the list is useful without this flag
        log.warning("Could not check the Review list for duplicates: %s", exc)
        return set()


def _attempts(rows, with_changes=True):
    """{book id: [what automatic fetching did, oldest first]} since each row's book arrived."""
    found = history.attempts([r.book_id for r in rows], with_changes)
    out = {}
    for row in rows:
        arrived = datetime.strptime(row.added_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        # The row is written right after the import, which can be moments after the fetch.
        out[row.book_id] = [a for a in found.get(row.book_id, ())
                            if a["book_uuid"] == row.book_uuid and a["fetched_at"] >= arrived - 60]
    return out


def _changing(attempts):
    return [a for a in attempts if a["outcome"] == history.APPLIED]


def _is_weak(attempts):
    """Filled in from results that only might be this book, with no sure one among them."""
    return any(a["matches"] and not any(m["grade"] == "sure" for m in a["matches"]) for a in _changing(attempts))


def _is_unmatched(attempts):
    return bool(attempts) and not _changing(attempts) and attempts[-1]["outcome"] in (history.NO_MATCH, history.UNSURE)


def _flags(row, attempts, title, author_sort, has_cover, duplicates):
    unknown = ("", "unknown")
    found = {
        "weak_match": _is_weak(attempts),
        "no_match": _is_unmatched(attempts),
        "possible_duplicate": row.book_id in duplicates,
        "missing_basics": ((title or "").strip().lower() in unknown
                           or (author_sort or "").strip().lower() in unknown),
        "no_cover": not has_cover,
    }
    return [flag for flag in FLAGS if found[flag]]


def _waiting():
    """[(row id, book id, flags, fetching)] for every book not reviewed yet, flagged ones
    first, newest first."""
    review = ub.BookReview
    rows = (calibre_db.session.query(review.id, review.book_id, review.book_uuid, review.added_at,
                                     db.Books.title, db.Books.author_sort, db.Books.has_cover)
            .join(db.Books, _join()).filter(review.reviewed_at.is_(None))
            .order_by(review.added_at.desc(), review.id.desc()).all())
    ids = [r.book_id for r in rows]
    duplicates, attempts, fetching = _duplicates(ids), _attempts(rows, with_changes=False), history.pending(ids)
    waiting = [(r.id, r.book_id, _flags(r, attempts[r.book_id], r.title, r.author_sort, r.has_cover, duplicates),
                r.book_id in fetching) for r in rows]
    waiting.sort(key=lambda entry: not entry[2])  # stable: keeps newest first inside each half
    return waiting


def _origins(rows):
    """{row id: (source, who sent the file)}: the requesting or uploading user, or the ingest subfolder.

    Most download sources only drop the file into the ingest folder, so ingest can't tell that
    somebody asked for it. The request knows which book it became, and wins over "folder"."""
    rows = list(rows)
    source = {row.id: row.source for row in rows}
    asked = {}
    try:
        by_book = cwa_external_downloads.requesters([r.book_id for r in rows if r.source == book_review.FOLDER])
        for row in rows:
            if row.client_ref:
                found = cwa_external_downloads.get_by_ref(row.client_ref)
                asked[row.id] = found["user_id"] if found else None
            elif row.source == book_review.FOLDER and row.book_id in by_book:
                asked[row.id] = by_book[row.book_id]
                source[row.id] = book_review.REQUEST
    except Exception as exc:  # noqa: BLE001 - only a name is missing
        log.debug("Download requests for the review list can't be read: %s", exc)
    ids = {row.id: asked.get(row.id) or row.uploaded_by for row in rows}
    wanted = {i for i in ids.values() if i}
    names = dict(ub.session.query(ub.User.id, ub.User.name).filter(ub.User.id.in_(wanted)).all()) if wanted else {}
    return {row.id: (source[row.id], names.get(ids[row.id]) or row.uploader) for row in rows}


def _match(attempts):
    """How automatic fetching went, or None when it never ran for this book."""
    if not attempts:
        return None
    changed = _changing(attempts)
    last = changed[-1] if changed else attempts[-1]
    closest = last["closest"] if not changed else None
    result = (closest or {}).get("result") or {}
    providers = list(dict.fromkeys(p for a in changed for p in a["providers"]))
    return {
        "state": last["outcome"],
        "providers": providers or list(dict.fromkeys(m["provider"] for m in last["matches"])),
        # The strongest reason there is: one sure result vouches for the rest.
        "reason": next((m["reason"] for grade in ("sure", "possible") for m in last["matches"] if m["grade"] == grade),
                       None),
        "closest": {"title": result.get("title") or "", "authors": result.get("authors") or [],
                    "url": result.get("url") or None, "provider": closest.get("provider"),
                    "reason": closest.get("reason") or None} if result else None,
    }


def _serialize(row, book, flags, origin, attempts, fetching):
    source, person = origin
    changed = {c["field"] for a in _changing(attempts) for c in a["changes"]}
    return {
        "book_id": row.book_id,
        "book": serialize_book_list_item(book),
        "added_at": row.added_at,
        "source": source,
        "sent_by": person,
        "filename": row.filename,
        "merged": bool(row.merged),
        "flags": flags,
        "match": _match(attempts),
        "fetching": fetching,
        "changed": [name for name in FIELDS if name in changed],
        "reviewed_at": row.reviewed_at,
        "reviewed_by": row.reviewed_by,
        "held": bool(row.held),
    }


def _count_held():
    review = ub.BookReview
    return calibre_db.session.query(review.id).join(db.Books, _join()).filter(review.held == 1).count()


def _count_duplicates():
    from ..duplicates import count_duplicates_for_badge
    if current_user.limited():
        return 0
    try:
        return count_duplicates_for_badge(current_user.id)
    except Exception as exc:  # noqa: BLE001 - the other counts still show
        log.warning("Could not count the duplicates: %s", exc)
        return 0


@api_v1.route("/admin/review/summary")
@login_required_if_no_ano
@admin_only
def review_summary():
    """For the sidebar, the page's tabs and the Import settings: is holding on, how many books are
    hidden, and how many download requests and finds, Hardcover matches and duplicates wait for an admin."""
    try:
        holding = book_review.hold_enabled()
    except book_review.HoldError as exc:
        log.warning("%s", exc)
        holding = False
    # What children asked for and uploaded has a tab of its own, once there is a child.
    asked = count_child_requests(current_user)
    kids = asked + count_child_uploads(current_user) if libraries.answers_for(current_user) else None
    return jsonify({"holding": holding, "held": _count_held(), "kids": kids,
                    "requests": cwa_external_downloads.count_waiting() - asked + cwa_wanted_books.count_candidates(),
                    "hardcover": count_hardcover(), "duplicates": _count_duplicates()})


def _ready(entry):
    """Nothing to look at, and nothing more coming from the metadata fetch."""
    return not entry[2] and not entry[3]


@api_v1.route("/admin/review")
@login_required_if_no_ano
@admin_only
def review_list():
    show = request.args.get("show", "all")
    if show not in ("all", "flagged") + FLAGS:
        return api_error("invalid_filter", "show must be all, flagged or one of: " + ", ".join(FLAGS), 400)
    page, per_page = paging()
    if request.args.get("state") == "reviewed":
        return _reviewed_list(page, per_page)
    waiting = _waiting()
    counts = {"all": len(waiting), "flagged": sum(1 for w in waiting if w[2]),
              "ready": sum(1 for w in waiting if _ready(w))}
    counts.update({flag: sum(1 for w in waiting if flag in w[2]) for flag in FLAGS})
    if show != "all":
        waiting = [w for w in waiting if (w[2] if show == "flagged" else show in w[2])]
    body = _page_of(waiting, page, per_page)
    body["counts"] = counts
    return jsonify(body)


def _reviewed_list(page, per_page):
    review = ub.BookReview
    rows = (calibre_db.session.query(review.id, review.book_id).join(db.Books, _join())
            .filter(review.reviewed_at.isnot(None)).order_by(review.reviewed_at.desc(), review.id.desc()).all())
    return jsonify(_page_of([(r.id, r.book_id, [], False) for r in rows], page, per_page))


def _page_of(entries, page, per_page):
    shown = entries[(page - 1) * per_page:page * per_page]
    rows = {r.id: r for r in ub.session.query(ub.BookReview)
            .filter(ub.BookReview.id.in_([w[0] for w in shown])).all()} if shown else {}
    books = {b.id: b for b in calibre_db.session.query(db.Books)
             .filter(db.Books.id.in_([w[1] for w in shown])).all()} if shown else {}
    origins = _origins(rows.values())
    attempts = _attempts(list(rows.values()))
    items = [_serialize(rows[row_id], books[book_id], flags, origins[row_id], attempts[book_id], fetching)
             for row_id, book_id, flags, fetching in shown if row_id in rows and book_id in books]
    return serialize_pagination(Pagination(page, per_page, len(entries)), items)


def _find(book_id):
    """(row, book), or (None, None) when the book was never listed or has left the library."""
    row = ub.session.query(ub.BookReview).filter(ub.BookReview.book_id == book_id).first()
    book = calibre_db.get_book(book_id) if row else None
    if book is None or book.uuid != row.book_uuid:
        return None, None
    return row, book


def _cover_file(book):
    return os.path.join(config.get_book_path(), book.path, "cover.jpg")


def _same_bytes(left, right):
    try:
        with open(left, "rb") as a, open(right, "rb") as b:
            return a.read() == b.read()
    except OSError:
        return False


def _text(html):
    return " ".join(str(Markup(html or "").striptags()).split())


def _fetched_cover(book_id):
    """The fetched cover, set aside when an admin takes it off. It lies with the covers
    fetches replaced, and is dropped with them after 30 days."""
    return os.path.join(os.path.dirname(history.kept_cover(book_id)), "{}-fetched.jpg".format(int(book_id)))


def _side_covers(book_id):
    return {FILE: history.kept_cover(book_id), FETCHED: _fetched_cover(book_id)}


def _changes(attempts):
    """{field: {old, new, provider, kept, digest}} over all fetches since the book arrived: the
    value before the first one, and what the last one wrote."""
    merged = {}
    for attempt in _changing(attempts):
        for change in attempt["changes"]:
            first = merged.get(change["field"], change)
            merged[change["field"]] = {**change, "old": first["old"], "kept": first.get("kept", False)}
    return merged


def _cover_sides(book, change):
    """(file, fetched, current): whether each side has a cover to go to (None: it had one, which
    was not kept), and which side the book has now."""
    paths = _side_covers(book.id)
    kept = bool(change["old"] and change["kept"] and os.path.isfile(paths[FILE]))
    if change["old"]:
        current = FILE if kept and _same_bytes(_cover_file(book), paths[FILE]) else FETCHED
    else:
        current = FETCHED if book.has_cover else FILE
    file = (True if kept else None) if change["old"] else False
    fetched = True if current == FETCHED or os.path.isfile(paths[FETCHED]) else None
    return file, fetched, current


def _description_sides(row, change, now):
    """(fetched, current). The log keeps a long text only as a preview and a hash, so the whole
    of it is the book's own, or was put aside when an admin went back; None when it is gone."""
    redo = _json(row.redo).get("description")
    whole = next((text for text in (now, change["new"], redo) if text and
                  history.still_as_fetched(change, {"description": text})), None)
    # Saving sanitises the HTML, so compare what a reader sees.
    if _text(now) == _text(change["old"]):
        return whole, FILE
    return whole, FETCHED if whole and _text(now) == _text(whole) else "other"


def _series(value):
    return {"name": value["name"], "index": float(value["index"] or 1)} if value else None


def _choices(row, book, attempts):
    """[{name, provider, file, fetched, current, now, gone}] for every field the fetch changed,
    ready to write back.

    ``current`` says which side the book has now: "file", "fetched", or "other" after an edit.
    ``gone`` lists the sides whose value was not kept."""
    changes, now = _changes(attempts), history.snapshot(book)
    choices = []
    for name in FIELDS:
        if name not in changes:
            continue
        change, current = changes[name], now[name]
        file, fetched, side = change["old"], change["new"], None
        if name == "cover":
            file, fetched, side = _cover_sides(book, change)
        elif name == "description":
            fetched, side = _description_sides(row, change, current)
        elif name == "tags":
            # A fetch only adds tags. Others may have joined since (the uploader's tag comes
            # after the fetch), so each side is today's tags with or without the added ones.
            added = set(fetched) - set(file)
            current = sorted(current)
            file, fetched = sorted(set(current) - added), sorted(set(current) | added)
        elif name == "identifiers":
            added = {kind: value for kind, value in fetched.items() if file.get(kind) != value}
            others = {kind: value for kind, value in current.items() if kind not in added}
            file, fetched = {**others, **{k: file[k] for k in added if k in file}}, {**others, **added}
        elif name == "series":
            file, fetched, current = (_series(value) for value in (file, fetched, current))
        side = side or (FILE if current == file else FETCHED if current == fetched else "other")
        gone = [which for which, value in ((FILE, file), (FETCHED, fetched))
                if value is None and name in ("cover", "description")]
        if name == "description" and fetched is None:
            fetched = change["new"]     # the preview is still worth showing
        choices.append({"name": name, "provider": change["provider"], FILE: file, FETCHED: fetched,
                        "current": side, "now": current, "gone": gone})
    return choices


def _cover_url(book, which, current):
    """Where the page can load one side's cover, or None when that side has none."""
    if current == which:
        return serialize_book_list_item(book)["cover_url"]
    if os.path.isfile(_side_covers(book.id)[which]):
        return site_path("/api/v1/admin/review/{}/cover/{}".format(book.id, which))
    return None


def _detail(row, book):
    attempts = _attempts([row])[row.book_id]
    fields = []
    for choice in _choices(row, book, attempts):
        if choice["name"] == "cover":
            for side in (FILE, FETCHED):
                choice[side] = _cover_url(book, side, choice["current"]) if choice[side] else None
            choice["now"] = None
        elif choice["name"] == "description":
            choice.update({key: _text(choice[key]) for key in (FILE, FETCHED, "now")})
        fields.append(choice)
    flags = _flags(row, attempts, book.title, book.author_sort, book.has_cover, _duplicates([book.id]))
    values = history.snapshot(book)
    values.pop("cover", None)
    values["description"] = _text(values.get("description"))
    return {**_serialize(row, book, flags, _origins([row])[row.id], attempts,
                           book.id in history.pending([book.id])), "fields": fields, "values": values}


@api_v1.route("/admin/review/<int:book_id>")
@login_required_if_no_ano
@admin_only
def review_detail(book_id):
    row, book = _find(book_id)
    if row is None:
        return api_error("not_found", "This book is not on the Review list", 404)
    return jsonify(_detail(row, book))


@api_v1.route("/admin/review/<int:book_id>/cover/<string:which>")
@login_required_if_no_ano
@admin_only
def review_cover(book_id, which):
    if which not in (FILE, FETCHED) or not os.path.isfile(_side_covers(book_id)[which]):
        return api_error("not_found", "No such cover", 404)
    response = send_file(_side_covers(book_id)[which], mimetype="image/jpeg", max_age=0)
    response.headers["Cache-Control"] = "private, no-cache"
    return response


def _payload(choice, side):
    """One picked value in the edit API's terms."""
    name, value = choice["name"], choice[side]
    if name == "published_date":
        return {"pubdate": value}
    if name == "series":
        return {"series": value["name"], "series_index": value["index"]} if value else {"series": ""}
    if name == "title":
        return {"title": value or "Unknown"}
    if name == "authors":
        return {"authors": value or ["Unknown"]}
    return {name: value}


def _keep_fetched_cover(book):
    """The way back to a fetched cover."""
    target = _fetched_cover(book.id)
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(_cover_file(book), target)
    except OSError as exc:
        log.warning("Could not set the fetched cover of book %s aside: %s", book.id, exc)


def _log_sides(attempts, picks):
    """Keep the change log, which the book's own page shows, in step with the picks."""
    try:
        for attempt in _changing(attempts):
            fields = {c["field"] for c in attempt["changes"]}
            undone = {name for name in fields if picks.get(name) == FILE}
            redone = {name for name in fields if picks.get(name) == FETCHED}
            if redone:
                history.mark_redone(attempt["id"], redone)
            if undone:
                history.mark_undone(attempt["id"], undone)
    except Exception as exc:  # noqa: BLE001 - the book itself is saved
        log.warning("Could not note the restored fields in the change log: %s", exc)


def _set_cover(book, choice, side):
    """Put one side's cover on the book. Returns an error message or None."""
    if choice["current"] == FETCHED and book.has_cover:
        _keep_fetched_cover(book)
    if not choice[side]:
        book.has_cover = 0
        return None
    source = _side_covers(book.id)[side]
    if not os.path.isfile(source):
        return "The saved cover is no longer there"
    with open(source, "rb") as stream:
        ok, message = helper.save_cover(FileStorage(stream, filename="cover.jpg", content_type="image/jpeg"),
                                        book.path)
    if not ok:
        return str(message)
    book.has_cover = 1
    return None


def _use_values(row, book, picks):
    """Save the picked side of each field. Returns an error response or None."""
    started = time.monotonic()
    attempts = _attempts([row])[row.book_id]
    choices = {c["name"]: c for c in _choices(row, book, attempts)}
    for name, side in picks.items():
        if name not in choices or side not in (FILE, FETCHED) or side in choices[name]["gone"]:
            return api_error("invalid_field", "use: {} has no {} value to go back to".format(name, side), 400)
    wanted = {name: side for name, side in picks.items() if choices[name]["current"] != side}
    if not wanted:
        return None
    payload = {}
    for name, side in wanted.items():
        if name != "cover":
            payload.update(_payload(choices[name], side))
    if wanted.get("description") == FILE and not choices["description"]["gone"]:
        row.redo = json.dumps({"description": choices["description"][FETCHED]})
        ub.session.commit()
    calibre_db.create_functions(config)
    try:
        to_save = _form_values(payload, book)
        # The cover first: a new title moves the folder, and nothing may fail after that.
        error = _set_cover(book, choices["cover"], wanted["cover"]) if "cover" in wanted else None
        changed = "cover" in wanted
        if not error and to_save:
            edited, error = _apply_edit(book, to_save)
            changed = changed or edited
        if error:
            _rollback()
            return api_error("update_failed", str(error), 500)
        editbooks.commit_book_edit(book, to_save, changed, started,
                                   refresh_cover_thumbnail_after_commit="cover" in wanted)
    except _Invalid as exc:
        _rollback()
        return api_error("invalid_field", "{}: {}".format(exc.field, exc.message), 400)
    except (ValueError, OperationalError, IntegrityError, StaleDataError, InterfaceError, InvalidRequestError) as exc:
        log.error_or_exception("Database or Value error: {}".format(exc))
        _rollback()
        return api_error("database_error", "Database error while saving the book", 500)
    except Exception:
        _rollback()
        raise
    editbooks._queue_duplicate_scan_after_change([book.id])
    _log_sides(attempts, wanted)
    calibre_db.session.expire(book)  # a new description only shows once re-read
    return None


@api_v1.route("/admin/review/<int:book_id>", methods=["POST"])
@login_required_if_no_ano
@admin_only
def review_action(book_id):
    """{"action": "approve" or "restore", "use": {field: "file" or "fetched"}}, or
    {"action": "apply_match"} to take the closest result the fetch turned down.

    The first two save the picked values; approve also takes the book off the list."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    action, picks = payload.get("action"), payload.get("use") or {}
    if action not in ACTIONS:
        return api_error("invalid_action", "action must be one of: " + ", ".join(ACTIONS), 400)
    if not isinstance(picks, dict):
        return api_error("invalid_field", "use: Expected an object of field: \"file\" or \"fetched\"", 400)
    row, book = _find(book_id)
    if row is None:
        return api_error("not_found", "This book is not on the Review list", 404)
    error = _use_closest(row, book) if action == "apply_match" else _use_values(row, book, picks) if picks else None
    if error:
        return error
    if action == "approve":
        _approve([book_id])
    return jsonify(_detail(*_find(book_id)))


def _held_among(book_ids):
    """{book id: uploader} for the ones of these that are hidden until approved."""
    review, held = ub.BookReview, {}
    for start in range(0, len(book_ids), MAX_BULK_IDS):
        held.update(ub.session.query(review.book_id, review.uploader).filter(
            review.book_id.in_(book_ids[start:start + MAX_BULK_IDS]), review.held == 1).all())
    return held


def _date_today(book_ids):
    """A held book joins the library when it is approved: that is when it is new to readers,
    and a Kobo only asks for books changed since its last sync."""
    now = datetime.now(timezone.utc)
    try:
        for start in range(0, len(book_ids), MAX_BULK_IDS):
            calibre_db.session.query(db.Books).filter(
                db.Books.id.in_(book_ids[start:start + MAX_BULK_IDS])
            ).update({"timestamp": now, "last_modified": now}, synchronize_session=False)
        calibre_db.session.commit()
        calibre_db.session.expire_all()
    except Exception:
        calibre_db.session.rollback()
        raise


def _released(held):
    """Everything that waited for these books: automatic sends, download requests, the
    duplicate scan. Best effort, the books are in the library either way."""
    try:
        users = ub.session.query(ub.User).filter(
            ub.User.auto_send_enabled == True, ub.User.kindle_mail != "").all()  # noqa: E712
        titles = {}
        ids = list(held) if users else []
        for start in range(0, len(ids), MAX_BULK_IDS):
            titles.update(calibre_db.session.query(db.Books.id, db.Books.title)
                          .filter(db.Books.id.in_(ids[start:start + MAX_BULK_IDS])).all())
        for book_id, title in titles.items():
            # As ingest does: a file from a user's own subfolder goes to that user only.
            folder = (held[book_id] or "").lower()
            for user in users:
                if not folder or user.name.lower() == folder:
                    WorkerThread.add(user.name, TaskAutoSend(
                        f"Auto-sending '{title}' to user's eReader(s)", book_id, user.id, 0))
    except Exception as exc:  # noqa: BLE001
        log.error("Could not queue the automatic sends of approved books: %s", exc)
    try:
        deliver_pending(book_ids=held)
    except Exception as exc:  # noqa: BLE001 - the downloads page tries again
        log.error("Could not deliver approved download requests: %s", exc)
    editbooks._queue_duplicate_scan_after_change(list(held))


def _approve(book_ids):
    """Take books off the list and show the held ones to everyone; ones already reviewed keep
    who did it and when."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    held = _held_among(book_ids)
    if held:
        _date_today(list(held))
    count = 0
    try:
        for start in range(0, len(book_ids), MAX_BULK_IDS):
            count += ub.session.query(ub.BookReview).filter(
                ub.BookReview.book_id.in_(book_ids[start:start + MAX_BULK_IDS]), ub.BookReview.reviewed_at.is_(None)
            ).update({"reviewed_at": now, "reviewed_by": current_user.name, "held": 0}, synchronize_session=False)
        if held:
            ub.session.query(ub.MagicShelfCache).delete()
        ub.session.commit()
        ub.session.expire_all()
    except Exception:
        ub.session.rollback()
        raise
    log.info("User %s approved %s book(s) on the Review page", current_user.name, count)
    if held:
        _released(held)
    return count


def _use_closest(row, book):
    """Apply the result the fetch turned down. Returns an error response or None."""
    attempts = _attempts([row])[row.book_id]
    closest = attempts[-1]["closest"] if attempts and not _changing(attempts) else None
    if row.reviewed_at or not closest:
        return api_error("no_match", "There is no closest match to use for this book", 409)
    started = time.monotonic()
    calibre_db.create_functions(config)
    if not apply_closest(book, closest, calibre_db):
        return api_error("update_failed", "The match changed nothing, or could not be saved", 500)
    editbooks.commit_book_edit(book, {}, True, started, refresh_cover_thumbnail_after_commit=True)
    editbooks._queue_duplicate_scan_after_change([book.id])
    ub.session.expire_all()
    return None


@api_v1.route("/admin/review/bulk", methods=["POST"])
@login_required_if_no_ano
@admin_only
def review_bulk():
    """{"action": "approve", "restore" or "apply_match", "ids": [...]}, where restore goes back to
    every value the files came with; or {"action": "approve", "unflagged": true} for every
    waiting book without a flag whose metadata fetch is over, worked out here so that nobody approves a stale page; or
    {"action": "approve", "held": true} for every hidden book."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get("action") not in ACTIONS:
        return api_error("invalid_action", "action must be one of: " + ", ".join(ACTIONS), 400)
    action = payload["action"]
    if payload.get("unflagged") is True and action == "approve":
        ids = [entry[1] for entry in _waiting() if _ready(entry)]
        return jsonify({"action": action, "count": _approve(ids) if ids else 0, "failed": []})
    if payload.get("held") is True and action == "approve":
        ids = [row[0] for row in ub.session.query(ub.BookReview.book_id).filter(ub.BookReview.held == 1)]
        return jsonify({"action": action, "count": _approve(ids) if ids else 0, "failed": []})
    ids = _book_ids(payload.get("ids"))
    if ids is None:
        return api_error("invalid_ids", "ids must be a list of 1 to {} book ids".format(MAX_BULK_IDS), 400)
    done, failed = [], []
    for book_id in ids:
        row, book = _find(book_id)
        error = None
        if row is None:
            error = api_error("not_found", "This book is not on the Review list", 404)
        elif action == "restore":
            choices = _choices(row, book, _attempts([row])[book_id])
            error = _use_values(row, book, {c["name"]: FILE for c in choices if FILE not in c["gone"]})
        elif action == "apply_match":
            error = _use_closest(row, book)
        if error:
            failed.append({"id": book_id, **error[0].get_json()["error"]})
        else:
            done.append(book_id)
    if action == "approve" and done:
        _approve(done)
    return jsonify({"action": action, "count": len(done), "failed": failed})
