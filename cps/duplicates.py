# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from . import paths as cwa_paths
from flask_babel import gettext as _
from sqlalchemy import and_
from sqlalchemy.sql.expression import true, false
from datetime import datetime, timezone
import contextlib
import fcntl
import hashlib
import os
import time
from shutil import copyfile

from . import db, calibre_db, libraries, logger, ub, config, duplicate_restore, helper
from .services.worker import WorkerThread, STAT_FINISH_SUCCESS, STAT_FAIL, STAT_ENDED, STAT_CANCELLED
from .cw_login import current_user

import sys
sys.path.insert(1, cwa_paths.scripts_dir())
from cwa_db import CWA_DB
from format_tiers import DEFAULT_FORMAT_PRIORITY, best_format_rank, format_priority_from_settings

log = logger.create()


RESOLVE_LOCK_WAIT = 600  # a copy can hold gigabytes of audio, and all of it is backed up


@contextlib.contextmanager
def resolving():
    """One merge or duplicate resolution at a time, in any worker. Two at once, each keeping
    another copy, would delete both."""
    from .services import generation
    fd = os.open(os.path.join(generation.shared_dir(), ".cwa-duplicate-resolution.lock"),
                 os.O_RDWR | os.O_CREAT, 0o666)
    try:
        deadline = time.monotonic() + RESOLVE_LOCK_WAIT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("another merge or duplicate resolution is still running")
                time.sleep(0.1)
        yield
    finally:
        os.close(fd)  # drops the lock


def _duplicate_scan_transiently_pending():
    try:
        from cps.duplicate_index import ingest_batch_follow_up_pending
        if ingest_batch_follow_up_pending():
            return True
    except Exception as ex:
        log.debug("[cwa-duplicates] Could not check ingest follow-up marker state: %s", str(ex))

    try:
        from cps.cwa_functions import duplicate_scan_debounce_pending
        if duplicate_scan_debounce_pending():
            return True
    except Exception as ex:
        log.debug("[cwa-duplicates] Could not check duplicate scan debounce state: %s", str(ex))

    try:
        terminal_stats = {STAT_FINISH_SUCCESS, STAT_FAIL, STAT_ENDED, STAT_CANCELLED}
        for __, __, __, task, __ in WorkerThread.get_instance().tasks:
            if task.stat in terminal_stats:
                continue
            if task.__class__.__name__ == "TaskDuplicateScan" or str(getattr(task, "name", "")).lower() == "duplicate scan":
                return True
    except Exception as ex:
        log.debug("[cwa-duplicates] Could not check duplicate scan worker state: %s", str(ex))

    return False


def _normalize_timestamp(ts):
    if ts is None:
        return None
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def _timestamp_or_default(ts, default):
    normalized = _normalize_timestamp(ts)
    return normalized if normalized is not None else default


_AWARE_MIN = datetime.min.replace(tzinfo=timezone.utc)
_AWARE_MAX = datetime.max.replace(tzinfo=timezone.utc)


def generate_group_hash(title, author):
    """Generate MD5 hash for a duplicate group based on title and author
    
    Args:
        title: Book title (will be normalized)
        author: Primary author name (will be normalized)
        
    Returns:
        32-character MD5 hash string
    """
    # Normalize inputs - lowercase, strip whitespace
    normalized_title = (title or "untitled").lower().strip()
    normalized_author = (author or "unknown").lower().strip()
    
    # Create composite key
    composite = f"{normalized_title}|{normalized_author}"
    
    # Generate MD5 hash
    return hashlib.md5(composite.encode('utf-8')).hexdigest()


def validate_resolution_strategy(strategy):
    """Validate that strategy is one of the allowed values"""
    valid_strategies = ['newest', 'oldest', 'merge', 'highest_quality_format', 'most_metadata', 'largest_file_size']
    return strategy in valid_strategies


def _has_files(book):
    """Whether any of the book's files is there."""
    return any(helper.has_file(book, data) for data in book.data)


def _followed_story_books():
    try:
        import cwa_web_stories
        return cwa_web_stories.followed_books()
    except Exception as e:
        log.warning("[cwa-duplicates] Could not look up followed web stories: %s", e)
        return set()


