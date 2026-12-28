# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import sys
import time
from datetime import datetime, timezone
import json

from markupsafe import escape, Markup  # dependency of flask

from flask import flash
from flask_babel import gettext as _
from flask_babel import lazy_gettext as N_
from flask_babel import get_locale
from .cw_login import current_user
from sqlalchemy import inspect
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import object_session
from sqlalchemy.sql.expression import func

from . import logger, isoLanguages, gdriveutils, paths, helper, kobo_sync_status, libraries
from .book_filter import whole_library
from .clean_html import clean_string
from . import config, constants, ub, db, calibre_db
from .progress_syncing import kobo_highlights
from .services.worker import WorkerThread
from .services import hardcover_ids, ingest_queue
from .tasks.upload import TaskUpload
from .file_helper import validate_mime_type
from .cwa_functions import get_ingest_dir
from .string_helper import strip_whitespaces
from .utils.filename_sanitizer import get_ingest_filename
import uuid

log = logger.create()


def _write_metadata_change_log(book_id, payload):
    """Leaves a note for the worker to write a book's new metadata into its files."""
    folder = paths.metadata_change_logs_dir()
    os.makedirs(folder, exist_ok=True)
    name = "{}-{}.json".format(datetime.now().strftime("%Y%m%d%H%M%S"), book_id)
    with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=4, ensure_ascii=False)


def _note_new_spelling(element):
    """Remember that a name every book shares (an author, a tag...) got a new spelling with this
    edit: commit_book_edit then sends it to the files of the other books too."""
    session = object_session(element)
    if session is None or inspect(element).pending:
        return
    # Kept with the transaction, so that an edit that is rolled back leaves nothing behind.
    transaction, elements = session.info.get("cwa_new_spellings", (None, []))
    if transaction is None or transaction is not session.get_transaction():
        elements = []
    elements.append(element)
    session.info["cwa_new_spellings"] = (session.get_transaction(), elements)


def _touch_books_with_new_spellings(edited_book):
    """Mark the other books whose author, tag etc. just got a new spelling as changed. Returns
    {book id: title and authors} for their change logs, written after the commit."""
    session = calibre_db.session
    transaction, elements = session.info.pop("cwa_new_spellings", (None, []))
    if not elements or transaction is not session.get_transaction():
        return {}
    session.flush()
    others = {}
    with whole_library():  # books this editor doesn't see changed too
        for element in {id(element): element for element in elements}.values():
            for other in session.query(db.Books).with_parent(element, type(element).books):
                if other.id != edited_book.id:
                    others[other.id] = other
        now = datetime.now(timezone.utc)
        dirty = {row.book for row in session.query(db.Metadata_Dirtied.book)}
        session.add_all([db.Metadata_Dirtied(book_id) for book_id in others if book_id not in dirty])
        logs = {}
        for book_id, other in others.items():
            other.last_modified = now
            logs[book_id] = {"title": other.title, "authors": " & ".join(a.name for a in db._ordered_authors(other))}
    return logs


def _after_new_spellings(logs):
    """After the commit: have the other books' files rewritten and sent to Kobos again."""
    kobo_sync_status.resend_books(list(logs))
    if config.config_use_google_drive:
        return
    for book_id, payload in logs.items():
        _write_metadata_change_log(book_id, {**payload, "_cwa_meta": {
            "modify_date": True, "change_count": 1, "has_content": True, "source": "new_spelling",
            "timestamp": datetime.now().isoformat()}})


def uploaded_file_error(uploaded_file):
    """Why the server's upload settings refuse this file, or None when it is allowed."""
    allowed_extensions = config.config_upload_formats.split(',')
    if uploaded_file:
        if config.config_check_extensions and allowed_extensions != ['']:
            if not validate_mime_type(uploaded_file, allowed_extensions):
                return _("File type isn't allowed to be uploaded to this server")
    if '.' in uploaded_file.filename:
        file_ext = uploaded_file.filename.rsplit('.', 1)[-1].lower()
        if uploaded_file.filename.lower().endswith('.fb2.zip'):
            file_ext = 'fbz'  # stored as .fbz (#59)
        # An older install's saved list still names formats ingest can't import
        if file_ext not in constants.EXTENSIONS_UPLOAD \
                or (file_ext not in allowed_extensions and '' not in allowed_extensions):
            return _("File extension '%(ext)s' is not allowed to be uploaded to this server", ext=file_ext)
    else:
        return _('File to be uploaded must have an extension')
    return None


def queue_new_book_upload(requested_file, library_ids=None):
    """Stage a new book in the ingest folder, for these libraries or the uploader's own; the atomic rename hands it to the ingest service.
    Returns the staged file's name, which cps/services/uploads.py finds the upload by."""
    final_path = _get_ingest_path(requested_file, prefix_parts=["new", current_user.id])
    tmp_path, final_path = _save_to_ingest_atomic_rename(requested_file, final_path)
    manifest = {"action": "import", "uploaded_by": int(current_user.id)}
    if library_ids is not None:
        manifest["libraries"] = library_ids
    # Written before the rename that hands the file to ingest, so ingest always sees it. Without
    # it the book would go to everybody, so a failure stops the upload.
    with open(final_path + ".cwa.json", "w", encoding="utf-8") as mf:
        json.dump(manifest, mf)
    os.replace(tmp_path, final_path)
    ingest_queue.queue_ready(final_path)
    upload_text = N_("Upload done, processing, please wait...")
    WorkerThread.add(current_user.name, TaskUpload(upload_text, escape(requested_file.filename)))
    return os.path.basename(final_path)

