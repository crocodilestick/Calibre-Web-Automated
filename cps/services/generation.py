# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Change counters shared by every web worker process.

With several gunicorn workers, a library reconnect or a settings save happens in the one
worker that served the request; the others would keep their old engine or settings until
restarted. Each such change bumps a counter in a small file under the state dir. Every
worker compares the counters at the start of a request (one stat call each) and catches
up when one moved. With a single worker this costs a stat and never fires.

Standard library only.
"""

import fcntl
import os
import tempfile
import threading

LIBRARY = "library"   # bumped by every calibre DB reconnect
CONFIG = "config"     # bumped by every settings save

_lock = threading.Lock()
_seen = {}            # name -> counter value this process has caught up with
_cache = {}           # name -> ((ino, mtime_ns, size), value)


def shared_dir():
    """The folder every web worker uses for its shared counters and lock files.

    The state dir is created when missing: deciding on whether it exists yet would send
    a worker that boots before it is made to the temp dir and the next one to the state
    dir, and their locks would never meet."""
    try:
        from .. import paths
        base = paths.state_dir()
        os.makedirs(base, exist_ok=True)
    except Exception:
        base = None
    if not base or not os.path.isdir(base) or not os.access(base, os.W_OK):
        base = tempfile.gettempdir()
    return base




def path(name):
    return os.path.join(shared_dir(), f".cwa-{name}-generation")


def current(name):
    """The shared counter's value (0 when it was never bumped)."""
    p = path(name)
    try:
        st = os.stat(p)
    except FileNotFoundError:
        return 0
    key = (st.st_ino, st.st_mtime_ns, st.st_size)
    cached = _cache.get(name)
    if cached and cached[0] == key:
        return cached[1]
    try:
        with open(p, "r", encoding="ascii") as fh:
            value = int(fh.read().strip() or 0)
    except (OSError, ValueError):
        return cached[1] if cached else 0
    _cache[name] = (key, value)
    return value


def bump(name):
    """Count one change and mark this process as up to date with it."""
    p = path(name)
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o666)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        raw = os.read(fd, 64).decode("ascii", "ignore").strip()
        value = (int(raw) if raw.isdigit() else 0) + 1
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, str(value).encode("ascii"))
    finally:
        os.close(fd)  # closing drops the flock
    with _lock:
        _seen[name] = value
    return value


def mark_seen(name, value=None):
    with _lock:
        _seen[name] = current(name) if value is None else value


def behind(name):
    """The newer counter value when another process changed name since we last caught
    up, else None."""
    value = current(name)
    with _lock:
        seen = _seen.setdefault(name, value)
    return value if value != seen else None
