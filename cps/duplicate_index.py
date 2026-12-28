# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from . import paths as cwa_paths
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from itertools import combinations
from typing import Iterable

from sqlalchemy import func
from sqlalchemy.orm import joinedload

from . import calibre_db, db, logger
from .book_filter import whole_library
from .duplicate_match import book_languages, doubt, has_no_title, match_author, match_title, split_copies
from .duplicates import (
    _AWARE_MIN,
    _timestamp_or_default,
    filter_dismissed_groups,
    generate_group_hash,
    get_common_filters,
)

sys.path.insert(1, cwa_paths.scripts_dir())
from cwa_db import CWA_DB


log = logger.create()

NORMALIZATION_VERSION = "duplicate-index-v2"
MAX_INCREMENTAL_BOOK_IDS = 1000
MAX_PAIRED_BOOKS = 30
DUPLICATE_INDEX_REBUILD_BATCH_SIZE = 250
INGEST_BATCH_DIRTY_FILE = cwa_paths.config_path("cwa_ingest_batch_dirty")
INGEST_BATCH_ACTIVE_FILE = cwa_paths.config_path("cwa_ingest_batch_active")

CRITERIA_KEYS = (
    "duplicate_detection_title",
    "duplicate_detection_author",
    "duplicate_detection_language",
    "duplicate_detection_series",
    "duplicate_detection_publisher",
    "duplicate_detection_format",
)


@dataclass(frozen=True)
class BookKeyParts:
    normalized_title: str
    normalized_author: str
    normalized_language: str
    normalized_series: str
    normalized_publisher: str
    format_signature: str

    def as_db_tuple(self):
        return (
            self.normalized_title,
            self.normalized_author,
            self.normalized_language,
            self.normalized_series,
            self.normalized_publisher,
            self.format_signature,
        )


def _hash_json(payload) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _setting_enabled(settings, key, default):
    return bool(int(settings.get(key, default) or 0))


def get_effective_duplicate_criteria(settings):
    criteria = {
        "title": _setting_enabled(settings, "duplicate_detection_title", 1),
        "author": _setting_enabled(settings, "duplicate_detection_author", 1),
        "language": _setting_enabled(settings, "duplicate_detection_language", 1),
        "series": _setting_enabled(settings, "duplicate_detection_series", 0),
        "publisher": _setting_enabled(settings, "duplicate_detection_publisher", 0),
        "format": _setting_enabled(settings, "duplicate_detection_format", 0),
    }
    if not any(criteria.values()):
        criteria["title"] = True
        criteria["author"] = True
    return criteria


def get_criteria_fingerprint(settings):
    return _hash_json(
        {
            "normalization_version": NORMALIZATION_VERSION,
            "criteria": get_effective_duplicate_criteria(settings),
        }
    )


def _primary_author(book):
    if not getattr(book, "authors", None):
        return "unknown"
    book.ordered_authors = calibre_db.order_authors([book])
    if book.ordered_authors and len(book.ordered_authors) > 0 and book.ordered_authors[0].name:
        return book.ordered_authors[0].name
    return "unknown"


def build_book_key_parts(book, settings):
    primary_author = _primary_author(book)
    title = book.title if getattr(book, "title", None) else "untitled"

    if getattr(book, "languages", None):
        language = book_languages(book) or "unknown"
    else:
        language = "unknown"

    if getattr(book, "series", None):
        series = book.series[0].name if book.series[0].name else "no_series"
    else:
        series = "no_series"

    if getattr(book, "publishers", None):
        publisher = book.publishers[0].name if book.publishers[0].name else "unknown_publisher"
    else:
        publisher = "unknown_publisher"

    if getattr(book, "data", None):
        formats = sorted([data.format.lower() for data in book.data if data.format])
        format_signature = ",".join(formats) if formats else "no_format"
    else:
        format_signature = "no_format"

    # Title-only keys strip a leading author too, so a book's title stays the same whatever is compared.
    return BookKeyParts(
        normalized_title=match_title(title, primary_author),
        normalized_author=match_author(primary_author),
        normalized_language=language.lower().strip(),
        normalized_series=series.lower().strip(),
        normalized_publisher=publisher.lower().strip(),
        format_signature=format_signature,
    )