# Files created around an upload share the final name, so all of their suffixes
# must fit within the filesystem's per-component name limit. The processor also
# truncates basenames over 150 characters before looking up their manifest.
_UPLOAD_SUFFIXES = (".uploading", ".cwa.json", ".cwa.failed.json")
_INGEST_PROCESSOR_NAME_MAX = 150
# 255 is the POSIX NAME_MAX used by supported Linux deployments. This fallback
# is intentionally documented and tested for filesystems that reject pathconf.
_FALLBACK_NAME_MAX = 255


def _get_ingest_name_max(ingest_dir):
    """Return the filesystem name limit for the ingest directory."""
    try:
        name_max = int(os.pathconf(ingest_dir, "PC_NAME_MAX"))
    except (AttributeError, OSError, TypeError, ValueError):
        return _FALLBACK_NAME_MAX
    return name_max if name_max > 0 else _FALLBACK_NAME_MAX


def _truncate_utf8(value, max_chars, max_bytes):
    """Keep as much of value as fits both character and UTF-8 byte budgets."""
    result = []
    used_bytes = 0
    for character in value:
        encoded_size = len(character.encode("utf-8"))
        if len(result) >= max_chars or used_bytes + encoded_size > max_bytes:
            break
        result.append(character)
        used_bytes += encoded_size
    return "".join(result)


# Helper to get a unique, prefixed path in the ingest directory
def _get_ingest_path(uploaded_file, prefix_parts=None):
    ingest_dir = get_ingest_dir()
    try:
        os.makedirs(ingest_dir, exist_ok=True)
    except Exception as e:
        log.error_or_exception("Failed to create ingest directory %s: %s", ingest_dir, e)
        raise
    # Ensure proper ownership of ingest directory (fix for issue #603)
    try:
        nsm = os.getenv("NETWORK_SHARE_MODE", "false").strip().lower() in ("1", "true", "yes", "on")
        if not (nsm and ingest_dir == "/cwa-book-ingest"):
            # Set ownership to abc:abc (uid=1000, gid=1000)
            os.chown(ingest_dir, 1000, 1000)
    except (OSError, PermissionError) as e:
        # Log warning but don't crash the upload process
        log.warning('Failed to set ownership of ingest directory %s: %s', ingest_dir, e)
        log.warning("If you're using a network share, consider setting NETWORK_SHARE_MODE=true in your environment variables to skip this step.")
    except Exception as e:
        # Silently ignore any other permission-related errors but log for debugging
        log.debug('Other permission error setting ingest directory ownership: %s', e)

    _ensure_ingest_dir_writable(ingest_dir)

    base_name = get_ingest_filename(uploaded_file.filename)
    stem, extension = os.path.splitext(base_name)
    # CWA change: use timestamp for more predictable sorting vs uuid
    unique = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    prefix = "_".join([str(p) for p in (prefix_parts or []) if p])
    name_prefix = f"{prefix + '_' if prefix else ''}{unique}_"

    name_max = _get_ingest_name_max(ingest_dir)
    reserved_bytes = max(len(suffix.encode("utf-8")) for suffix in _UPLOAD_SUFFIXES)
    fixed_bytes = len(name_prefix.encode("utf-8")) + len(extension.encode("utf-8"))
    byte_budget = name_max - reserved_bytes - fixed_bytes
    char_budget = _INGEST_PROCESSOR_NAME_MAX - len(name_prefix) - len(extension)
    if byte_budget < 0 or char_budget < 0:
        raise ValueError("Upload filename fixed components exceed the available name limit")
    stem = _truncate_utf8(stem, char_budget, byte_budget)
    final_name = f"{name_prefix}{stem}{extension}"
    final_path = os.path.join(ingest_dir, final_name)
    return final_path

# Helper to save file to a temporary path, then atomically rename to final path
def _save_to_ingest_atomic_rename(uploaded_file, final_path):
    tmp_path = final_path + ".uploading"
    try:
        # Stream directly into ingest dir, then atomically rename
        uploaded_file.save(tmp_path)
        return tmp_path, final_path
    except Exception as e:
        # Ensure partial uploads are cleaned up on error
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise e


def _ensure_ingest_dir_writable(ingest_dir=None, allow_create=False, check_write=True):
    ingest_dir = ingest_dir or get_ingest_dir()
    if not ingest_dir:
        raise PermissionError("Ingest directory not configured")
    if allow_create and not os.path.isdir(ingest_dir):
        try:
            os.makedirs(ingest_dir, exist_ok=True)
        except Exception as e:
            raise PermissionError("Ingest directory missing and could not be created: {} ({})".format(ingest_dir, e))
    if not os.path.isdir(ingest_dir):
        raise PermissionError("Ingest directory missing: {}".format(ingest_dir))
    if check_write:
        if not os.access(ingest_dir, os.W_OK | os.X_OK):
            raise PermissionError("Ingest directory not writable: {}".format(ingest_dir))
        # Verify write by touching a temp file (covers ACL/mount oddities)
        test_path = os.path.join(ingest_dir, ".cwa_write_test_{}".format(uuid.uuid4().hex))
        try:
            with open(test_path, "w", encoding="utf-8") as handle:
                handle.write("ok")
        except Exception as e:
            raise PermissionError("Ingest directory not writable: {} ({})".format(ingest_dir, e))
        finally:
            try:
                if os.path.exists(test_path):
                    os.remove(test_path)
            except Exception:
                pass


