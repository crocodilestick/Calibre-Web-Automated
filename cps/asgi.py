# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The ASGI app that uvicorn serves: a small FastAPI shell with the Flask app mounted.

Flask requests run on a bounded thread pool (a2wsgi), one request per thread, so a slow
request holds one thread instead of the whole server. The shell itself answers
/health/live from the event loop: it says whether this process can still serve Flask
requests, without needing a free Flask thread or the database.

Unhealthy means: every Flask thread is busy and the oldest request has run longer than
CWA_STUCK_SECONDS (default 300). The worker then dumps its stacks and exits by itself
(cps/serve.py, CWAUvicornWorker.callback_notify), so gunicorn starts a fresh one; with
several workers an outside probe would only ever reach one of them. gunicorn also
restarts a worker whose event loop stops (worker timeout).
"""

import itertools
import os
import threading
import time

from a2wsgi import WSGIMiddleware
from fastapi import FastAPI
from fastapi.responses import JSONResponse, PlainTextResponse

WEB_THREADS = int(os.environ.get("CWA_WEB_THREADS", "32"))
STUCK_SECONDS = float(os.environ.get("CWA_STUCK_SECONDS", "300"))


class InFlight:
    """Start times of the Flask requests running now."""

    def __init__(self):
        self._lock = threading.Lock()
        self._started = {}
        self._next = itertools.count()

    def begin(self):
        key = next(self._next)
        with self._lock:
            self._started[key] = time.monotonic()
        return key

    def end(self, key):
        with self._lock:
            self._started.pop(key, None)

    def snapshot(self):
        with self._lock:
            starts = list(self._started.values())
        now = time.monotonic()
        return {"busy": len(starts), "threads": WEB_THREADS,
                "oldest_seconds": round(now - min(starts), 1) if starts else 0.0}


def stuck_state(in_flight):
    """The snapshot when every Flask thread has been busy too long, else None."""
    state = in_flight.snapshot()
    if state["busy"] >= WEB_THREADS and state["oldest_seconds"] > STUCK_SECONDS:
        return state
    return None


def _access_line(environ, status, sent, seconds):
    """One request in the format of the old server's access log (cps/gevent_wsgi.py)."""
    path = environ.get("RAW_URI") or environ.get("PATH_INFO", "")
    if environ.get("QUERY_STRING") and "?" not in path:
        path += "?" + environ["QUERY_STRING"]
    return '%s - - [%s] "%s %s %s" %s %s %.6f' % (
        environ.get("HTTP_X_FORWARDED_FOR") or environ.get("REMOTE_ADDR") or "-",
        time.strftime("%Y-%m-%d %H:%M:%S"), environ.get("REQUEST_METHOD", ""), path,
        environ.get("SERVER_PROTOCOL", ""), status, sent or "-", seconds)


def _logged(wsgi_app, access_log):
    """Write each request to the access log once its response is closed."""
    def app(environ, start_response):
        started = time.monotonic()
        seen = {"status": "000", "sent": 0}

        def noting_start(status, headers, exc_info=None):
            seen["status"] = status.split()[0]
            return start_response(status, headers, exc_info)

        def write():
            try:
                access_log.info("%s", _access_line(environ, seen["status"], seen["sent"], time.monotonic() - started))
            except Exception:  # a log line is not worth failing a request over
                pass

        try:
            body = wsgi_app(environ, noting_start)
        except BaseException:
            write()
            raise
        return _LoggedBody(body, seen, write)
    return app


class _LoggedBody:
    def __init__(self, body, seen, write):
        self._body = body
        self._seen = seen
        self._write = write

    def __iter__(self):
        for chunk in self._body:
            self._seen["sent"] += len(chunk)
            yield chunk

    def close(self):
        try:
            close = getattr(self._body, "close", None)
            if close:
                close()
        finally:
            self._write()


def _tracked(wsgi_app, in_flight):
    """Count a request as running until the server closes its response."""
    def app(environ, start_response):
        # The path as the client sent it, as gunicorn's own workers and werkzeug pass it on.
        raw_path = (environ.get("asgi.scope") or {}).get("raw_path")
        if raw_path is not None:
            environ.setdefault("RAW_URI", raw_path.decode("latin1"))
        key = in_flight.begin()
        try:
            body = wsgi_app(environ, start_response)
        except BaseException:
            in_flight.end(key)
            raise
        return _ClosingBody(body, in_flight, key)
    return app


