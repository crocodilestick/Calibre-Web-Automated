# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Run outbound lookups (metadata providers) without freezing the web server.

The web server is gevent without monkey patching: every request runs on one OS thread.
Waiting on a concurrent.futures future there (as_completed, result(), or leaving a
`with ThreadPoolExecutor()` block, which joins its threads) stops every other request
until the slowest provider answers, and a provider with no socket timeout can take
minutes. run_lookups() instead:

- runs calls on one long-lived thread pool, never joined by a request;
- waits cooperatively (gevent.sleep) when called on the gevent hub's thread;
- returns at the deadline with whatever finished, marking the rest timed out;
- lets a key have at most MAX_IN_FLIGHT calls running; more wait for a free slot, so a
  provider that hangs cannot use up the pool for everyone else;
- gives requests calls made inside lookups a timeout when the provider set none, so a
  hung call frees its slot.
"""

import concurrent.futures
import html
import inspect
import os
import threading
import time

try:
    import gevent
except ImportError:  # gevent is optional (tornado server, tests)
    gevent = None

DEFAULT_DEADLINE = float(os.environ.get("CWA_LOOKUP_DEADLINE", "30"))
MAX_IN_FLIGHT = int(os.environ.get("CWA_LOOKUP_MAX_IN_FLIGHT", "4"))
_POOL_SIZE = int(os.environ.get("CWA_LOOKUP_THREADS", "16"))

_pool = None
_pool_lock = threading.Lock()
_in_flight = {}
_in_flight_lock = threading.Lock()


def _executor():
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = concurrent.futures.ThreadPoolExecutor(max_workers=_POOL_SIZE, thread_name_prefix="lookup")
        return _pool


def _on_gevent_hub_thread():
    """True inside a gevent greenlet: blocking here would block the server's event loop."""
    if gevent is None:
        return False
    return isinstance(gevent.getcurrent(), gevent.Greenlet)


def _release(key):
    with _in_flight_lock:
        _in_flight[key] = max(0, _in_flight.get(key, 1) - 1)


def in_flight(key):
    with _in_flight_lock:
        return _in_flight.get(key, 0)


class LookupResult:
    __slots__ = ("done", "failed", "timed_out", "busy", "refused")

    def __init__(self):
        self.done = {}        # key -> return value
        self.failed = {}      # key -> exception
        self.timed_out = []   # keys still running at the deadline
        self.busy = []        # keys never started: earlier calls held every slot until the deadline
        self.refused = {}     # key -> why a request inside a finished call got no answer

    def answered(self, key):
        """Whether an empty result from ``key`` means "nothing found". Providers mostly log
        a failed request and return an empty list, which looks the same from outside."""
        return key in self.done and (bool(self.done[key]) or key not in self.refused)


def language_kwargs(provider, book_language):
    """The book's language, for providers whose search takes it (Kobo picks its
    country store by it, #1427). Others keep the three-argument call."""
    if not book_language:
        return {}
    try:
        params = inspect.signature(provider.search).parameters
    except (TypeError, ValueError):
        return {}
    return {"book_language": book_language} if "book_language" in params else {}


# The site answered with a check for bots. The Fetch metadata window says so.
BLOCKED = "blocked by the site's bot check"


def gave_no_answer(reason):
    """For a provider that skips a request itself (its rate limit is used up), or doesn't use
    requests: the empty list it returns then doesn't mean "nothing found"."""
    if getattr(_lookup_thread, "active", False):
        _lookup_thread.refused = reason


def _try_submit(key, function):
    """Start ``function`` unless ``key`` already has MAX_IN_FLIGHT calls running. None if full."""
    with _in_flight_lock:
        if _in_flight.get(key, 0) >= MAX_IN_FLIGHT:
            return None
        _in_flight[key] = _in_flight.get(key, 0) + 1

    def task():
        _lookup_thread.active = True
        _lookup_thread.refused = None
        try:
            return function(), _lookup_thread.refused
        finally:
            _lookup_thread.active = False
            _release(key)
    try:
        return _executor().submit(task)
    except RuntimeError:  # pool shut down at exit
        _release(key)
        raise


def _plain_names(records):
    """The records with "&amp;" and the like in names turned into the characters. Some sources
    send them coded. Descriptions are HTML and stay as they are."""
    def plain(value):
        if isinstance(value, str):
            return html.unescape(value)
        return [plain(v) for v in value] if isinstance(value, list) else value
    for record in records if isinstance(records, list) else ():
        for name in ("title", "authors", "series", "publisher", "tags", "other_titles"):
            if getattr(record, name, None):
                setattr(record, name, plain(getattr(record, name)))
    return records


def run_lookups(calls, deadline=None, poll=0.05):
    """Run ``calls`` (a list of ``(key, function)``) in parallel and wait at most ``deadline`` s.

    A key that already has MAX_IN_FLIGHT calls running waits for a free slot within the
    same deadline; if none frees up it is reported in ``busy``. Never raises for a failing
    call; see LookupResult. Keys must be unique per call.
    """
    _install_http_timeout()
    deadline = DEFAULT_DEADLINE if deadline is None else deadline
    result = LookupResult()
    pending = {}
    waiting = []
    for key, function in calls:
        try:
            future = _try_submit(key, function)
        except RuntimeError as exc:
            result.failed[key] = exc
            continue
        if future is None:
            waiting.append((key, function))
        else:
            pending[future] = key

    end = time.monotonic() + deadline
    cooperative = _on_gevent_hub_thread()
    while pending or waiting:
        remaining = end - time.monotonic()
        if remaining <= 0:
            break
        for key, function in list(waiting):
            future = _try_submit(key, function)
            if future is not None:
                waiting.remove((key, function))
                pending[future] = key
        if cooperative or not pending:
            if cooperative:
                gevent.sleep(min(poll, remaining))
            else:
                time.sleep(min(poll, remaining))
            finished = [f for f in pending if f.done()]
        else:
            finished, _ = concurrent.futures.wait(pending, timeout=min(remaining, poll * 4) if waiting else remaining,
                                                  return_when=concurrent.futures.FIRST_COMPLETED)
        for future in finished:
            key = pending.pop(future)
            try:
                found, refused = future.result()
                result.done[key] = _plain_names(found)
                if refused:
                    result.refused[key] = refused
            except Exception as exc:  # noqa: BLE001 - a provider may raise anything
                result.failed[key] = exc
    result.timed_out = list(pending.values())
    result.busy = [key for key, _ in waiting]
    return result


# Providers call requests without a timeout more often than not, and a thread cannot be
# killed, so a hung call would hold its slot for good. Inside lookup threads only, a
# requests call without a timeout gets (connect, read) = (10, deadline) seconds.
_lookup_thread = threading.local()
_http_patched = False


def _install_http_timeout():
    global _http_patched
    if _http_patched:
        return
    try:
        import requests
    except ImportError:
        return
    original = requests.sessions.Session.request

    def request(self, method, url, **kwargs):
        if kwargs.get("timeout") is None and getattr(_lookup_thread, "active", False):
            kwargs["timeout"] = (10, DEFAULT_DEADLINE)
        try:
            response = original(self, method, url, **kwargs)
        except requests.RequestException as exc:
            _lookup_thread.refused = type(exc).__name__
            raise
        if response.status_code in (403, 429) or response.status_code >= 500:
            _lookup_thread.refused = "HTTP {}".format(response.status_code)
        return response

    requests.sessions.Session.request = request
    _http_patched = True