def _refresh_duplicates_after_bulk_deletion(book_ids):
    """One duplicate refresh for every book a bulk delete/merge actually removed."""
    deleted = []
    for book_id in book_ids:
        try:
            book_id = int(book_id)
        except (TypeError, ValueError):
            continue
        with whole_library():  # hidden from this user is not deleted
            exists = calibre_db.get_book(book_id)
        if not exists:
            deleted.append(book_id)
    if deleted:
        _refresh_duplicates_after_deletion(deleted)


def _queue_duplicate_scan_after_change(book_ids=None):
    """Queue a debounced duplicate scan after manual changes. It only lists what it finds:
    correcting a title must not delete the book that was corrected."""
    try:
        sys.path.insert(1, '/app/calibre-web-automated/scripts/')
        from cwa_db import CWA_DB
        from .cwa_functions import queue_debounced_duplicate_scan

        cwa_db = CWA_DB()
        delay_seconds = int(cwa_db.cwa_settings.get('duplicate_scan_debounce_seconds', 60))
        delay_seconds = max(5, min(600, delay_seconds))
        result = queue_debounced_duplicate_scan(delay_seconds=delay_seconds, edited_ids=book_ids or [])
        if result.get("skipped"):
            log.debug("Duplicate scan scheduling skipped after change: %s", result.get("reason"))
    except Exception as e:
        log.error("Failed to queue duplicate scan after change: %s", str(e))


def commit_book_edit(book, to_save, modify_date, request_start, refresh_cover_thumbnail_after_commit=False):
    """Commit an edited book and run the post-commit steps every edit path shares: metadata
    dirty marking and kobo resync, cover thumbnail refresh, the CWA metadata change log
    (which drives cover enforcement) and the Google Drive sync.

    `to_save` holds the changed fields keyed as in the classic edit form.
    """
    # Stage 3: Commit all changes to the database.
    if modify_date:
        book.last_modified = datetime.now(timezone.utc)
        kobo_sync_status.resend_books([book.id])
        calibre_db.set_metadata_dirty(book.id)
    spelling_logs = _touch_books_with_new_spellings(book)

    try:
        calibre_db.session.merge(book)
        calibre_db.session.commit()
        log.debug("[edit_book] db commit ok book_id=%s duration=%.3fs", book.id, time.monotonic() - request_start)
    except InvalidRequestError as e:
        # Recover from closed/invalid transaction by recreating the session and retrying once
        log.warning("Edit book transaction invalid, retrying commit: %s", e)
        try:
            calibre_db.session.rollback()
        except Exception:
            pass
        try:
            calibre_db.session.close()
        except Exception:
            pass
        calibre_db.session = None
        calibre_db.ensure_session()
        calibre_db.session.merge(book)
        calibre_db.session.commit()
        log.debug("[edit_book] db commit retry ok book_id=%s duration=%.3fs", book.id, time.monotonic() - request_start)

    if refresh_cover_thumbnail_after_commit:
        helper.replace_cover_thumbnail_cache(
            book.id,
            book_path=book.path,
            last_modified=book.last_modified,
        )

    # CWA: Export of changed Metadata after commit, to avoid race conditions with folder renames
    # Only create log if there were actual meaningful metadata changes
    try:
        # Define metadata fields that represent actual content changes
        metadata_fields = {
            'title', 'authors', 'series', 'series_index', 'tags', 'comments',
            'cover_url', 'pubdate', 'publisher', 'languages', 'rating'
        }

        # Filter to meaningful metadata changes (including empty values for legitimate clearing)
        # but exclude pure form artifacts
        meaningful_changes = {}
        for key, value in to_save.items():
            if (key in metadata_fields and
                value is not None and
                key not in ['csrf_token', 'book_format']):
                meaningful_changes[key] = value

        # Also include custom column changes (including empty values)
        custom_column_changes = {k: v for k, v in to_save.items()
                               if k.startswith('custom_column_') and v is not None}
        meaningful_changes.update(custom_column_changes)

        # Only when the save changed stored metadata or the cover: a classic form save sends
        # every field (title, authors...) even when nothing changed.
        # Not for a library on Google Drive: its files aren't here for the worker to rewrite.
        should_create_log = bool(modify_date) and not config.config_use_google_drive

        if should_create_log:
            payload = dict(meaningful_changes)
            payload.setdefault('title', book.title)
            payload.setdefault('authors', ' & '.join([a.name for a in book.authors]))

            # Add source information for debugging
            payload['_cwa_meta'] = {
                'modify_date': modify_date,
                'change_count': len(meaningful_changes),
                'has_content': any(v != '' for v in meaningful_changes.values()),
                'timestamp': datetime.now().isoformat()
            }

            _write_metadata_change_log(book.id, payload)
            log.debug(f"Created metadata change log for book {book.id} with changes: {list(meaningful_changes.keys())}")
        else:
            log.debug(f"Skipped metadata change log for book {book.id} - no meaningful changes detected (modify_date={modify_date}, changes={list(meaningful_changes.keys())})")
    except Exception as e:
        log.error_or_exception(f"Failed to write metadata change log for book {book.id}: {e}")

    try:
        if spelling_logs:
            _after_new_spellings(spelling_logs)
    except Exception as e:
        log.error_or_exception(f"Failed to pass a new spelling on to {len(spelling_logs)} other books: {e}")

    # Stage 4: Post-commit operations.
    if config.config_use_google_drive:
        gdriveutils.updateGdriveCalibreFromLocal()


