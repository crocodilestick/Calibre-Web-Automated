# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Merge books: the classic books table's "Merge" (editbooks.simulate_merge_list_book and
editbooks.merge_list_book).

Every format the target lacks is copied from the source books into the target's folder
(first source wins) and the readers' shelves, progress and highlights move over, then the
sources are deleted, followed by the same single duplicate
refresh and debounced duplicate scan as the classic route. Classic requires the edit role
for the route and the delete role for the deletion (delete_book_from_table); here both are
checked up front so a merge never half-happens for lack of rights.
"""

import os
from shutil import copyfile

from flask import jsonify, request
from sqlalchemy.exc import InvalidRequestError, OperationalError

from . import api_v1, api_error
from .bulk import MAX_BULK_IDS, _book_ids
from .serializers import serialize_book_list_item
from .. import calibre_db, config, db, editbooks, helper, libraries, logger
from ..cw_login import current_user
from ..duplicates import resolving
from ..reader_data import move_reader_data
from ..usermanagement import login_required_if_no_ano

log = logger.create()


def _parse():
    """(target, sources) of visible books, or (None, error response)."""
    if not (current_user.is_authenticated and not current_user.is_anonymous):
        return None, api_error("unauthorized", "Authentication required", 401)
    if not (current_user.role_edit() or current_user.role_admin()):
        return None, api_error("forbidden", "You are missing permissions to edit books", 403)
    if not current_user.role_delete_books():
        return None, api_error("forbidden", "You are missing permissions to delete books", 403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, api_error("invalid_request", "Expected a JSON object", 400)
    target_id = data.get("target_id")
    if not isinstance(target_id, int) or isinstance(target_id, bool) or target_id <= 0:
        return None, api_error("invalid_target_id", "target_id must be a book id", 400)
    source_ids = _book_ids(data.get("source_ids"))
    if source_ids is None:
        return None, api_error("invalid_source_ids",
                               "source_ids must be a non-empty list of at most {} book ids".format(MAX_BULK_IDS),
                               400)
    if target_id in source_ids:
        return None, api_error("invalid_source_ids", "The kept book cannot also be merged into itself", 400)
    target = calibre_db.get_filtered_book(target_id, allow_show_archived=True)
    if not target:
        return None, api_error("not_found", "Book {} not found".format(target_id), 404)
    sources = []
    for book_id in source_ids:
        book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
        if not book:
            return None, api_error("not_found", "Book {} not found".format(book_id), 404)
        sources.append(book)
    return (target, sources), None


def _target_name(target):
    author = db._ordered_authors(target)[0].name if target.authors else "Unknown"
    return helper.get_valid_filename(target.title, chars=96) + ' - ' + helper.get_valid_filename(author, chars=96)


def _plan(target, sources):
    """What merge_list_book would do: [(source, [formats to copy], [formats skipped])]."""
    # Not a format whose file is gone: then the source's may be the only one left.
    have = {d.format.upper() for d in target.data if helper.has_file(target, d)}
    listed = {d.format.upper() for d in target.data}
    plan = []
    for source in sources:
        gained, skipped = [], []
        for element in source.data:
            fmt = element.format.upper()
            if fmt in have or (fmt in listed and not helper.has_file(source, element)):
                skipped.append(element)
            else:
                gained.append(element)
                have.add(fmt)
        plan.append((source, gained, skipped))
    return plan


@api_v1.route("/books/merge/preview", methods=["POST"])
@login_required_if_no_ano
def merge_preview():
    parsed, error = _parse()
    if error:
        return error
    target, sources = parsed
    plan = _plan(target, sources)
    gained = [{"format": e.format.upper(), "from_id": s.id, "from_title": s.title} for s, g, _ in plan for e in g]
    return jsonify({
        "target": serialize_book_list_item(target),
        "sources": [serialize_book_list_item(s) for s in sources],
        "formats_gained": gained,
        "formats_skipped": [{"format": e.format.upper(), "from_id": s.id, "from_title": s.title}
                            for s, _, k in plan for e in k],
        "resulting_formats": list(dict.fromkeys([d.format.upper() for d in target.data] +
                                                [g["format"] for g in gained])),
        "deleted": [{"id": s.id, "title": s.title} for s in sources],
    })


@api_v1.route("/books/merge", methods=["POST"])
@login_required_if_no_ano
def merge_books():
    try:
        with resolving():
            return _merge_books()
    except TimeoutError:
        return api_error("library_busy", "Another merge is still running. Try again in a moment", 503)


def _merge_books():
    parsed, error = _parse()
    if error:
        return error
    target, sources = parsed
    target_id = target.id
    to_name = _target_name(target)
    added, deleted, failed = [], [], []
    for source, gained, _skipped in _plan(target, sources):
        copied_here, new_files = [], []
        try:
            for element in gained:
                listed = next((d for d in target.data if d.format.upper() == element.format.upper()), None)
                filepath_new = helper.file_path(target, listed) if listed else os.path.normpath(os.path.join(
                    config.get_book_path(), target.path, to_name + "." + element.format.lower()))
                copyfile(helper.file_path(source, element), filepath_new)
                new_files.append(filepath_new)
                if listed:
                    listed.uncompressed_size = element.uncompressed_size
                else:
                    target.data.append(db.Data(target_id, element.format, element.uncompressed_size, to_name))
                copied_here.append(element.format.upper())
            calibre_db.session.commit()
        except (OSError, OperationalError, InvalidRequestError) as exc:
            calibre_db.session.rollback()
            for path in new_files:  # leave no orphan files behind the rolled-back rows
                try:
                    os.remove(path)
                except OSError:
                    pass
            log.error("Merging book %s into %s failed: %s", source.id, target_id, exc)
            failed.append({"id": source.id, "code": "copy_failed",
                           "message": "Could not copy the files of this book: {}".format(exc)})
            continue
        added.extend(copied_here)
        try:
            libraries.merged_into(source, target)
            move_reader_data(source.id, target_id)
        except Exception as exc:
            log.error("Moving the reading data of book %s to %s failed: %s", source.id, target_id, exc)
            failed.append({"id": source.id, "code": "move_failed",
                           "message": "Could not move the shelves and progress of this book: {}".format(exc)})
            continue
        status, message = editbooks.delete_book_or_format(source, source.id, "", refresh_duplicates=False, merged=True)
        if status != "ok":
            failed.append({"id": source.id, "code": "delete_failed", "message": str(message)})
            continue
        if message:
            log.warning("Deleting merged book %s: %s", source.id, message)
        deleted.append(source.id)
    if deleted:
        editbooks._refresh_duplicates_after_bulk_deletion(deleted)
    editbooks._queue_duplicate_scan_after_change([target_id] + deleted)
    return jsonify({"target_id": target_id, "formats_added": added, "deleted": deleted, "failed": failed})