def select_book_to_keep(books, strategy):
    """
    Select which book to keep from a duplicate group based on strategy.
    
    Args:
        books: List of book objects of one group
        strategy: see validate_resolution_strategy
    
    Returns:
        The book object to keep
    """
    if not books:
        return None

    # A copy whose files are gone (or that never had any) is not worth keeping over one with files.
    books = [book for book in books if _has_files(book)] or books
    # A followed web story keeps its own book: its updates would replace the file of another.
    followed = _followed_story_books()
    books = [book for book in books if book.id in followed] or books

    def added(book):
        # Books of one batch can share a timestamp; the higher id came later.
        return _timestamp_or_default(book.timestamp, _AWARE_MIN), book.id
    
    if strategy == 'newest':
        # Keep the most recently added book
        return max(books, key=added)

    elif strategy == 'oldest':
        # Keep the earliest added book
        return min(books, key=lambda b: (_timestamp_or_default(b.timestamp, _AWARE_MAX), b.id))

    elif strategy == 'merge':
        # Merge into the newest book by default
        return max(books, key=lambda b: _timestamp_or_default(b.timestamp, _AWARE_MIN))
    
    elif strategy == 'highest_quality_format':
        # Optionally rank converted formats as their source format, so a native EPUB beats one made from a MOBI
        try:
            cwa_db = CWA_DB()
            format_priority = format_priority_from_settings(cwa_db.cwa_settings)
            origins = {}
            if cwa_db.cwa_settings.get('duplicate_rank_converted_as_source'):
                origins = cwa_db.format_origins_for_books([b.id for b in books])
        except Exception as e:
            log.warning("[cwa-duplicates] Error loading format priority from settings, using defaults: %s", str(e))
            format_priority = dict(DEFAULT_FORMAT_PRIORITY)
            origins = {}

        def get_best_format_score(book):
            """Calculate best format score for a book"""
            if not book.data:
                return 0
            return best_format_rank([data.format for data in book.data], format_priority, origins.get(book.id))

        # Keep book with highest quality format, fallback to newest if tie
        return max(books, key=lambda b: (get_best_format_score(b), _timestamp_or_default(b.timestamp, _AWARE_MIN)))
    
    elif strategy == 'most_metadata':
        # Count metadata completeness
        def metadata_score(book):
            score = 0
            
            # Tags, up to five: a long list says little about the rest
            if hasattr(book, 'tags') and book.tags:
                score += min(len(book.tags), 5) * 2

            if getattr(book, 'has_cover', False):
                score += 5
            
            # Series
            if hasattr(book, 'series') and book.series:
                score += 5
            
            # Rating
            if hasattr(book, 'ratings') and book.ratings:
                for rating in book.ratings:
                    if rating.rating and rating.rating > 0:
                        score += 3
            
            # Description/comments
            if hasattr(book, 'comments') and book.comments:
                for comment in book.comments:
                    if comment.text and len(comment.text.strip()) > 50:
                        score += 10
            
            # Publisher
            if hasattr(book, 'publishers') and book.publishers:
                score += 2
            
            # Published date; calibre stores the year 101 when there is none
            if getattr(book, 'pubdate', None) and book.pubdate.year > 101:
                score += 2
            
            # Identifiers (ISBN, etc.)
            if hasattr(book, 'identifiers') and book.identifiers:
                score += len(book.identifiers) * 3
            
            # Number of formats
            if hasattr(book, 'data') and book.data:
                score += len(book.data)
            
            return score
        
        # Keep book with most complete metadata, fallback to newest if tie
        return max(books, key=lambda b: (metadata_score(b), _timestamp_or_default(b.timestamp, _AWARE_MIN)))
    
    elif strategy == 'largest_file_size':
        # Sum all format file sizes
        def total_file_size(book):
            if not book.data:
                return 0
            return sum(data.uncompressed_size for data in book.data if hasattr(data, 'uncompressed_size') and data.uncompressed_size)
        
        # Keep book with largest total file size, fallback to newest if tie
        return max(books, key=lambda b: (total_file_size(b), _timestamp_or_default(b.timestamp, _AWARE_MIN)))
    
    else:
        # Default fallback: keep newest
        return max(books, key=lambda b: _timestamp_or_default(b.timestamp, _AWARE_MIN))


def filter_dismissed_groups(duplicate_groups, user_id=None):
    """Filter dismissed duplicate groups for a given user."""
    if not duplicate_groups:
        return []
    if user_id is None:
        try:
            user_id = current_user.id
        except Exception:
            user_id = None
    if not user_id:
        return duplicate_groups

    try:
        dismissed_groups = ub.session.query(ub.DismissedDuplicateGroup.group_hash)\
            .filter(ub.DismissedDuplicateGroup.user_id == user_id)\
            .all()
        return _without_dismissed(duplicate_groups, {row[0] for row in dismissed_groups})
    except Exception as e:
        log.error("[cwa-duplicates] Error filtering dismissed groups: %s", str(e))
        return duplicate_groups


def _without_dismissed(duplicate_groups, dismissed_hashes):
    return [group for group in duplicate_groups
            if not dismissed_hashes & {group.get('group_hash'), *(group.get('dismissed_by') or ())}]


def groups_safe_to_auto_resolve(duplicate_groups):
    """The groups CWA may delete from without anybody looking: sure matches that no user dismissed.

    Raises when the dismissals can't be read, so that nothing is deleted then."""
    dismissed = {row[0] for row in ub.session.query(ub.DismissedDuplicateGroup.group_hash).all()}
    return _without_dismissed([group for group in duplicate_groups if not group.get('doubt')], dismissed)