def identifier_list(to_save, book):
    """Generate a list of Identifiers from form information"""
    id_type_prefix = 'identifier-type-'
    id_val_prefix = 'identifier-val-'
    result = []
    rows = {}
    for key, value in to_save.items():
        if key.startswith(id_type_prefix):
            row_id = key[len(id_type_prefix):]
            rows.setdefault(row_id, {})['type'] = value
        elif key.startswith(id_val_prefix):
            row_id = key[len(id_val_prefix):]
            rows.setdefault(row_id, {})['val'] = value
    for row in rows.values():
        id_type = (row.get('type') or "").strip()
        id_val = (row.get('val') or "").strip()
        if not id_type or not id_val:
            continue
        if id_val.startswith("data:"):
            id_val, __, __ = str.partition(id_val, ",")
        result.append(db.Identifiers(id_val, id_type, book.id))
    return result


def _same_name(db_session, db_object, column, name):
    """The rows whose name is this one, upper and lower case aside; the exact spelling first.

    lower() in the calibre connection drops accents and spells other scripts in Latin letters,
    so it only narrows the rows down: "Pokemon" is not "Pokémon", and 王维 is not 王伟.
    """
    rows = db_session.query(db_object).filter(func.lower(column) == func.lower(name)).all()
    same = [row for row in rows if getattr(row, column.key).casefold() == name.casefold()]
    return sorted(same, key=lambda row: getattr(row, column.key) != name)


def prepare_authors(authr, calibre_path, gdrive=False):
    if gdrive:
        calibre_path = ""
    # handle authors
    input_authors = authr.split('&')
    # handle_authors(input_authors)
    input_authors = list(map(lambda it: it.strip().replace(',', '|'), input_authors))
    # Remove duplicates in authors list
    input_authors = helper.uniq(input_authors)

    # we have all author names now
    if input_authors == ['']:
        input_authors = [_('Unknown')]  # prevent empty Author

    for in_aut in input_authors:
        renamed_author = next(iter(_same_name(calibre_db.session, db.Authors, db.Authors.name, in_aut)), None)
        if renamed_author and in_aut != renamed_author.name:
            old_author_name = renamed_author.name
            # rename author in Database
            create_objects_for_addition(renamed_author, in_aut,"author")
            # rename all Books with this author as first author:
            # rename all book author_sort strings with the new author name
            # Books hidden from this user too: their folder is renamed along with the author.
            with whole_library():
                all_books = calibre_db.session.query(db.Books) \
                    .filter(db.Books.authors.any(db.Authors.name == renamed_author.name)).all()
            sorted_old_author = helper.get_sorted_author(old_author_name.replace('|', ','))
            sorted_renamed_author = helper.get_sorted_author(in_aut.replace('|', ','))
            old_author_dir = helper.get_valid_filename(old_author_name, chars=96)
            if not gdrive:
                helper.rename_author_dir_case(calibre_path, old_author_dir, helper.get_valid_filename(in_aut, chars=96))
            for one_book in all_books:
                author_sort = one_book.author_sort or ""
                first_in_sort = author_sort.startswith(sorted_old_author)
                one_book.author_sort = author_sort.replace(sorted_old_author, sorted_renamed_author)
                # The sort name can differ from the author's (edited by hand, or written by an
                # older CWA), so the folder says too that this is the book's first author.
                if first_in_sort or one_book.path.split('/')[0] == old_author_dir:
                    helper.move_book_to_author(one_book, in_aut, calibre_path, gdrive)

    return input_authors


def _clear_format_origins(book_id, book_format=None):
    """Forget which of a book's formats CWA converted, for one format or the whole book."""
    try:
        sys.path.insert(1, '/app/calibre-web-automated/scripts/')
        from cwa_db import CWA_DB
        CWA_DB().format_origin_clear(book_id, book_format)
    except Exception as e:
        log.warning("Failed to clear format origins for book %s: %s", book_id, str(e))


def copy_format_origins(from_book_id, to_book_id, book_formats):
    """Carry the converted-from record of formats merged from one book into another."""
    try:
        sys.path.insert(1, '/app/calibre-web-automated/scripts/')
        from cwa_db import CWA_DB
        cwa_db = CWA_DB()
        origins = cwa_db.format_origins_for_books([from_book_id]).get(int(from_book_id), {})
        for book_format in book_formats:
            if book_format.upper() in origins:
                cwa_db.format_origin_set(to_book_id, book_format, origins[book_format.upper()])
    except Exception as e:
        log.warning("Failed to copy format origins from book %s to %s: %s", from_book_id, to_book_id, str(e))