def _enabled_key_values(parts: BookKeyParts, settings):
    criteria = get_effective_duplicate_criteria(settings)
    values = []
    if criteria["title"]:
        values.append(("title", parts.normalized_title))
    if criteria["author"]:
        values.append(("author", parts.normalized_author))
    # With a title and author to go by, split_copies() compares the languages: a book without
    # one still has to meet the copy that has it, and a key can't say "any language".
    if criteria["language"] and not (criteria["title"] and criteria["author"]):
        values.append(("language", parts.normalized_language))
    if criteria["series"]:
        values.append(("series", parts.normalized_series))
    if criteria["publisher"]:
        values.append(("publisher", parts.normalized_publisher))
    if criteria["format"]:
        values.append(("format", parts.format_signature))
    return values


def _key_of(book, parts: BookKeyParts, settings):
    values = _enabled_key_values(parts, settings)
    if ("title", parts.normalized_title) in values and has_no_title(parts.normalized_title):
        # Two books that both lack a title are not copies of each other: a key of its own.
        values.append(("book", book.id))
    return _hash_json(values)


def build_duplicate_key(book, settings):
    return _key_of(book, build_book_key_parts(book, settings), settings)


def _book_query(book_ids=None):
    query = (
        calibre_db.session.query(db.Books)
        .options(joinedload(db.Books.data))
        .options(joinedload(db.Books.authors))
        .options(joinedload(db.Books.languages))
        .options(joinedload(db.Books.series))
        .options(joinedload(db.Books.publishers))
        .options(joinedload(db.Books.identifiers))
    )
    if book_ids is not None:
        query = query.filter(db.Books.id.in_(list(book_ids)))
    return query


# The index and its cached groups cover the library and are shared by all users, so these three
# read every book whoever triggers them; user_id and skip_held filter explicitly.
@whole_library()
def _load_books_by_ids(book_ids=None, user_id=None, skip_held=False):
    query = _book_query(book_ids)
    if skip_held:
        query = query.filter(calibre_db.not_held())
    if user_id is not None:
        query = query.filter(get_common_filters(user_id=user_id))
    return query.order_by(db.Books.title, db.Books.timestamp.desc()).all()


@whole_library()
def _current_max_book_id():
    max_book_id = calibre_db.session.query(func.max(db.Books.id)).scalar()
    return int(max_book_id or 0)


def library_has_books():
    return _current_max_book_id() > 0


@whole_library()
def _current_library_book_ids():
    book_ids = set()
    for row in calibre_db.session.query(db.Books.id).all():
        if hasattr(row, "id"):
            value = row.id
        else:
            try:
                value = row[0]
            except (TypeError, IndexError):
                value = row
        if value is not None:
            book_ids.add(int(value))
    return book_ids


def _chunks(values, size):
    values = list(values)
    for start in range(0, len(values), size):
        yield values[start:start + size]


def upsert_book_keys(book_ids: Iterable[int], settings):
    book_ids = {int(book_id) for book_id in book_ids if book_id is not None}
    if len(book_ids) > MAX_INCREMENTAL_BOOK_IDS:
        raise ValueError(f"Incremental duplicate index update exceeds {MAX_INCREMENTAL_BOOK_IDS} books")
    if not book_ids:
        return {"updated": 0, "missing": 0, "missing_ids": [], "fingerprint": get_criteria_fingerprint(settings)}

    fingerprint = get_criteria_fingerprint(settings)
    books = _load_books_by_ids(book_ids)
    loaded_book_ids = {int(book.id) for book in books}
    cwa_db = CWA_DB()
    updated = 0
    for book in books:
        parts = build_book_key_parts(book, settings)
        duplicate_key = _key_of(book, parts, settings)
        cwa_db.cur.execute(
            """
            INSERT INTO cwa_duplicate_book_keys (
                book_id, normalized_title, normalized_author, normalized_language,
                normalized_series, normalized_publisher, format_signature,
                duplicate_key, criteria_fingerprint, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(book_id) DO UPDATE SET
                normalized_title = excluded.normalized_title,
                normalized_author = excluded.normalized_author,
                normalized_language = excluded.normalized_language,
                normalized_series = excluded.normalized_series,
                normalized_publisher = excluded.normalized_publisher,
                format_signature = excluded.format_signature,
                duplicate_key = excluded.duplicate_key,
                criteria_fingerprint = excluded.criteria_fingerprint,
                updated_at = CURRENT_TIMESTAMP
            """,
            (book.id, *parts.as_db_tuple(), duplicate_key, fingerprint),
        )
        updated += 1
    cwa_db.con.commit()
    missing_ids = sorted(book_ids - loaded_book_ids)
    return {"updated": updated, "missing": len(missing_ids), "missing_ids": missing_ids, "fingerprint": fingerprint}