def load_duplicate_groups_for_user(settings, user_id):
    """(duplicate_groups, needs_full_scan) as the Duplicates page shows them to user_id.

    Groups come from the duplicate index, minus the user's dismissed groups and books
    hidden by their filters; empty while the index still needs a manual full scan, and
    while duplicate detection is off.
    """
    if not settings.get('duplicate_detection_enabled', 1):
        return [], False
    duplicate_groups = []
    duplicate_index_needs_full_scan = True

    try:
        from cps.duplicate_index import (
            duplicate_index_needs_manual_full_scan,
            get_duplicate_groups_from_index,
            library_has_books,
        )

        duplicate_index_needs_full_scan = (
            library_has_books()
            and duplicate_index_needs_manual_full_scan(settings)
            and not _duplicate_scan_transiently_pending()
        )
        if duplicate_index_needs_full_scan:
            log.info("[cwa-duplicates] Duplicate index baseline missing; prompting for manual full scan")
        else:
            duplicate_groups = get_duplicate_groups_from_index(
                settings,
                include_dismissed=False,
                user_id=user_id,
            )
    except Exception as index_ex:
        log.warning("[cwa-duplicates] Could not load duplicate index state: %s", str(index_ex))
    return duplicate_groups, duplicate_index_needs_full_scan


def load_dismissed_groups_for_user(settings, user_id):
    """The groups user_id marked as not a duplicate, as long as the books are there."""
    from cps.duplicate_index import get_duplicate_groups_from_index
    if not (settings.get('duplicate_detection_enabled', 1)
            and ub.session.query(ub.DismissedDuplicateGroup.id).filter_by(user_id=user_id).first()):
        return []
    groups = get_duplicate_groups_from_index(settings, include_dismissed=True, user_id=user_id)
    shown = {group['group_hash'] for group in filter_dismissed_groups(groups, user_id)}
    return [group for group in groups if group['group_hash'] not in shown]


def count_duplicates_for_badge(user_id):
    """How many groups the last scan left for user_id; 0 while notifications or detection are off."""
    cwa_db = CWA_DB()
    if not (cwa_db.cwa_settings.get('duplicate_detection_enabled', 1)
            and cwa_db.cwa_settings.get('duplicate_notifications_enabled', 1)):
        return 0
    cached = cwa_db.get_duplicate_cache() or {}
    return len(filter_dismissed_groups(cached.get('duplicate_groups') or [], user_id))


def get_next_duplicate_scan_run(settings):
    """Compute next scheduled duplicate scan run time based on settings."""
    try:
        enabled = bool(settings.get('duplicate_scan_enabled', 0))
        cron_expr = (settings.get('duplicate_scan_cron') or '').strip()

        if not enabled:
            return None

        if not cron_expr:
            return None

        from apscheduler.triggers.cron import CronTrigger
        now = datetime.now().astimezone()
        trigger = CronTrigger.from_crontab(cron_expr, timezone=now.tzinfo)
        next_run = trigger.get_next_fire_time(None, now)
        return next_run.isoformat() if next_run else None
    except Exception:
        return None


def get_common_filters(user_id=None, allow_show_archived=False, return_all_languages=False):
    """Build common filters using either current_user or a specific user_id.

    Falls back to no-op filters if user context is unavailable.
    """
    try:
        if user_id is None:
            return calibre_db.common_filters(allow_show_archived=allow_show_archived,
                                             return_all_languages=return_all_languages)
    except Exception:
        # No request context: every book except the ones waiting for review
        return calibre_db.not_held()

    try:
        user = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
        if not user:
            return calibre_db.not_held()

        if not allow_show_archived:
            archived_books = (ub.session.query(ub.ArchivedBook)
                              .filter(ub.ArchivedBook.user_id == int(user.id))
                              .filter(ub.ArchivedBook.is_archived == True)
                              .all())
            archived_book_ids = [archived_book.book_id for archived_book in archived_books]
            archived_filter = db.Books.id.notin_(archived_book_ids)
        else:
            archived_filter = true()

        return and_(calibre_db._restrictions(user, return_all_languages, notify=False), archived_filter,
                    calibre_db.not_held())
    except Exception as ex:
        log.error("[cwa-duplicates] Could not build the book restrictions of user %s, hiding all books: %s",
                  user_id, ex)
        return false()


def _dismissal_hashes(user, group_hash):
    """The hashes to store: the group's own, which stands for its title and author, and one for
    each two of its books, which still knows them once they have another title."""
    hashes = {group_hash}
    try:
        from cps.duplicate_index import get_duplicate_groups_from_index, pair_hash
        for group in get_duplicate_groups_from_index(CWA_DB().cwa_settings, include_dismissed=True, user_id=user.id):
            if group["group_hash"] == group_hash:
                ids = sorted(book.id for book in group["books"])
                hashes.update(pair_hash(one, other) for one, other in zip(ids, ids[1:]))
    except Exception as ex:
        log.warning("[cwa-duplicates] Could not look up the books of group %s: %s", group_hash, ex)
    return hashes


def dismiss_duplicate_group_for_user(user, group_hash):
    """Record that `user` dismissed the group. False when it already was."""
    hashes = _dismissal_hashes(user, group_hash)
    known = {row[0] for row in ub.session.query(ub.DismissedDuplicateGroup.group_hash)
             .filter(ub.DismissedDuplicateGroup.user_id == user.id)
             .filter(ub.DismissedDuplicateGroup.group_hash.in_(hashes))}
    for missing in sorted(hashes - known):
        ub.session.add(ub.DismissedDuplicateGroup(user_id=user.id, group_hash=missing))
    ub.session.commit()
    if group_hash in known:
        return False

    log.info("[cwa-duplicates] User %s dismissed duplicate group %s",
            user.name, group_hash)
    return True