def delete_whole_book(book_id, book):
    kobo_highlights.book_deleted(book)
    _clear_format_origins(book_id)

    # delete book from shelves, Downloads, Read list
    ub.session.query(ub.BookShelf).filter(ub.BookShelf.book_id == book_id).delete()
    ub.session.query(ub.ReadBook).filter(ub.ReadBook.book_id == book_id).delete()
    ub.session.query(ub.ArchivedBook).filter(ub.ArchivedBook.book_id == book_id).delete()
    ub.session.query(ub.ReaderReview).filter(ub.ReaderReview.book_id == book_id).delete()
    ub.delete_download(book_id)
    libraries.forget_book(book_id)
    hardcover_ids.forget_book(book_id)
    ub.session_commit()

    # check if only this book links to:
    # author, language, series, tags, custom columns
    modify_database_object([''], book.authors, db.Authors, calibre_db.session, 'author')
    modify_database_object([u''], book.tags, db.Tags, calibre_db.session, 'tags')
    modify_database_object([u''], book.series, db.Series, calibre_db.session, 'series')
    modify_database_object([u''], book.languages, db.Languages, calibre_db.session, 'languages')
    modify_database_object([u''], book.publishers, db.Publishers, calibre_db.session, 'publishers')

    cc = calibre_db.session.query(db.CustomColumns). \
        filter(db.CustomColumns.datatype.notin_(db.cc_exceptions)).all()
    for c in cc:
        cc_string = "custom_column_" + str(c.id)
        if not c.is_multiple:
            if len(getattr(book, cc_string)) > 0:
                if c.datatype == 'bool' or c.datatype == 'integer' or c.datatype == 'float':
                    del_cc = getattr(book, cc_string)[0]
                    getattr(book, cc_string).remove(del_cc)
                    log.debug('remove ' + str(c.id))
                    calibre_db.session.delete(del_cc)
                    calibre_db.session.commit()
                elif c.datatype == 'rating':
                    del_cc = getattr(book, cc_string)[0]
                    getattr(book, cc_string).remove(del_cc)
                    if _no_other_books_linked(calibre_db.session, del_cc, book.id):
                        log.debug('remove ' + str(c.id))
                        calibre_db.session.delete(del_cc)
                        calibre_db.session.commit()
                else:
                    del_cc = getattr(book, cc_string)[0]
                    getattr(book, cc_string).remove(del_cc)
                    # text/enumeration values are shared between books: only drop an orphaned row
                    if c.datatype in _PER_BOOK_CC_DATATYPES or _no_other_books_linked(calibre_db.session, del_cc, book.id):
                        log.debug('remove ' + str(c.id))
                        calibre_db.session.delete(del_cc)
                    calibre_db.session.commit()
        else:
            modify_database_object([u''], getattr(book, cc_string), db.cc_classes[c.id],
                                   calibre_db.session, 'custom')
    calibre_db.session.query(db.Books).filter(db.Books.id == book_id).delete()


def _refresh_duplicates_after_deletion(book_ids):
    """Drop deleted books from the duplicate index and rebuild the cached groups once.

    Falls back to marking the cache stale (a later scan rebuilds it) if that fails.
    """
    sys.path.insert(1, '/app/calibre-web-automated/scripts/')
    try:
        from cps.duplicate_index import (
            _current_max_book_id,
            delete_book_keys,
            get_duplicate_groups_from_index,
        )
        from cwa_db import CWA_DB

        delete_book_keys(list(book_ids))
        cwa_db = CWA_DB()
        duplicate_groups = get_duplicate_groups_from_index(cwa_db.cwa_settings, include_dismissed=True)
        cwa_db.update_duplicate_cache(duplicate_groups, len(duplicate_groups), _current_max_book_id())
        return
    except Exception as e:
        log.warning("Failed to refresh duplicate index/cache after deleting books %s: %s", list(book_ids), str(e))
    _invalidate_duplicate_cache()


def _invalidate_duplicate_cache():
    try:
        sys.path.insert(1, '/app/calibre-web-automated/scripts/')
        from cwa_db import CWA_DB
        CWA_DB().invalidate_duplicate_cache()
    except Exception as e:
        log.error("Failed to invalidate duplicate cache after deletion: %s", str(e))


def delete_book_or_format(book, book_id, book_format, refresh_duplicates=True, merged=False):
    """Delete a whole book (book_format "") or one of its formats, files and database rows.

    Returns (status, message): status "ok" with an optional warning message, "failed" with
    the error from deleting the files, or "exception" with the exception raised (rolled back).
    The caller checks role_delete_books. ``merged``: the book lives on in another one, so it
    may go even when it is in other people's libraries.
    """
    problem = None if book_format or merged else libraries.delete_problem(book_id, current_user)
    if problem:
        return "failed", problem
    try:
        result, error = helper.delete_book(book, config.get_book_path(), book_format=book_format.upper())
        if not result:
            return "failed", error
        if not book_format:
            delete_whole_book(book_id, book)
        else:
            calibre_db.session.query(db.Data).filter(db.Data.book == book.id).\
                filter(db.Data.format == book_format).delete()
            _clear_format_origins(book.id, book_format)
            if book_format.upper() in ['KEPUB', 'EPUB', 'EPUB3']:
                kobo_sync_status.resend_books([book.id])
        calibre_db.session.commit()

        if not book_format:
            if refresh_duplicates:
                _refresh_duplicates_after_deletion([book_id])
        else:
            # Format-only deletions need a later cache refresh.
            _invalidate_duplicate_cache()
        return "ok", error
    except Exception as ex:
        log.error_or_exception(ex)
        calibre_db.session.rollback()
        return "exception", ex


def edit_book_ratings(to_save, book):
    changed = False
    if strip_whitespaces(to_save.get("rating", "")):
        old_rating = False
        if len(book.ratings) > 0:
            old_rating = book.ratings[0].rating
        rating_x2 = int(float(to_save.get("rating", "")) * 2)
        if rating_x2 != old_rating:
            changed = True
            is_rating = calibre_db.session.query(db.Ratings).filter(db.Ratings.rating == rating_x2).first()
            if is_rating:
                book.ratings.append(is_rating)
            else:
                new_rating = db.Ratings(rating=rating_x2)
                book.ratings.append(new_rating)
            if old_rating is not False:     # calibre can hold a rating of 0 or NULL
                book.ratings.remove(book.ratings[0])
    else:
        if len(book.ratings) > 0:
            book.ratings.remove(book.ratings[0])
            changed = True
    return changed


def edit_book_tags(tags, book):
    """``tags``: names separated by commas, or a list (a name in it may have a comma)."""
    if tags is not None:
        input_tags = tags if isinstance(tags, list) else tags.split(',')
        input_tags = list(map(lambda it: strip_whitespaces(it), input_tags))
        # Remove duplicates
        input_tags = helper.uniq(input_tags)
        return modify_database_object(input_tags, book.tags, db.Tags, calibre_db.session, 'tags')
    return False

