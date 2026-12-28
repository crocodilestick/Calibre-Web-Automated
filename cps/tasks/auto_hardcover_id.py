# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import json
import time
from datetime import datetime, timedelta
from os import getenv
from types import SimpleNamespace
from typing import List, Optional

from cps import config, db, logger, ub
from cps import metadata_match as matching
from cps.services import hardcover_ids
from cps.services.worker import CalibreTask, STAT_FAIL, STAT_FINISH_SUCCESS, STAT_CANCELLED, STAT_ENDED
from flask_babel import lazy_gettext as N_

# Import the Hardcover provider
try:
    from cps.metadata_provider.hardcover import Hardcover
except ImportError:
    Hardcover = None


# Hardcover allows 60 requests a minute and 5,000 a day per account. This leaves some of both
# for searches and reading sync, which may use the same one.
REQUEST_GAP = 1.2           # seconds from one request to the next
KEEP_DAILY = 300


class DailyLimit(Exception):
    """Hardcover won't answer more today."""

    def __init__(self):
        super().__init__("Hardcover's daily request limit is nearly used up. Run this again tomorrow for the rest.")


class TaskAutoHardcoverID(CalibreTask):
    """
    Background task to automatically fetch Hardcover IDs for books in the library.

    It goes through every book without a Hardcover identifier, except those waiting for
    review and those it searched for in the last 30 days without finding anything. Each is
    searched by ISBN (a hundred books per request), then by title, then by title and author. A result that is certainly the book, and
    scores at least ``min_confidence``, is written to it; anything less waits for an admin.
    Five errors in a row end the run.
    """

    def __init__(self,
                 min_confidence: float = 0.85,
                 request_gap: float = REQUEST_GAP,
                 max_backoff_errors: int = 5,
                 user: str = "System",
                 task_message=N_('Auto-fetching Hardcover IDs')):
        super(TaskAutoHardcoverID, self).__init__(task_message)
        self.log = logger.create()
        self.calibre_db = db.CalibreDB(expire_on_commit=False, init=True)
        self.min_confidence = min_confidence
        self.request_gap = request_gap
        self.next_request = 0.0
        self.by_isbn = {}           # ISBN-13 -> the editions found, for the books being looked up
        self.by_title = {}          # book id -> the books found with its title
        self.max_backoff_errors = max_backoff_errors
        self.user = user
        
        # Stats tracking
        self.books_processed = 0
        self.auto_matched = 0
        self.queued_for_review = 0
        self.skipped_no_results = 0
        self.errors = 0
        self.total_confidence = 0.0
        
        # Error tracking for exponential backoff
        self.consecutive_errors = 0
        self.last_error = None
        self.current_delay = 0.0

    def _cancel_requested(self) -> bool:
        if self.stat in (STAT_CANCELLED, STAT_ENDED):
            return True
        if hardcover_ids.stop_requested():      # pressed in another web worker
            self.stat = STAT_CANCELLED
            return True
        return False

    def _sleep_with_cancel_check(self, total_seconds: float, step: float = 0.5) -> bool:
        """
        Sleep in small increments so cancellation can be detected promptly.
        Returns False if cancellation was requested.
        """
        end_time = time.time() + total_seconds
        while time.time() < end_time:
            if self._cancel_requested():
                self.log.info("Task cancelled by user")
                return False
            time.sleep(min(step, max(0, end_time - time.time())))
        return True

    def run(self, worker_thread):
        # Check if Hardcover provider is available
        if Hardcover is None:
            self._handleError("Hardcover provider not available")
            return
        
        # Check if valid token exists
        token = self._get_hardcover_token()
        if not token:
            self._handleError("No valid Hardcover token found. Add one in Settings > Metadata, or set HARDCOVER_TOKEN.")
            return

        self.provider = Hardcover()
        lock = hardcover_ids.RunLock()
        if not lock.acquire():
            self.log.info("A Hardcover ID lookup is already running, so this one is not needed")
            self._handleSuccess()
            return
        hardcover_ids.clear_stop()
        self.started = datetime.now().isoformat()
        try:
            self._share_status()
            self._look_up_books()
        except Exception as ex:
            self.log.error(f"The Hardcover ID lookup stopped: {ex}")
            self._handleError(str(ex))
        finally:
            if self.books_processed or self.errors:
                self._save_stats()
            self._share_status()
            hardcover_ids.clear_stop()
            lock.release()
            self.calibre_db.session.close()

    def _look_up_books(self):
        book_ids = self._get_books_without_hardcover_id()
        total_books = len(book_ids)
        self.log.info(f"Looking up the Hardcover IDs of {total_books} books")

        for position, book_id in enumerate(book_ids, 1):
            if (position - 1) % Hardcover.ISBNS_PER_REQUEST == 0:
                together = book_ids[position - 1:position - 1 + Hardcover.ISBNS_PER_REQUEST]
                self._look_up_isbns(together)
                self._look_up_titles(together)
            if self._cancel_requested():
                self.log.info("Task cancelled by user")
                return
            if self.consecutive_errors >= self.max_backoff_errors:
                error_msg = f"Stopped after {self.max_backoff_errors} errors in a row. The last one: {self.last_error}."
                self.log.error(error_msg)
                self._handleError(error_msg)
                return
            try:
                book = self._load(book_id)
                if book is None:
                    continue        # deleted, or given an ID, since the run began
                self._process_book(book)
                self.books_processed += 1
                self.consecutive_errors = 0
                self.current_delay = 0.0
            except DailyLimit:
                raise
            except Exception as e:
                self.log.error(f"Error processing book {book_id}: {e}")
                self.last_error = e
                self.errors += 1
                self.consecutive_errors += 1
                self.current_delay = min(max(self.current_delay, 1.0) * 2, 60.0)
                self.log.warning(f"Consecutive errors: {self.consecutive_errors}. Increasing delay to {self.current_delay}s")
            self.progress = position / total_books
            self._share_status()
            if self.current_delay and position < total_books and not self._sleep_with_cancel_check(self.current_delay):
                return

        self.log.info(f"Hardcover auto-fetch completed: {self.books_processed} processed, "
                      f"{self.auto_matched} auto-matched, {self.queued_for_review} queued for review, "
                      f"{self.skipped_no_results} skipped (no results), {self.errors} errors")
        self._handleSuccess()

    def _ask(self, provider, search, *args):
        """One request, no sooner than Hardcover allows. None when the run was stopped meanwhile."""
        for _attempt in range(3):
            if not self._sleep_with_cancel_check(self.next_request - time.time()):
                return None
            if provider.daily_left is not None and provider.daily_left <= KEEP_DAILY:
                raise DailyLimit()
            self.next_request = time.time() + self.request_gap
            results = search(*args)
            if provider.retry_after is None:
                break
            if provider.retry_after > 300:
                raise DailyLimit()
            self.log.info(f"Hardcover asked to wait {provider.retry_after:.0f} s")
            self.next_request = time.time() + provider.retry_after + 1
        if not results and provider.last_error:
            raise RuntimeError(provider.last_error)  # not "nothing found": count it and slow down
        return results or []

    def _look_up_isbns(self, book_ids):
        """Ask for the ISBNs of these books in one go. If that fails, each is asked for by itself."""
        self.by_isbn = {}
        isbns = set()
        for book_id in book_ids:
            book = self._load(book_id)
            isbns.add(matching.isbn13(matching.book_isbn(book) or "") if book else "")
        isbns.discard("")
        if not isbns:
            return
        # Hardcover may list only the ten digit form
        wanted = sorted(isbns | {i for i in map(hardcover_ids.isbn10, isbns) if i})
        found = {isbn: [] for isbn in isbns}
        size = Hardcover.ISBNS_PER_REQUEST
        for start in range(0, len(wanted), size):
            try:
                results = self._ask(self.provider, self.provider.search_isbns, wanted[start:start + size])
            except RuntimeError as e:
                self.log.warning(f"Could not look up ISBNs: {e}")
                return
            for result in results or []:
                for isbn in matching.result_isbns(result) & isbns:
                    found[isbn].append(result)
        self.by_isbn = found

    def _look_up_titles(self, book_ids):
        """Ask for the exact titles of the books their ISBN didn't settle, in one go too. The
        books it misses are searched for one by one."""
        self.by_title = {}
        titles_of, authors = {}, set()
        for book in filter(None, map(self._load, book_ids)):
            wanted = self._as_match_book(book)
            if not hardcover_ids.settled(hardcover_ids.rank(wanted, self._editions(wanted), self._scorer(book))):
                titles, names = hardcover_ids.spellings(wanted)
                if titles and names:
                    titles_of[book.id] = titles
                    authors |= names
        if not titles_of:
            return
        try:
            results = self._ask(self.provider, self.provider.search_titles,
                                sorted(set().union(*titles_of.values())), sorted(authors))
        except RuntimeError as e:
            self.log.warning(f"Could not look up titles: {e}")
            return
        self.by_title = {book_id: [r for r in results or [] if r.title in titles]
                         for book_id, titles in titles_of.items()}

    def _editions(self, wanted):
        return self.by_isbn.get(matching.isbn13(wanted.isbn or ""), [])

    def _share_status(self):
        """Let the other web workers see how the run is doing."""
        hardcover_ids.save_status({
            "stat": self.stat, "progress": self.progress, "error": self.error, "user": self.user, "added": self.started,
            "books_processed": self.books_processed, "auto_matched": self.auto_matched,
            "queued_for_review": self.queued_for_review, "skipped_no_results": self.skipped_no_results,
            "errors": self.errors})

    def _get_hardcover_token(self) -> Optional[str]:
        """Get Hardcover token from environment or config"""
        token = (
            getattr(config, "config_hardcover_token", None)
            or getenv("HARDCOVER_TOKEN")
        )
        return token

    def _get_books_without_hardcover_id(self) -> List[int]:
        """
        The ids of the books to look up, newest first: those without any Hardcover identifier,
        whose match isn't waiting for review, and that weren't searched for in vain lately.
        """
        queue = ub.HardcoverMatchQueue
        since = (datetime.utcnow() - timedelta(days=hardcover_ids.TRIED_DAYS)).isoformat()
        waiting = {book_id for (book_id,) in ub.session.query(queue.book_id).filter(queue.reviewed == 0)}
        tried = dict(ub.session.query(queue.book_id, queue.search_query).filter(
            queue.review_action == hardcover_ids.NOT_FOUND, queue.reviewed_at >= since).all())
        ids = [book_id for (book_id,) in self.calibre_db.session.query(db.Books.id).filter(
            ~db.Books.identifiers.any(db.Identifiers.type.in_(hardcover_ids.TYPES))).order_by(db.Books.id.desc())]
        self.calibre_db.session.rollback()
        # A book whose title, author or ISBN was edited is worth another search.
        return [i for i in ids if i not in waiting
                and not (i in tried and tried[i] == self._asked(self._load(i)))]

    def _load(self, book_id: int):
        """What the lookup needs of a book, as plain values: the database isn't kept busy while
        Hardcover answers. None when the book is gone or has an ID by now."""
        session = self.calibre_db.session
        try:
            book = session.query(db.Books).filter(db.Books.id == book_id).first()
            if book is None or any(i.type in hardcover_ids.TYPES for i in book.identifiers):
                return None
            return SimpleNamespace(
                id=book.id, title=book.title or "", pubdate=book.pubdate, series_index=book.series_index,
                **{name: [SimpleNamespace(name=x.name) for x in getattr(book, name)]
                   for name in ("authors", "series", "publishers")},
                identifiers=[SimpleNamespace(type=i.type, val=i.val) for i in book.identifiers])
        finally:
            session.rollback()

    @staticmethod
    def _as_match_book(book) -> matching.Book:
        return matching.Book(title=book.title, authors=[a.name for a in book.authors], isbn=matching.book_isbn(book))

    def _asked(self, book) -> str:
        return "\n".join(hardcover_ids.queries(self._as_match_book(book))) if book else ""

    def _scorer(self, book):
        wanted = self._as_match_book(book)
        return lambda result: Hardcover.calculate_confidence_score(
            result=result,
            query_title=book.title,
            query_authors=wanted.authors,
            query_isbn=wanted.isbn,
            query_series=book.series[0].name if book.series else None,
            query_series_index=book.series_index if book.series else None,
            query_publisher=book.publishers[0].name if book.publishers else None,
            query_year=str(book.pubdate)[:4] if book.pubdate else None)

    def _process_book(self, book):
        """Search for one book, then apply the match, queue it for review or note that there is none."""
        wanted, score = self._as_match_book(book), self._scorer(book)
        rejected = hardcover_ids.rejected_ids(book.id)
        editions = self._editions(wanted)
        # What was asked for all books together. Keyed apart: of a book found by ISBN and by title,
        # only the first knows the edition, and only the searches below know its other titles.
        found = {(str(r.id), r.title, kind): r
                 for kind, results in (("isbn", editions), ("title", self.by_title.get(book.id, [])))
                 for r in results if str(r.id) not in rejected}
        ranked = hardcover_ids.rank(wanted, found.values(), score)
        search_query = wanted.isbn if editions else book.title
        queries = [q for q in hardcover_ids.queries(wanted) if q not in self.by_isbn]
        if ranked and ranked[0].grade == matching.SURE:
            queries = queries[:1]       # only to see whether readers use another entry
        for query in queries:
            if hardcover_ids.settled(ranked):
                break
            search_query = query
            self.log.debug(f"Searching Hardcover for: {query}")
            results = self._ask(self.provider, self.provider.search, query)
            if results is None:
                return
            for result in results:
                if str(result.id) not in rejected:
                    # an ISBN search gives the edition's title, a title search the book's
                    found.setdefault((str(result.id), result.title), result)
            ranked = hardcover_ids.rank(wanted, found.values(), score)

        # After an admin said no once, only a real match is worth asking about again.
        if not ranked or not (ranked[0].grade if rejected else hardcover_ids.worth_a_look(wanted, ranked)):
            self.log.debug(f"No Hardcover match for book {book.id} '{book.title}'")
            self._note(book, hardcover_ids.NOT_FOUND, self._asked(book))
            self.skipped_no_results += 1
            return

        best = ranked[0]
        self.log.debug(f"Best match for book {book.id}: score={best.score:.3f}, reason={best.reason}")
        if best.grade == matching.SURE and best.score >= self.min_confidence:
            if self._apply_hardcover_id(book, best.result):
                self._note(book, hardcover_ids.AUTO, search_query, [best])
                self.auto_matched += 1
                self.total_confidence += best.score
                self.log.info(f"Auto-matched book {book.id} '{book.title}' to Hardcover ID {best.result.id} "
                              f"(confidence: {best.score:.3f})")
        else:
            self._note(book, None, search_query, ranked[:5])
            self.queued_for_review += 1
            self.log.debug(f"Queued book {book.id} '{book.title}' for manual review (confidence: {best.score:.3f})")

    def _apply_hardcover_id(self, book, result) -> bool:
        """Write the match to the book. False when it was deleted or got an ID meanwhile."""
        if self._load(book.id) is None:
            return False
        try:
            hardcover_ids.write_identifiers(
                self.calibre_db, book.id, {k: v for k, v in result.identifiers.items() if k in hardcover_ids.TYPES})
            self.calibre_db.session.commit()
            return True
        except Exception:
            self.calibre_db.session.rollback()
            raise

    def _note(self, book, action: Optional[str], search_query: str, candidates=()):
        """Store what became of a book. Without an ``action`` its candidates wait for an admin."""
        now = datetime.utcnow().isoformat()
        queue = ub.HardcoverMatchQueue
        try:
            ub.session.query(queue).filter(
                queue.book_id == book.id, queue.review_action == hardcover_ids.NOT_FOUND).delete()
            ub.session.add(queue(
                book_id=book.id,
                book_title=book.title,
                book_authors=", ".join(a.name for a in book.authors),
                search_query=search_query,
                hardcover_results=json.dumps([{
                    'id': str(c.result.id),
                    'title': c.result.title,
                    'authors': c.result.authors,
                    'url': c.result.url,
                    'cover': c.result.cover,
                    'description': c.result.description or "",
                    'series': c.result.series or "",
                    'series_index': str(c.result.series_index) if c.result.series_index else "",
                    'publisher': c.result.publisher or "",
                    'publishedDate': c.result.publishedDate or "",
                    'identifiers': {k: str(v) for k, v in c.result.identifiers.items()}
                } for c in candidates]),
                confidence_scores=json.dumps([[c.score, c.reason] for c in candidates]),
                created_at=now,
                reviewed=1 if action else 0,
                review_action=action,
                reviewed_at=now if action else None,
                selected_result_id=str(candidates[0].result.id) if action == hardcover_ids.AUTO else None
            ))
            ub.session.commit()
        except Exception:
            ub.session.rollback()
            raise

    def _save_stats(self):
        """Save statistics to CWA database"""
        try:
            from contextlib import closing
            from scripts.cwa_db import CWA_DB
            cwa_db = CWA_DB()  # keep it alive: dropping it closes its connection
            with closing(cwa_db.con) as con:

                avg_confidence = (self.total_confidence / self.auto_matched) if self.auto_matched > 0 else 0.0

                query = """
                    INSERT INTO hardcover_auto_fetch_stats
                    (timestamp, books_processed, auto_matched, queued_for_review,
                     skipped_no_results, errors, avg_confidence)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """

                con.execute(
                    query,
                    (
                        datetime.utcnow().isoformat(),
                        self.books_processed,
                        self.auto_matched,
                        self.queued_for_review,
                        self.skipped_no_results,
                        self.errors,
                        avg_confidence
                    )
                )
                con.commit()

            self.log.debug("Saved Hardcover auto-fetch stats to database")

        except Exception as e:
            self.log.warning(f"Error saving stats to database: {e}")

    @property
    def name(self):
        return "Auto-fetch Hardcover IDs"

    @property
    def is_cancellable(self):
        return True

    def _handleSuccess(self):
        self.stat = STAT_FINISH_SUCCESS
        self.progress = 1.0

    def _handleError(self, error_message):
        self.stat = STAT_FAIL
        self.progress = 1.0
        self.error = error_message