def undismiss_duplicate_group_for_user(user, group_hash):
    """Remove `user`'s dismissal of the group. False when it was not dismissed."""
    hashes = {group_hash}
    try:
        # It may have been dismissed under another copy's hash.
        for group in load_dismissed_groups_for_user(CWA_DB().cwa_settings, user.id):
            if group['group_hash'] == group_hash:
                hashes.update(group.get('dismissed_by') or ())
    except Exception as e:
        log.warning("[cwa-duplicates] Could not look up the dismissed group %s: %s", group_hash, e)
    deleted = ub.session.query(ub.DismissedDuplicateGroup)\
        .filter(ub.DismissedDuplicateGroup.user_id == user.id)\
        .filter(ub.DismissedDuplicateGroup.group_hash.in_(hashes))\
        .delete(synchronize_session=False)

    ub.session.commit()

    if deleted:
        log.info("[cwa-duplicates] User %s un-dismissed duplicate group %s",
                user.name, group_hash)
    return bool(deleted)


def trigger_duplicate_scan(allow_sync_fallback=True):
    """Queue a manual full duplicate scan for current_user. Returns (payload, status).

    When the worker cannot take the task the index is rebuilt synchronously, unless
    allow_sync_fallback is False (then 503).
    """
    try:
        try:
            from cps.duplicate_index import ingest_batch_follow_up_pending
            if ingest_batch_follow_up_pending():
                log.info("[cwa-duplicates] Manual full scan blocked while ingest is active")
                return {
                    'success': False,
                    'blocked': True,
                    'reason': 'ingest_in_progress',
                    'message': _('Import is in progress. Run a full duplicate scan after ingest finishes.'),
                }, 409
        except Exception as ex:
            log.warning("[cwa-duplicates] Could not check ingest state before manual scan: %s", str(ex))

        # Invalidate cache and run fresh scan
        cwa_db = CWA_DB()
        cwa_db.invalidate_duplicate_cache()

        # Queue background task
        try:
            from cps.tasks.duplicate_scan import TaskDuplicateScan
            task = TaskDuplicateScan(full_scan=True, trigger_type='manual', user_id=current_user.id)
            WorkerThread.add(current_user.name, task, hidden=False)

            log.info("[cwa-duplicates] Manual scan queued by user %s (task_id=%s)", 
                    current_user.name, task.id)
            print(f"[cwa-duplicates] Manual scan queued for user {current_user.name}, task_id={task.id}", flush=True)

            return {
                'success': True,
                'message': _('Duplicate scan queued'),
                'task_id': str(task.id),
                'queued': True
            }, 200
        except Exception as e:
            if not allow_sync_fallback:
                log.error("[cwa-duplicates] Failed to queue scan task: %s", str(e))
                return {
                    'success': False,
                    'queued': False,
                    'error': str(e)
                }, 503
            log.error("[cwa-duplicates] Failed to queue scan task, falling back to sync scan: %s", str(e))
            print(f"[cwa-duplicates] Failed to queue task, using fallback: {str(e)}", flush=True)

            # Fallback to synchronous scan to avoid hard failures
            from cps.duplicate_index import get_duplicate_groups_from_index, rebuild_duplicate_index

            settings = cwa_db.cwa_settings
            rebuild_metadata = rebuild_duplicate_index(settings)
            duplicate_groups = get_duplicate_groups_from_index(
                settings,
                include_dismissed=False,
                user_id=current_user.id if current_user else None,
            )
            all_groups = get_duplicate_groups_from_index(settings, include_dismissed=True)
            max_book_id = rebuild_metadata.get('max_book_id', 0)
            cwa_db.update_duplicate_cache(all_groups, len(all_groups), max_book_id)

            # Check if auto-resolution is enabled for fallback sync scan
            if len(duplicate_groups) > 0:
                try:
                    auto_resolve_enabled = cwa_db.cwa_settings.get('duplicate_auto_resolve_enabled', 0)
                    auto_resolve_strategy = cwa_db.cwa_settings.get('duplicate_auto_resolve_strategy', 'newest')
                    
                    if auto_resolve_enabled:
                        log.info("[cwa-duplicates] Auto-resolution enabled in fallback, triggering with strategy: %s", 
                                auto_resolve_strategy)
                        print(f"[cwa-duplicates] Fallback scan complete, triggering auto-resolution (strategy: {auto_resolve_strategy})", 
                              flush=True)
                        
                        # Pass the pre-scanned duplicate groups to avoid re-scanning
                        result = auto_resolve_duplicates(
                            strategy=auto_resolve_strategy,
                            dry_run=False,
                            user_id=current_user.id if current_user else None,
                            trigger_type='automatic',
                            duplicate_groups=duplicate_groups
                        )
                        
                        if result['success'] and result['resolved_count'] > 0:
                            log.info("[cwa-duplicates] Fallback auto-resolution completed: resolved=%s, kept=%s, deleted=%s",
                                    result['resolved_count'], result['kept_count'], result['deleted_count'])
                            print(f"[cwa-duplicates] Fallback auto-resolution completed: {result['resolved_count']} groups resolved", 
                                  flush=True)
                            
                            # Re-scan to get updated counts after resolution
                            rebuild_metadata = rebuild_duplicate_index(settings)
                            duplicate_groups = get_duplicate_groups_from_index(
                                settings,
                                include_dismissed=False,
                                user_id=current_user.id if current_user else None,
                            )
                            all_groups = get_duplicate_groups_from_index(settings, include_dismissed=True)
                            cwa_db.update_duplicate_cache(
                                all_groups,
                                len(all_groups),
                                rebuild_metadata.get('max_book_id', max_book_id),
                            )
                            log.debug("[cwa-duplicates] Cache refreshed after fallback auto-resolution")
                except Exception as ex:
                    log.error("[cwa-duplicates] Error during fallback auto-resolution: %s", str(ex))
                    print(f"[cwa-duplicates] Fallback auto-resolution error: {str(ex)}", flush=True)

            return {
                'success': True,
                'message': _('Duplicate scan completed (fallback)'),
                'count': len(duplicate_groups),
                'fallback': True,
                'queued': False,
                'fallback_reason': str(e)
            }, 200
        
    except Exception as e:
        log.error("[cwa-duplicates] Error triggering scan: %s", str(e))
        return {
            'success': False,
            'error': str(e)
        }, 500