def edit_book_series(series, book):
    if series is not None:
        input_series = [strip_whitespaces(series)]
        input_series = [x for x in input_series if x != '']
        return modify_database_object(input_series, book.series, db.Series, calibre_db.session, 'series')
    return False


def edit_book_series_index(series_index, book):
    if series_index:
        # Add default series_index to book
        modify_date = False
        series_index = series_index or '1'
        if not series_index.replace('.', '', 1).isdigit():
            flash(_("Seriesindex: %(seriesindex)s is not a valid number, skipping", seriesindex=series_index), category="warning")
            return False
        if str(book.series_index) != series_index:
            book.series_index = series_index
            modify_date = True
        return modify_date
    return False


# Handle book comments/description
def edit_book_comments(comments, book):
    if comments is not None:
        modify_date = False
        if comments:
            comments = clean_string(comments, book.id)
        if len(book.comments):
            if book.comments[0].text != comments:
                book.comments[0].text = comments
                modify_date = True
        else:
            if comments:
                # Add comment via session instead of appending to collection during flush
                new_comment = db.Comments(comment=comments, book=book.id)
                calibre_db.session.add(new_comment)
                modify_date = True
        return modify_date


def edit_book_languages(languages, book, upload_mode=False, invalid=None, from_codes=False):
    # from_codes: the values are language codes (as on upload) rather than display names
    if languages is not None:
        input_languages = languages.split(',')
        unknown_languages = []
        if not upload_mode and not from_codes:
            input_l = isoLanguages.get_language_code_from_name(get_locale(), input_languages, unknown_languages)
        else:
            input_l = isoLanguages.get_valid_language_codes_from_code(get_locale(), input_languages, unknown_languages)
        for lang in unknown_languages:
            log.error("'%s' is not a valid language", lang)
            if isinstance(invalid, list):
                invalid.append(lang)
            else:
                raise ValueError(_("'%(langname)s' is not a valid language", langname=lang))
        # ToDo: Not working correct
        if upload_mode and len(input_l) == 1:
            # If the language of the file is excluded from the users view, it's not imported, to allow the user to view
            # the book it's language is set to the filter language
            if input_l[0] != current_user.filter_language() and current_user.filter_language() != "all":
                input_l[0] = calibre_db.session.query(db.Languages). \
                    filter(db.Languages.lang_code == current_user.filter_language()).first().lang_code
        # Remove duplicates from normalized langcodes
        input_l = helper.uniq(input_l)
        return modify_database_object(input_l, book.languages, db.Languages, calibre_db.session, 'languages')
    return False


def edit_book_publisher(publishers, book):
    if publishers is not None:
        changed = False
        if publishers:
            publisher = strip_whitespaces(publishers)
            if len(book.publishers) == 0 or (len(book.publishers) > 0 and publisher != book.publishers[0].name):
                changed |= modify_database_object([publisher], book.publishers, db.Publishers, calibre_db.session,
                                                  'publisher')
        elif len(book.publishers):
            changed |= modify_database_object([], book.publishers, db.Publishers, calibre_db.session, 'publisher')
        return changed
    return False

def edit_cc_data_value(book_id, book, c, to_save, cc_db_value, cc_string):
    changed = False
    if to_save[cc_string] == 'None':
        to_save[cc_string] = None
    elif c.datatype == 'bool':
        to_save[cc_string] = 1 if to_save[cc_string] == 'True' else 0
    elif c.datatype == 'comments':
        to_save[cc_string] = Markup(to_save[cc_string]).unescape()
        if to_save[cc_string]:
            to_save[cc_string] = clean_string(to_save[cc_string], book_id)
    elif c.datatype == 'datetime':
        try:
            to_save[cc_string] = datetime.strptime(to_save[cc_string], "%Y-%m-%d")
        except ValueError:
            to_save[cc_string] = db.Books.DEFAULT_PUBDATE

    if to_save[cc_string] != cc_db_value:
        if cc_db_value is not None:
            if to_save[cc_string] is not None:
                setattr(getattr(book, cc_string)[0], 'value', to_save[cc_string])
                changed = True
            else:
                del_cc = getattr(book, cc_string)[0]
                getattr(book, cc_string).remove(del_cc)
                calibre_db.session.delete(del_cc)
                changed = True
        else:
            cc_class = db.cc_classes[c.id]
            new_cc = cc_class(value=to_save[cc_string], book=book_id)
            calibre_db.session.add(new_cc)
            changed = True
    if type(to_save[cc_string]) is datetime:
        to_save[cc_string] = to_save[cc_string].strftime("%Y-%m-%d")
    return changed, to_save


_PER_BOOK_CC_DATATYPES = frozenset({'bool', 'int', 'integer', 'float', 'datetime', 'comments'})


@whole_library()  # a value only hidden books still use must not be deleted
def _no_other_books_linked(db_session, element, exclude_book_id=None):
    """Return True when no book other than ``exclude_book_id`` links to ``element``.

    Runs a ``LIMIT 1`` existence query inside ``no_autoflush`` instead of
    evaluating ``len(element.books) == 0``. Loading ``element.books`` hydrates
    every book referencing a shared custom-column value (plus all of its eager
    relationships), while allowing SQLAlchemy to autoflush mid-edit can flush a
    partially cleared per-book custom-column row and trip Calibre's SQLite
    foreign-key triggers ("Foreign key violation: book not in books").
    """
    if getattr(element, 'id', None) is None:
        return True
    with db_session.no_autoflush:
        query = (
            db_session.query(db.Books.id)
            .with_parent(element, type(element).books)
        )
        if exclude_book_id is not None:
            query = query.filter(db.Books.id != exclude_book_id)
        return query.limit(1).first() is None