class _ClosingBody:
    def __init__(self, body, in_flight, key):
        self._body = body
        self._in_flight = in_flight
        self._key = key

    def __iter__(self):
        return iter(self._body)

    def close(self):
        try:
            close = getattr(self._body, "close", None)
            if close:
                close()  # runs Flask's teardown handlers
        finally:
            self._in_flight.end(self._key)


def _release_sessions(flask_app):
    """Give each request's database sessions back at the end of the request.

    Every Flask request now runs on a pool thread of its own, so the thread's scoped
    sessions belong to that request alone. Without this a pool thread would keep its
    connection, and its identity map, from one request to the next.
    """
    from . import ub

    # The calibre session is released by cps/__init__.py (release_request_session and
    # session_factory.remove()); this covers app.db.
    @flask_app.teardown_appcontext
    def _remove_sessions(_exc=None):
        try:
            if ub.session is not None and hasattr(ub.session, "remove"):
                ub.session.remove()
        except Exception:
            pass


class KeepAliveLimit:
    """Close a keep-alive connection after max_requests requests.

    Every worker accepts from the same socket, and a worker accepts on its event loop,
    which stays free while its Flask threads are busy. So the worker that is up first
    (workers boot one at a time) takes every connection a client opens, and keep-alive
    pins them there: in the soak one of three workers served all 24 users while the
    other two idled. Closing a connection now and then makes the client reconnect, and
    the reconnect goes to whichever worker accepts first, which is rarely the busiest.
    Only used with more than one worker. HTTP/1.1 only; the client sees a normal
    "Connection: close".
    """

    def __init__(self, app, max_requests):
        self.app = app
        self.max_requests = max_requests
        self.state = getattr(app, "state", None)
        self._counts = {}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("client"):
            return await self.app(scope, receive, send)
        key = (tuple(scope["client"]), tuple(scope.get("server") or ()))
        count = self._counts.pop(key, 0) + 1
        if count < self.max_requests:
            self._counts[key] = count  # re-inserted last: the dict stays oldest-first
            if len(self._counts) > 20000:  # connections that went away on their own
                for stale in list(self._counts)[:10000]:
                    del self._counts[stale]
            return await self.app(scope, receive, send)

        async def closing_send(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])
                           if k.lower() != b"connection"]
                headers.append((b"connection", b"close"))
                message = {**message, "headers": headers}
            await send(message)
        return await self.app(scope, receive, closing_send)


def _keepalive_requests():
    from .services import web_workers
    if not web_workers.several():
        return 0
    try:
        return max(0, int(os.environ.get("CWA_KEEPALIVE_REQUESTS", "20")))
    except ValueError:
        return 20


def create_asgi_app(flask_app=None):
    if flask_app is None:
        from .main import build_app
        flask_app = build_app()
        _release_sessions(flask_app)
        from . import web_server
        access_log = web_server.access_logger
    else:
        access_log = None
    in_flight = InFlight()
    shell = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    shell.state.in_flight = in_flight

    # async: answered on the event loop, even when every Flask thread is busy.
    @shell.get("/health/live")
    async def health_live():
        state = stuck_state(in_flight)
        if state:
            return JSONResponse({"status": "stuck", **state}, status_code=503,
                                headers={"Cache-Control": "no-store"})
        return PlainTextResponse("ok", headers={"Cache-Control": "no-store"})

    @shell.get("/health/status")
    async def health_status():
        return JSONResponse({"status": "ok", "pid": os.getpid(), **in_flight.snapshot()},
                            headers={"Cache-Control": "no-store"})

    wsgi_app = _logged(flask_app, access_log) if access_log else flask_app
    shell.mount("/", WSGIMiddleware(_tracked(wsgi_app, in_flight),
                                    workers=WEB_THREADS))
    limit = _keepalive_requests()
    return KeepAliveLimit(shell, limit) if limit else shell