def restore_removed_copies(user, entry):
    """Put the copies one resolution deleted back in the library. Returns their new ids.

    The group is marked "Not a duplicate" for `user`, before the books are back, so that no scan
    removes them again. Raises when a copy can't be added; those already back stay.
    """
    from cps.duplicate_index import get_duplicate_groups_from_index, merge_affected_groups_into_cache
    newly = dismiss_duplicate_group_for_user(user, entry["group_hash"])
    restored = []
    try:
        for folder in duplicate_restore.backups(entry)[0]:
            restored.append(duplicate_restore.restore_folder(folder, entry["kept_book_id"]))
            log.info("[cwa-duplicates] User %s restored %s as book %s", user.name, folder, restored[-1])
    except Exception:
        if newly and not restored:
            undismiss_duplicate_group_for_user(user, entry["group_hash"])
        raise
    finally:
        if restored:
            try:
                settings = CWA_DB().cwa_settings
                merge_affected_groups_into_cache(restored, settings)
                # Details edited since can give the group another hash.
                for group in get_duplicate_groups_from_index(settings, candidate_book_ids=restored):
                    dismiss_duplicate_group_for_user(user, group["group_hash"])
            except Exception as ex:
                log.warning("[cwa-duplicates] Could not index restored books %s: %s", restored, ex)
    return restored


def _get_duplicate_groups_for_resolution(user_id=None):
    """The groups the Duplicates page lists: what is not on the page is not deleted."""
    return load_duplicate_groups_for_user(CWA_DB().cwa_settings, user_id)[0]


def _refresh_duplicate_cache_after_resolution(cwa_db):
    """Refresh cached duplicate groups after resolution removes books/index rows."""
    try:
        from cps.duplicate_index import get_duplicate_groups_from_index, _current_max_book_id

        duplicate_groups = get_duplicate_groups_from_index(cwa_db.cwa_settings, include_dismissed=True)
        if not cwa_db.update_duplicate_cache(duplicate_groups, len(duplicate_groups), _current_max_book_id()):
            raise RuntimeError("update_duplicate_cache returned False")
        log.debug("[cwa-duplicates] Duplicate cache refreshed after auto-resolution")
    except Exception as ex:
        log.warning("[cwa-duplicates] Failed to refresh cache after resolution: %s", str(ex))
        try:
            cwa_db.invalidate_duplicate_cache()
        except Exception as invalidate_ex:
            log.warning("[cwa-duplicates] Failed to invalidate cache after resolution: %s", str(invalidate_ex))


def _still_to_resolve(duplicate_groups, settings, trigger_type, errors):
    """Each group as it is now, one at a time and with the lock held until the caller asks for the
    next one. Leaves out those that changed since the scan so that nothing may be deleted."""
    from cps.duplicate_index import group_as_it_is_now
    # Noted first: a book that is gone by the time of its turn can't be asked for its id any more.
    for group, book_ids in [(group, [book.id for book in group['books']]) for group in duplicate_groups]:
        title = group.get('title', 'unknown')
        try:
            with resolving():
                now = group_as_it_is_now(group, book_ids, settings)
                if now is None or (trigger_type == 'automatic' and not groups_safe_to_auto_resolve([now])):
                    log.info("[cwa-duplicates] Left '%s' alone: it changed since the scan", title)
                    continue
                yield now
        except Exception as ex:
            log.error("[cwa-duplicates] Could not resolve duplicate group '%s': %s", title, ex)
            errors.append(f"Group '{title}': {ex}")