def delete_book_keys(book_ids: Iterable[int]):
    book_ids = {int(book_id) for book_id in book_ids if book_id is not None}
    if not book_ids:
        return 0
    cwa_db = CWA_DB()
    placeholders = ",".join("?" for _ in book_ids)
    cwa_db.cur.execute(f"DELETE FROM cwa_duplicate_book_keys WHERE book_id IN ({placeholders})", tuple(book_ids))
    deleted = cwa_db.cur.rowcount
    cwa_db.con.commit()
    return deleted


def rebuild_duplicate_index(settings, progress_callback=None):
    fingerprint = get_criteria_fingerprint(settings)
    book_ids = sorted(_current_library_book_ids())
    total_books = len(book_ids)
    key_rows = []

    indexed_count = 0
    if progress_callback:
        progress_callback(indexed_count, total_books)
    for batch_ids in _chunks(book_ids, DUPLICATE_INDEX_REBUILD_BATCH_SIZE):
        books_by_id = {int(book.id): book for book in _load_books_by_ids(batch_ids)}
        for book_id in batch_ids:
            book = books_by_id.get(int(book_id))
            if book is None:
                continue
            parts = build_book_key_parts(book, settings)
            duplicate_key = _key_of(book, parts, settings)
            key_rows.append(
                (book.id, *parts.as_db_tuple(), duplicate_key, fingerprint)
            )
            indexed_count += 1
            if progress_callback and (indexed_count % 25 == 0 or indexed_count == total_books):
                progress_callback(indexed_count, total_books)

    cwa_db = CWA_DB()
    cwa_db.cur.execute("DELETE FROM cwa_duplicate_book_keys")
    cwa_db.cur.executemany(
        """
        INSERT OR REPLACE INTO cwa_duplicate_book_keys (
            book_id, normalized_title, normalized_author, normalized_language,
            normalized_series, normalized_publisher, format_signature,
            duplicate_key, criteria_fingerprint, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        key_rows,
    )
    cwa_db.con.commit()
    return {
        "max_book_id": max(book_ids, default=0),
        "indexed_count": indexed_count,
        "fingerprint": fingerprint,
    }


def _duplicate_key_rows(settings, candidate_book_ids=None):
    fingerprint = get_criteria_fingerprint(settings)
    cwa_db = CWA_DB()
    params = [fingerprint]
    where = "criteria_fingerprint = ?"
    if candidate_book_ids is not None:
        candidate_book_ids = {int(book_id) for book_id in candidate_book_ids if book_id is not None}
        if not candidate_book_ids:
            return []
        placeholders = ",".join("?" for _ in candidate_book_ids)
        where = (
            "criteria_fingerprint = ? AND duplicate_key IN ("
            "SELECT duplicate_key FROM cwa_duplicate_book_keys "
            f"WHERE criteria_fingerprint = ? AND book_id IN ({placeholders})"
            ")"
        )
        params = [fingerprint, fingerprint, *candidate_book_ids]
    cwa_db.cur.execute(
        f"""
        SELECT duplicate_key, GROUP_CONCAT(book_id), COUNT(*)
        FROM cwa_duplicate_book_keys
        WHERE {where}
        GROUP BY duplicate_key
        HAVING COUNT(*) > 1
        """,
        tuple(params),
    )
    return cwa_db.cur.fetchall()


def _indexed_group_book_ids_for_books(settings, book_ids):
    book_ids = {int(book_id) for book_id in book_ids if book_id is not None}
    if not book_ids:
        return set()

    fingerprint = get_criteria_fingerprint(settings)
    placeholders = ",".join("?" for _ in book_ids)
    cwa_db = CWA_DB()
    cwa_db.cur.execute(
        f"""
        SELECT GROUP_CONCAT(book_id)
        FROM cwa_duplicate_book_keys
        WHERE criteria_fingerprint = ?
          AND duplicate_key IN (
              SELECT duplicate_key
              FROM cwa_duplicate_book_keys
              WHERE criteria_fingerprint = ? AND book_id IN ({placeholders})
          )
        GROUP BY duplicate_key
        """,
        (fingerprint, fingerprint, *book_ids),
    )
    affected_ids = set()
    for (book_ids_str,) in cwa_db.cur.fetchall():
        if book_ids_str:
            affected_ids.update(int(book_id) for book_id in book_ids_str.split(",") if book_id)
    return affected_ids


def _decorate_books_for_group(books):
    for book in books:
        if not hasattr(book, "ordered_authors") or not book.ordered_authors:
            book.ordered_authors = calibre_db.order_authors([book])
        if book.ordered_authors and len(book.ordered_authors) > 0:
            book.author_names = ", ".join(
                [author.name.replace("|", ",") for author in book.ordered_authors if author.name]
            )
        else:
            book.author_names = "Unknown"
        book.cover_url = f"/cover/{book.id}" if getattr(book, "has_cover", None) else "/static/generic_cover.svg"


def pair_hash(book_id, other_id):
    return generate_group_hash("books", "{}|{}".format(*sorted((book_id, other_id))))


def _group_from_books(books, settings, only=True):
    """only: False when its books were split off from others with the same title and author."""
    books.sort(key=lambda book: _timestamp_or_default(book.timestamp, _AWARE_MIN), reverse=True)
    _decorate_books_for_group(books)
    display_title = books[0].title if books[0].title else "Untitled"
    display_author = "Unknown"
    if hasattr(books[0], "author_names") and books[0].author_names:
        display_author = books[0].author_names.split(",")[0].strip()
    group_hash = generate_group_hash(display_title, display_author)
    book_hashes = {generate_group_hash(book.title, book.author_names.split(",")[0].strip()) for book in books}
    # The German and the English copies need a hash each, or dismissing one hides both.
    split_hash = generate_group_hash(display_title, f"{display_author}|{min(book.id for book in books)}")
    # These still know a dismissed group once all its copies got another title or author.
    pairs = {pair_hash(one.id, other.id) for one, other in combinations(books, 2)} \
        if len(books) <= MAX_PAIRED_BOOKS else set()
    if not only:
        group_hash = split_hash
    return {
        "title": display_title,
        "author": display_author,
        "count": len(books),
        "books": books,
        "group_hash": group_hash,
        # Dismissals are stored by hash. The hash follows the newest copy, so one written slightly
        # differently would undo a dismissal: every copy's own hash counts as well.
        "dismissed_by": sorted(book_hashes | {group_hash, split_hash} | pairs),
        # Why CWA won't delete from this group on its own, or None (duplicate_match.doubt)
        "doubt": doubt(books, get_effective_duplicate_criteria(settings)),
    }


def _groups_of(books, settings):
    """The groups of real copies among books that share a key in the index.

    The index can be older than the books: one that was renamed since, here or in calibre, is
    no copy any more. So their keys are made again from what the books say now."""
    by_key = {}
    for book in books:
        by_key.setdefault(build_duplicate_key(book, settings), []).append(book)
    by_language = get_effective_duplicate_criteria(settings)["language"]
    return [_group_from_books(group, settings, only=len(group) == len(same))
            for same in by_key.values() for group in split_copies(same, by_language=by_language)]


def group_as_it_is_now(group, book_ids, settings):
    """The group read again just before it is resolved, or None when its books are gone or no
    longer copies of each other. Resolving a long list takes a while, and people keep editing."""
    calibre_db.session.expire_all()
    books = _load_books_by_ids(book_ids, skip_held=True)
    groups = _groups_of(books, settings)
    if len(groups) != 1:
        return None
    return {**groups[0], "group_hash": group["group_hash"],
            "dismissed_by": sorted({*groups[0]["dismissed_by"], *(group.get("dismissed_by") or ())})}


def get_duplicate_groups_from_index(settings, include_dismissed=False, user_id=None, candidate_book_ids=None):
    duplicate_groups = []
    grouped = [[int(book_id) for book_id in ids.split(",") if book_id]
               for _key, ids, _count in _duplicate_key_rows(settings, candidate_book_ids=candidate_book_ids)]
    # Many groups with one query: a query for each took half a minute for 700 groups.
    # Not the books waiting for review (their keys are in the index for the Review page's
    # flag): auto-resolve must not keep one and delete the copy people can see.
    loaded = {}
    for batch_ids in _chunks((book_id for ids in grouped for book_id in ids), DUPLICATE_INDEX_REBUILD_BATCH_SIZE):
        loaded.update((book.id, book) for book in _load_books_by_ids(batch_ids, user_id=user_id, skip_held=True))
    for book_ids in grouped:
        books = [loaded[book_id] for book_id in book_ids if book_id in loaded]
        if len(books) < 2:
            continue
        duplicate_groups.extend(_groups_of(books, settings))

    duplicate_groups.sort(key=lambda group: (group["title"].lower(), group["author"].lower()))
    if not include_dismissed:
        duplicate_groups = filter_dismissed_groups(duplicate_groups, user_id=user_id)
    return duplicate_groups


def books_with_duplicates(settings, book_ids, user_id=None):
    """Which of ``book_ids`` share a duplicate key with another book, leaving out groups
    the user dismissed. The usual case touches no book rows."""
    wanted = {int(book_id) for book_id in book_ids}
    if not wanted:
        return set()
    grouped = [{int(b) for b in ids.split(",") if b} for _key, ids, _count in _duplicate_key_rows(settings)]
    groups = [group for ids in grouped if ids & wanted for group in _groups_of(_load_books_by_ids(ids), settings)]
    if user_id:
        groups = filter_dismissed_groups(groups, user_id=user_id)
    return {book.id for group in groups for book in group["books"]} & wanted


def _cached_group_book_ids(group):
    if "book_ids" in group:
        return {int(book_id) for book_id in group.get("book_ids", [])}
    return {int(book.id) for book in group.get("books", [])}


def _serialize_group_for_cache(group):
    if "book_ids" in group:
        book_ids = [int(book_id) for book_id in group.get("book_ids", [])]
    else:
        book_ids = [book.id for book in group.get("books", [])]
    return {
        "title": group.get("title", ""),
        "author": group.get("author", ""),
        "count": group.get("count", 0),
        "group_hash": group.get("group_hash", ""),
        "dismissed_by": list(group.get("dismissed_by") or ()),
        "book_ids": book_ids,
    }


def _write_duplicate_cache_groups(cwa_db, duplicate_groups, max_book_id):
    serialized_groups = [_serialize_group_for_cache(group) for group in duplicate_groups]
    cwa_db.cur.execute(
        """
        UPDATE cwa_duplicate_cache
        SET scan_timestamp = ?,
            duplicate_groups_json = ?,
            total_count = ?,
            scan_pending = 0,
            last_scanned_book_id = ?
        WHERE id = 1
        """,
        (datetime.now().isoformat(), json.dumps(serialized_groups), len(serialized_groups), max_book_id),
    )
    cwa_db.con.commit()


def merge_affected_groups_into_cache(candidate_book_ids, settings):
    candidate_book_ids = {int(book_id) for book_id in candidate_book_ids if book_id is not None}
    if len(candidate_book_ids) > MAX_INCREMENTAL_BOOK_IDS:
        mark_duplicate_index_pending("incremental candidate set too large")
        return {"updated": False, "pending": True, "reason": "candidate set too large"}
    if not candidate_book_ids:
        return {"updated": False, "pending": False, "merged_count": 0}

    affected_ids = set(candidate_book_ids)
    affected_ids.update(_indexed_group_book_ids_for_books(settings, candidate_book_ids))

    upsert_result = upsert_book_keys(candidate_book_ids, settings)
    missing_ids = upsert_result.get("missing_ids", [])
    if missing_ids:
        delete_book_keys(missing_ids)
    affected_rows = _duplicate_key_rows(settings, candidate_book_ids=candidate_book_ids)
    for _duplicate_key, book_ids_str, _count in affected_rows:
        affected_ids.update(int(book_id) for book_id in book_ids_str.split(",") if book_id)

    cwa_db = CWA_DB()
    cache_data = cwa_db.get_duplicate_cache() or {}
    cached_groups = cache_data.get("duplicate_groups", []) or []
    retained_groups = [group for group in cached_groups if not (_cached_group_book_ids(group) & affected_ids)]
    fresh_groups = get_duplicate_groups_from_index(settings, include_dismissed=True, candidate_book_ids=affected_ids)
    merged_groups = retained_groups + fresh_groups
    merged_groups.sort(key=lambda group: (group["title"].lower(), group["author"].lower()))
    _write_duplicate_cache_groups(cwa_db, merged_groups, _current_max_book_id())
    return {"updated": True, "pending": False, "merged_count": len(merged_groups)}


def mark_duplicate_index_pending(reason=None):
    cwa_db = CWA_DB()
    cwa_db.cur.execute("UPDATE cwa_duplicate_cache SET scan_pending = 1 WHERE id = 1")
    cwa_db.con.commit()
    if reason:
        log.info("[cwa-duplicates] Duplicate index marked pending: %s", reason)
    return True


def duplicate_index_is_empty():
    """True when the library has books but no duplicate index for the current settings.

    The index is only ever built by a full scan. A library that already had books
    before the index existed (an upgrade from a version without it, or with other
    matching rules) has no rows for these settings, and the after-import scan can never
    pass the baseline check on its own, because the books it isn't asked to scan are
    missing from the index.
    """
    if not library_has_books():
        return False
    cwa_db = CWA_DB()
    cwa_db.cur.execute("SELECT 1 FROM cwa_duplicate_book_keys WHERE criteria_fingerprint = ? LIMIT 1",
                       (get_criteria_fingerprint(cwa_db.cwa_settings),))
    return cwa_db.cur.fetchone() is None


def has_valid_duplicate_index_baseline(settings, candidate_book_ids=None):
    cwa_db = CWA_DB()
    cache_data = cwa_db.get_duplicate_cache()

    candidate_ids = {int(book_id) for book_id in candidate_book_ids or [] if book_id is not None}
    library_book_ids = _current_library_book_ids()
    if not library_book_ids:
        return True

    # A fresh library can build its initial duplicate index incrementally when
    # the candidate set covers every current book.
    if not cache_data:
        return bool(candidate_ids) and library_book_ids.issubset(candidate_ids)

    if cache_data.get("scan_pending") and not candidate_ids:
        return False

    if library_book_ids and int(cache_data.get("last_scanned_book_id") or 0) <= 0:
        if candidate_ids and library_book_ids.issubset(candidate_ids):
            return True
        return False

    fingerprint = get_criteria_fingerprint(settings)
    cwa_db.cur.execute(
        "SELECT book_id FROM cwa_duplicate_book_keys WHERE criteria_fingerprint = ?",
        (fingerprint,),
    )
    indexed_book_ids = {int(row[0]) for row in cwa_db.cur.fetchall()}
    missing_book_ids = library_book_ids - indexed_book_ids
    if not missing_book_ids:
        return True

    return missing_book_ids.issubset(candidate_ids)


def ingest_batch_follow_up_pending():
    return (
        os.path.exists(INGEST_BATCH_ACTIVE_FILE)
        or os.path.exists(INGEST_BATCH_DIRTY_FILE)
        or os.path.exists(f"{INGEST_BATCH_DIRTY_FILE}.running")
    )


def duplicate_index_needs_manual_full_scan(settings):
    """Return True only when UI should ask for a manual full scan.

    During active imports, the debounced after-import scan is responsible for
    indexing books newer than the last full baseline. Do not turn that temporary
    lag into a manual full-scan requirement.
    """
    cwa_db = CWA_DB()
    cache_data = cwa_db.get_duplicate_cache()
    if not cache_data:
        return library_has_books()

    library_book_ids = _current_library_book_ids()
    if not library_book_ids:
        return False

    last_scanned_book_id = int(cache_data.get("last_scanned_book_id") or 0)
    if last_scanned_book_id <= 0:
        return not ingest_batch_follow_up_pending()

    fingerprint = get_criteria_fingerprint(settings)
    cwa_db.cur.execute(
        "SELECT book_id FROM cwa_duplicate_book_keys WHERE criteria_fingerprint = ?",
        (fingerprint,),
    )
    indexed_book_ids = {int(row[0]) for row in cwa_db.cur.fetchall()}
    missing_book_ids = library_book_ids - indexed_book_ids
    if not missing_book_ids:
        return False

    missing_existing_books = {book_id for book_id in missing_book_ids if book_id <= last_scanned_book_id}
    if missing_existing_books:
        return True

    if ingest_batch_follow_up_pending():
        return False

    return True