def edit_cc_data_string(book, c, to_save, cc_db_value, cc_string):
    changed = False
    if c.datatype == 'rating':
        to_save[cc_string] = str(int(float(to_save[cc_string]) * 2))
    if strip_whitespaces(to_save[cc_string]) != cc_db_value:
        if cc_db_value is not None:
            # remove old cc_val
            del_cc = getattr(book, cc_string)[0]
            getattr(book, cc_string).remove(del_cc)
            if _no_other_books_linked(calibre_db.session, del_cc, book.id):
                calibre_db.session.delete(del_cc)
                changed = True
        cc_class = db.cc_classes[c.id]
        new_cc = calibre_db.session.query(cc_class).filter(
            cc_class.value == strip_whitespaces(to_save[cc_string])).first()
        # if no cc val is found add it
        if new_cc is None:
            new_cc = cc_class(value=strip_whitespaces(to_save[cc_string]))
            calibre_db.session.add(new_cc)
            changed = True
            calibre_db.session.flush()
            new_cc = calibre_db.session.query(cc_class).filter(
                cc_class.value == strip_whitespaces(to_save[cc_string])).first()
        elif new_cc.value != strip_whitespaces(to_save[cc_string]):
            new_cc.value = strip_whitespaces(to_save[cc_string])    # only its case differs
        # add cc value to book
        getattr(book, cc_string).append(new_cc)
        changed = True
    return changed, to_save


def edit_all_cc_data(book_id, book, to_save):
    cc = calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.datatype.notin_(db.cc_exceptions)).all()
    return edit_cc_data(book_id, book, to_save, cc)


def edit_cc_data(book_id, book, to_save, cc):
    changed = False
    for c in cc:
        cc_string = "custom_column_" + str(c.id)
        if to_save.get(cc_string) is not None:
            if not c.is_multiple:
                if len(getattr(book, cc_string)) > 0:
                    cc_db_value = getattr(book, cc_string)[0].value
                else:
                    cc_db_value = None
                if strip_whitespaces(to_save[cc_string]):
                    if c.datatype in ['int', 'bool', 'float', "datetime", "comments"]:
                        change, to_save = edit_cc_data_value(book_id, book, c, to_save, cc_db_value, cc_string)
                    else:
                        change, to_save = edit_cc_data_string(book, c, to_save, cc_db_value, cc_string)
                    changed |= change
                else:
                    if cc_db_value is not None:
                        changed = True
                        # remove old cc_val
                        del_cc = getattr(book, cc_string)[0]
                        getattr(book, cc_string).remove(del_cc)
                        if c.datatype in _PER_BOOK_CC_DATATYPES or _no_other_books_linked(calibre_db.session, del_cc, book.id):
                            calibre_db.session.delete(del_cc)
                            changed = True
            else:
                input_tags = to_save[cc_string].split(',')
                input_tags = list(map(lambda it: strip_whitespaces(it), input_tags))
                changed |= modify_database_object(input_tags,
                                                  getattr(book, cc_string),
                                                  db.cc_classes[c.id],
                                                  calibre_db.session,
                                                  'custom')
    # CWA: Export of changed metadata moved to do_edit_book after commit to avoid race conditions
    return changed


def handle_title_on_edit(book, book_title):
    # handle book title
    book_title = strip_whitespaces(book_title)
    if book.title != book_title:
        if book_title == '':
            book_title = _(u'Unknown')
        book.title = book_title
        return True
    return False


def handle_author_on_edit(book, author_name, update_stored=True):
    names_before = [a.name for a in book.authors]
    input_authors = prepare_authors(author_name, config.get_book_path(), config.config_use_google_drive)

    # A new spelling in upper and lower case is already on the book's authors by now.
    change = [a.name for a in book.authors] != names_before

    # Search for each author if author is in database, if not, author name and sorted author name is generated new
    # everything then is assembled for sorted author field in database
    sort_authors_list = list()
    for inp in input_authors:
        stored_author = calibre_db.session.query(db.Authors).filter(db.Authors.name == inp).first()
        if not stored_author:
            stored_author = helper.get_sorted_author(inp.replace('|', ','))
        else:
            stored_author = stored_author.sort
        sort_authors_list.append(helper.get_sorted_author(stored_author))
    sort_authors = ' & '.join(sort_authors_list)
    if book.author_sort != sort_authors and update_stored:
        book.author_sort = sort_authors
        change = True

    change |= modify_database_object(input_authors, book.authors, db.Authors, calibre_db.session, 'author')

    return input_authors, change


def search_objects_remove(db_book_object, db_type, input_elements):
    del_elements = []
    for c_elements in db_book_object:
        found = False
        if db_type == 'custom':
            type_elements = c_elements.value
        else:
            type_elements = c_elements
        for inp_element in input_elements:
            if type_elements == inp_element:
                found = True
                break
        # if the element was not found in the new list, add it to remove list
        if not found:
            del_elements.append(c_elements)
    return del_elements


def search_objects_add(db_book_object, db_type, input_elements):
    add_elements = []
    for inp_element in input_elements:
        found = False
        for c_elements in db_book_object:
            if db_type == 'custom':
                type_elements = c_elements.value
            else:
                type_elements = c_elements
            if type_elements == inp_element:
                found = True
                break
        if not found:
            add_elements.append(inp_element)
    return add_elements