def auto_resolve_duplicates(strategy='newest', dry_run=False, user_id=None, trigger_type='manual', duplicate_groups=None):
    """
    Automatically resolve duplicate books by keeping one and deleting others.
    
    Args:
        strategy: see validate_resolution_strategy
        dry_run: If True, return preview without actually deleting
        user_id: User ID triggering the resolution (for audit), None for system-initiated
        trigger_type: 'manual', 'scheduled', or 'automatic'
        duplicate_groups: Pre-scanned duplicate groups. If None, those on the Duplicates page.
    
    Returns:
        dict with keys:
            'success': bool
            'resolved_count': int (number of groups resolved)
            'deleted_count': int (total books deleted)
            'kept_count': int (total books kept)
            'errors': list of error messages
            'preview': list of dicts (if dry_run=True) with 'group', 'kept_book', 'deleted_books'
    """
    try:
        start_time = time.time()
        
        log.info("[cwa-duplicates] Starting auto-resolution (strategy=%s, dry_run=%s, trigger=%s, pre_scanned=%s)", 
                 strategy, dry_run, trigger_type, duplicate_groups is not None)
        print(f"[cwa-duplicates] Auto-resolve starting: strategy={strategy}, dry_run={dry_run}, trigger={trigger_type}, " 
              f"pre_scanned={duplicate_groups is not None}", flush=True)
        
        # Initialize database sessions for thread safety
        from cps.ub import init_db_thread
        try:
            init_db_thread()
        except Exception:
            pass
        
        calibre_db.ensure_session()
        
        # Disk space check (strategy-dependent thresholds)
        try:
            import shutil as shutil_disk
            stat = shutil_disk.disk_usage(cwa_paths.config_dir())
            available_gb = stat.free / (1024**3)
            
            # Merge strategy needs more space (copies formats before deletion)
            min_space_gb = 2.0 if strategy == 'merge' else 0.5
            
            if available_gb < min_space_gb:
                log.warning("[cwa-duplicates] Low disk space (%.2f GB available, %.2f GB recommended for %s strategy)", 
                           available_gb, min_space_gb, strategy)
                print(f"[cwa-duplicates] WARNING: Low disk space ({available_gb:.2f} GB available, "
                      f"{min_space_gb:.2f} GB recommended for {strategy} strategy)", flush=True)
                
                if trigger_type == 'automatic' and available_gb < min_space_gb * 0.5:
                    # For automatic triggers, abort if critically low
                    return {
                        'success': False,
                        'resolved_count': 0,
                        'deleted_count': 0,
                        'kept_count': 0,
                        'errors': [f'Insufficient disk space: {available_gb:.2f} GB available, {min_space_gb} GB required']
                    }
        except Exception as e:
            log.debug("[cwa-duplicates] Disk space check failed: %s", str(e))
        
        import shutil
        
        # Validate strategy
        if not validate_resolution_strategy(strategy):
            return {'success': False, 'errors': [f'Invalid strategy: {strategy}']}
        
        if duplicate_groups is None:
            duplicate_groups = _get_duplicate_groups_for_resolution(user_id)
        if trigger_type == 'automatic':
            found = len(duplicate_groups)
            duplicate_groups = groups_safe_to_auto_resolve(duplicate_groups)
            if len(duplicate_groups) < found:
                log.info("[cwa-duplicates] Left %d dismissed or unsure group(s) for review", found - len(duplicate_groups))
        
        if not duplicate_groups:
            return {
                'success': True,
                'resolved_count': 0,
                'deleted_count': 0,
                'kept_count': 0,
                'errors': [],
                'message': 'No unresolved duplicates found'
            }
        
        result = {
            'success': True,
            'resolved_count': 0,
            'deleted_count': 0,
            'kept_count': 0,
            'errors': [],
            'preview': [] if dry_run else None
        }
        
        cwa_db = CWA_DB()
        
        groups = duplicate_groups if dry_run else _still_to_resolve(
            duplicate_groups, cwa_db.cwa_settings, trigger_type, result['errors'])
        for group in groups:
            try:
                # Select book to keep
                book_to_keep = select_book_to_keep(group['books'], strategy)
                
                if not book_to_keep:
                    result['errors'].append(f"Could not select book to keep for group: {group['title']}")
                    continue
                
                # Get books to delete
                books_to_delete = [b for b in group['books'] if b.id != book_to_keep.id]
                
                if not books_to_delete:
                    continue  # Only one book in group, nothing to resolve
                
                if dry_run:
                    kept_formats = []
                    if book_to_keep.data:
                        for data in book_to_keep.data:
                            if data.format and data.format not in kept_formats:
                                kept_formats.append(data.format)
                    if strategy == 'merge':
                        for book in books_to_delete:
                            if book.data:
                                for data in book.data:
                                    if data.format and data.format not in kept_formats:
                                        kept_formats.append(data.format)
                    # Preview mode: just collect info
                    result['preview'].append({
                        'group_hash': group['group_hash'],
                        'title': group['title'],
                        'author': group['author'],
                        'kept_book_id': book_to_keep.id,
                        'kept_book_timestamp': book_to_keep.timestamp.strftime('%Y-%m-%d %H:%M') if book_to_keep.timestamp else 'Unknown',
                        'kept_book_formats': kept_formats,
                        'deleted_book_ids': [b.id for b in books_to_delete],
                        'deleted_books_info': [{
                            'id': b.id,
                            'timestamp': b.timestamp.strftime('%Y-%m-%d %H:%M') if b.timestamp else 'Unknown',
                            'formats': [d.format for d in b.data] if b.data else []
                        } for b in books_to_delete]
                    })
                    result['kept_count'] += 1
                    result['deleted_count'] += len(books_to_delete)
                    result['resolved_count'] += 1
                    continue
                
                # Actual resolution mode
                # Re-fetch books in the active session to avoid detached object issues
                book_to_keep_id = book_to_keep.id
                books_to_delete_ids = [b.id for b in books_to_delete]
                book_to_keep_ref = calibre_db.get_book(book_to_keep_id)
                if not book_to_keep_ref:
                    result['errors'].append(f"Book to keep (ID {book_to_keep_id}) no longer exists")
                    continue
                books_to_delete = [calibre_db.get_book(book_id) for book_id in books_to_delete_ids]
                books_to_delete = [b for b in books_to_delete if b]
                if not books_to_delete:
                    continue
                book_to_keep = book_to_keep_ref

                deleted_ids = []
                backup_dir = cwa_paths.processed_books_dir("duplicate_resolutions", f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_group_{group['group_hash'][:8]}")

                if strategy == 'merge':
                    try:
                        merge_duplicate_group(book_to_keep, books_to_delete)
                    except Exception as e:
                        # or the formats added so far are saved with the next group
                        calibre_db.session.rollback()
                        log.error("[cwa-duplicates] Error merging books for group '%s': %s", group.get('title', 'unknown'), e)
                        result['errors'].append(f"Group '{group.get('title', 'unknown')}': merge failed: {str(e)}")
                        continue
                
                # Backup and delete each duplicate
                for book in books_to_delete:
                    book_id = book.id  # can't be read from the book any more once a query failed
                    try:
                        print(f"[cwa-duplicates-auto] Starting deletion of book {book.id}...", flush=True)
                        
                        # Backup book files
                        book_path = os.path.join(config.get_book_path(), book.path)
                        if (book.data and not getattr(config, 'config_use_google_drive', False)
                                and not os.path.isdir(book_path)):
                            # Moved, or the disk it is on isn't there: nothing could be backed up.
                            raise Exception(f"its folder is missing: {book_path}")
                        if os.path.exists(book_path):
                            backup_path = os.path.join(backup_dir, f"book_{book.id}")
                            print(f"[cwa-duplicates-auto] Backing up book {book.id} to {backup_path}...", flush=True)
                            os.makedirs(backup_dir, exist_ok=True)
                            shutil.copytree(book_path, backup_path)
                            duplicate_restore.write_metadata(book, backup_path)
                            duplicate_restore.write_libraries(book, backup_path)
                            log.info("[cwa-duplicates] Backed up book %s to %s", book.id, backup_path)

                        # Shelves, read status, progress and highlights of the copy go to the one that stays
                        from cps.reader_data import move_reader_data
                        libraries.merged_into(book, book_to_keep)
                        move_reader_data(book.id, book_to_keep.id)
                        
                        print(f"[cwa-duplicates-auto] Deleting book {book.id} from library...", flush=True)
                        # Delete from Calibre library (bypass user permission check for automatic resolution)
                        from cps import helper
                        delete_result, delete_error = helper.delete_book(book, config.get_book_path(), book_format="")
                        
                        if not delete_result:
                            raise Exception(f"Delete failed: {delete_error}")
                        
                        print(f"[cwa-duplicates-auto] Cleaning up database for book {book.id}...", flush=True)
                        # Clean up database references
                        from cps.editbooks import delete_whole_book
                        delete_whole_book(book.id, book)
                        
                        calibre_db.session.commit()
                        deleted_ids.append(book.id)
                        log.info("[cwa-duplicates] Deleted duplicate book %s: %s", book.id, book.title)
                        
                        print(f"[cwa-duplicates-auto] Cancelling tasks for book {book.id}...", flush=True)
                        # Cancel any pending tasks for this book
                        try:
                            from cps.services.worker import WorkerThread
                            worker = WorkerThread.get_instance()
                            if worker:
                                cancelled_count = worker.cancel_tasks_for_book(book.id)
                                if cancelled_count > 0:
                                    log.info("[cwa-duplicates] Cancelled %d pending task(s) for deleted book %s", 
                                            cancelled_count, book.id)
                                    print(f"[cwa-duplicates-auto] Cancelled {cancelled_count} pending task(s) for book {book.id}", 
                                          flush=True)
                        except Exception as cancel_ex:
                            log.warning("[cwa-duplicates] Failed to cancel tasks for book %s: %s", book.id, cancel_ex)
                        
                        print(f"[cwa-duplicates-auto] Cancelling scheduled jobs for book {book.id}...", flush=True)
                        # Cancel any scheduled jobs (auto-send, etc.) for this book
                        try:
                            cancelled_scheduled = cwa_db.scheduled_cancel_for_book(book.id)
                            if cancelled_scheduled > 0:
                                log.info("[cwa-duplicates] Cancelled %d scheduled job(s) for deleted book %s", 
                                        cancelled_scheduled, book.id)
                        except Exception as schedule_ex:
                            log.warning("[cwa-duplicates] Failed to cancel scheduled jobs for book %s: %s", book.id, schedule_ex)
                        
                        print(f"[cwa-duplicates-auto] Book {book.id} deletion complete", flush=True)
                        
                    except Exception as e:
                        calibre_db.session.rollback()
                        ub.session.rollback()
                        log.error("[cwa-duplicates] Error deleting book %s: %s", book_id, e)
                        result['errors'].append(f"Failed to delete book {book_id}: {str(e)}")
                
                if deleted_ids:
                    try:
                        from cps.duplicate_index import delete_book_keys
                        delete_book_keys(deleted_ids)
                    except Exception as e:
                        log.warning("[cwa-duplicates] Failed to delete duplicate index keys for books %s: %s",
                                    deleted_ids, str(e))

                    # Log to audit table
                    cwa_db.log_duplicate_resolution(
                        group_hash=group['group_hash'],
                        group_title=group['title'],
                        group_author=group['author'],
                        kept_book_id=book_to_keep.id,
                        deleted_book_ids=deleted_ids,
                        strategy=strategy,
                        trigger_type=trigger_type,
                        user_id=user_id,
                        notes=f"Resolved {len(deleted_ids)} duplicate(s) using {strategy} strategy"
                    )
                    
                    result['resolved_count'] += 1
                    result['kept_count'] += 1
                    result['deleted_count'] += len(deleted_ids)
                    
                    log.info("[cwa-duplicates] Resolved duplicate group '%s' by %s: kept book %s, deleted %s duplicates", 
                            group['title'], group['author'], book_to_keep.id, len(deleted_ids))
                    
                    # Docker log for automatic triggers
                    if trigger_type == 'automatic':
                        print(f"[cwa-duplicates-auto] ✓ Resolved '{group['title']}' by {group['author']}: "
                              f"kept book {book_to_keep.id}, deleted {len(deleted_ids)} duplicate(s) [{strategy} strategy]", 
                              flush=True)
            
            except Exception as e:
                log.error("[cwa-duplicates] Error resolving duplicate group '%s': %s", group.get('title', 'unknown'), e)
                result['errors'].append(f"Group '{group.get('title', 'unknown')}': {str(e)}")
        

        if result['errors']:
            result['success'] = False
        
        # Refresh cache only after real deletions. Dry-run previews report the
        # would-be deleted count but must not mutate scan/index state.
        if not dry_run and result['deleted_count'] > 0:
            _refresh_duplicate_cache_after_resolution(cwa_db)
        
        # Log timing information
        elapsed_time = time.time() - start_time
        log.info("[cwa-duplicates] Auto-resolution completed in %.2f seconds: resolved=%d, kept=%d, deleted=%d, errors=%d",
                 elapsed_time, result['resolved_count'], result['kept_count'], result['deleted_count'], len(result['errors']))
        print(f"[cwa-duplicates] Auto-resolution completed in {elapsed_time:.2f}s: "
              f"resolved={result['resolved_count']}, kept={result['kept_count']}, deleted={result['deleted_count']}, "
              f"errors={len(result['errors'])}", flush=True)
        
        return result
        
    finally:
        # Always cleanup sessions
        try:
            if calibre_db.session is not None:
                calibre_db.session.close()
        except Exception:
            pass


def merge_duplicate_group(book_to_keep, books_to_merge):
    """Merge formats from duplicate books into the target book."""
    if not book_to_keep or not books_to_merge:
        return

    to_book = calibre_db.get_book(book_to_keep.id)
    if not to_book:
        raise ValueError("Target book not found for merge")

    existing_formats = [file.format for file in to_book.data if helper.has_file(to_book, file)]
    had_formats = len(existing_formats)
    author_name = "unknown"
    if to_book.authors:
        author_name = to_book.authors[0].name
    to_name = helper.get_valid_filename(to_book.title, chars=96) + ' - ' + helper.get_valid_filename(author_name, chars=96)

    for source in books_to_merge:
        from_book = calibre_db.get_book(source.id)
        if not from_book:
            continue
        copied_formats = []
        for element in from_book.data:
            listed = next((file for file in to_book.data if file.format == element.format), None)
            if listed and not helper.has_file(from_book, element):
                continue  # neither copy has the file
            if element.format not in existing_formats:
                # A format that is listed but whose file is gone gets its file back.
                filepath_new = os.path.normpath(os.path.join(
                    config.get_book_path(), to_book.path,
                    (listed.name if listed else to_name) + "." + element.format.lower()))
                copyfile(helper.file_path(from_book, element), filepath_new)
                if listed:
                    listed.uncompressed_size = element.uncompressed_size
                else:
                    to_book.data.append(db.Data(to_book.id,
                                                element.format,
                                                element.uncompressed_size,
                                                to_name))
                existing_formats.append(element.format)
                copied_formats.append(element.format)
        from cps.editbooks import copy_format_origins
        copy_format_origins(from_book.id, to_book.id, copied_formats)
    if len(existing_formats) > had_formats:
        to_book.last_modified = datetime.now(timezone.utc)  # so a Kobo hears of the new format
    calibre_db.session.commit()
