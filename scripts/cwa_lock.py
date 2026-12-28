# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Single-instance locks for the automation scripts.

The scripts used to mark "running" by creating /tmp/<name>.lock and deleting
it in an atexit hook. A process killed with SIGKILL (or an OOM kill, or a
crashed worker) never runs atexit, so the file stayed and every later run
reported "already running" until someone removed it by hand.

These locks use flock(2) on the same file instead. The kernel drops the lock
when its holder dies, so a leftover file means nothing. The file itself is
never deleted: unlinking a lock file lets two processes lock two different
inodes under one name.
"""

import fcntl
import os
import tempfile

_held = {}


def lock_path(name: str) -> str:
    return os.path.join(tempfile.gettempdir(), f"{name}.lock")


def acquire(name: str) -> bool:
    """Take the lock called name for the life of this process.

    Returns False at once if another live process holds it. Taking a lock
    this process already holds returns True.
    """
    if name in _held:
        return True
    fd = os.open(lock_path(name), os.O_RDWR | os.O_CREAT, 0o666)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    _held[name] = fd
    return True


def release(name: str) -> None:
    fd = _held.pop(name, None)
    if fd is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def is_held(name: str) -> bool:
    """True if some live process holds the lock (this one included)."""
    if name in _held:
        return True
    try:
        fd = os.open(lock_path(name), os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        os.close(fd)   # closing drops the probe lock if we got it
    return False