@whole_library()  # a value only hidden books still use must not be deleted
def remove_objects(db_book_object, db_session, del_elements):
    changed = False
    if len(del_elements) > 0:
        for del_element in del_elements:
            db_book_object.remove(del_element)
            changed = True
            # Ask the database whether any book still links to this element instead of
            # loading del_element.books: for a common language or tag that pulls every
            # linked book (plus all its selectin relationships) into memory, which took
            # ~40 s per deleted book on a 190k-book library.
            db_session.flush()
            still_used = (db_session.query(db.Books.id)
                          .with_parent(del_element, type(del_element).books)
                          .limit(1)
                          .first())
            if still_used is None:
                db_session.delete(del_element)
                db_session.flush()
    return changed


def add_objects(db_book_object, db_object, db_session, db_type, add_elements):
    changed = False
    if db_type == 'languages':
        db_filter = db_object.lang_code
    elif db_type == 'custom':
        db_filter = db_object.value
    else:
        db_filter = db_object.name
    for add_element in add_elements:
        # check if an element with that name exists
        changed = True
        db_element = _same_name(db_session, db_object, db_filter, add_element)
        # if no element is found add it
        if not db_element:
            if db_type == 'author':
                new_element = db_object(add_element, helper.get_sorted_author(add_element.replace('|', ',')))
            elif db_type == 'series':
                new_element = db_object(add_element, add_element)
            elif db_type == 'custom':
                new_element = db_object(value=add_element)
            elif db_type == 'publisher':
                new_element = db_object(add_element, None)
            else:  # db_type should be tag or language
                new_element = db_object(add_element)
            db_session.add(new_element)
            # Append new element (should not exist in collection, but check for safety)
            if new_element not in db_book_object:
                db_book_object.append(new_element)
        else:
            if len(db_element) == 1:
                db_element = create_objects_for_addition(db_element[0], add_element, db_type)
            else:
                db_el = db_session.query(db_object).filter(db_filter == add_element).first()
                db_element = db_element[0] if not db_el else db_el
            # add element to book only if not already present (prevents UNIQUE constraint errors)
            if db_element not in db_book_object:
                db_book_object.append(db_element)

    return changed


def create_objects_for_addition(db_element, add_element, db_type):
    if getattr(db_element, {'custom': 'value', 'languages': 'lang_code'}.get(db_type, 'name')) != add_element:
        _note_new_spelling(db_element)
    if db_type == 'custom':
        if db_element.value != add_element:
            db_element.value = add_element
    elif db_type == 'languages':
        if db_element.lang_code != add_element:
            db_element.lang_code = add_element
    elif db_type == 'series':
        if db_element.name != add_element:
            db_element.name = add_element
            db_element.sort = add_element
    elif db_type == 'author':
        if db_element.name != add_element:
            db_element.name = add_element
            db_element.sort = helper.get_sorted_author(add_element.replace('|', ','))
    elif db_type == 'publisher':
        if db_element.name != add_element:
            db_element.name = add_element
            db_element.sort = None
    elif db_element.name != add_element:
        db_element.name = add_element
    return db_element


# Modifies different Database objects, first check if elements have to be deleted,
# because they are no longer used, than check if elements have to be added to database
def modify_database_object(input_elements, db_book_object, db_object, db_session, db_type):
    # passing input_elements not as a list may lead to undesired results
    if not isinstance(input_elements, list):
        raise TypeError(str(input_elements) + " should be passed as a list")
    input_elements = [x for x in input_elements if x != '']

    changed = False
    # If elements are renamed (upper lower case), rename it
    for rec_a, rec_b in zip(db_book_object, input_elements):
        if db_type == "custom":
            if rec_a.value.casefold() == rec_b.casefold() and rec_a.value != rec_b:
                create_objects_for_addition(rec_a, rec_b, db_type)
                changed = True
        else:
            if rec_a.get().casefold() == rec_b.casefold() and rec_a.get() != rec_b:
                create_objects_for_addition(rec_a, rec_b, db_type)
                changed = True
        # we have all input element (authors, series, tags) names now
    # 1. search for elements to remove
    del_elements = search_objects_remove(db_book_object, db_type, input_elements)
    # 2. search for elements that need to be added
    add_elements = search_objects_add(db_book_object, db_type, input_elements)

    # if there are elements to remove, we remove them now
    changed |= remove_objects(db_book_object, db_session, del_elements)
    # if there are elements to add, we add them now!
    if len(add_elements) > 0:
        changed |= add_objects(db_book_object, db_object, db_session, db_type, add_elements)
    return changed


def modify_identifiers(input_identifiers, db_identifiers, db_session):
    """Modify Identifiers to match input information.
       input_identifiers is a list of read-to-persist Identifiers objects.
       db_identifiers is a list of already persisted list of Identifiers objects."""
    changed = False
    error = False
    input_dict = {}
    for identifier in input_identifiers:
        identifier_type = (identifier.type or "").strip().lower()
        if not identifier_type:
            continue
        if identifier_type in input_dict:
            error = True
        input_dict[identifier_type] = identifier
    db_dict = {}
    for identifier in db_identifiers:
        identifier_type = (identifier.type or "").strip().lower()
        if not identifier_type:
            continue
        db_dict[identifier_type] = identifier
    # delete db identifiers not present in input or modify them with input val
    for identifier_type, identifier in db_dict.items():
        if identifier_type not in input_dict.keys():
            db_session.delete(identifier)
            changed = True
        else:
            input_identifier = input_dict[identifier_type]
            changed |= (identifier.type, identifier.val) != (input_identifier.type, input_identifier.val)
            identifier.type = input_identifier.type
            identifier.val = input_identifier.val
    # add input identifiers not present in db
    for identifier_type, identifier in input_dict.items():
        if identifier_type not in db_dict.keys():
            db_session.add(identifier)
            changed = True
    return changed, error
