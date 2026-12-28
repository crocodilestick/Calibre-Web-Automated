# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The move under way, kept in the config folder until the administrator is done with it.

* source.json  what the dump held (model.Source). The dump itself is deleted as soon as it is
               read: it holds passwords in plain text that the move doesn't need.
* state.json   {"phase", "app", ...}: ready, queued, running, done or failed

Any web worker may be asked about it, so everything is in these files.
"""

import contextlib
import dataclasses
import fcntl
import json
import os
import shutil
import time
from datetime import datetime

from .. import paths as cwa_paths
from . import model

READY, QUEUED, RUNNING, DONE, FAILED = "ready", "queued", "running", "done", "failed"

_LISTS = {"libraries": model.Library, "books": model.Book, "users": model.User, "shelves": model.Shelf,
          "magic_shelves": model.MagicShelf, "statuses": model.ReadStatus, "places": model.Place,
          "highlights": model.Highlight, "reviews": model.Review, "bookmarks": model.Bookmark,
          "sessions": model.Session,
          "left_out": model.LeftOut}
_TIMES = ("added", "finished", "changed", "created", "started", "ended")


def folder():
    path = cwa_paths.config_path(".cwa_move")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _path(name):
    return os.path.join(folder(), name)


def _write(name, data):
    path = _path(name)
    fd = os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, default=datetime.isoformat)
    os.replace(path + ".new", path)


def _read(name):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_source(source):
    _write("source.json", dataclasses.asdict(source))


def _item(kind, row):
    for name in _TIMES:
        if row.get(name):
            row[name] = datetime.fromisoformat(row[name])
    if kind is model.Book:
        row["files"] = [model.BookFile(**f) for f in row["files"]]
    return kind(**row)


def load_source():
    data = _read("source.json")
    if data is None:
        return None
    for name, kind in _LISTS.items():
        data[name] = [_item(kind, row) for row in data.get(name, ())]
    return model.Source(**data)


def state():
    return _read("state.json")


def save_state(**changes):
    data = {**(state() or {}), **changes}
    _write("state.json", data)
    return data


def forget_source():
    """Once everything is in, the accounts' password hashes have no business here."""
    with contextlib.suppress(FileNotFoundError):
        os.remove(_path("source.json"))


def discard():
    shutil.rmtree(folder(), ignore_errors=True)


@contextlib.contextmanager
def only_one(patience=0.0):
    """Holds the move for as long as it runs. Yields False when another process has it, after
    trying for ``patience`` seconds: is_held() takes the lock too, for a moment."""
    give_up = time.monotonic() + patience
    with open(_path("lock"), "a", encoding="ascii") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= give_up:
                    yield False
                    return
                time.sleep(0.05)
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def is_held():
    with only_one() as free:
        return not free
