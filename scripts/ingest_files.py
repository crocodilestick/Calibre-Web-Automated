# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Small file helpers both import paths share. Standard library only."""

import filecmp
import os
import re
import shutil
import uuid
from typing import Optional

# "new_<user id>_<UTC time>_<original name>": what a web upload is called in the ingest
# folder (cps/editbooks.queue_new_book_upload).
_UPLOAD = re.compile(r"new_\d+_\d{8}_\d{6}_\d{6}_(?=.)", re.S)


def book_name(path: str) -> str:
    """The file's name as its owner knows it: a web upload without the prefix that keeps it
    apart in the ingest folder. A book with no title of its own is named after its file."""
    name = os.path.basename(path)
    clean = _UPLOAD.sub("", name, count=1)
    return clean if clean.strip(". ") and not clean.startswith(".") else name


def named_copy(path: str, folder: str) -> str:
    """``path`` under its book_name(): itself when it already has that name, else a link to it
    in ``folder`` (a copy where links don't work)."""
    name = book_name(path)
    if name == os.path.basename(path):
        return path
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, name)
    if os.path.lexists(target):
        os.remove(target)
    try:
        os.symlink(os.path.abspath(path), target)
    except OSError:
        shutil.copy2(path, target)
    return target


def keep_copy(source: str, folder: str, name: Optional[str] = None) -> str:
    """Copy ``source`` into ``folder`` and return the copy's path. Another book's file of the
    same name is left alone ("book (2).epub"), and a copy that fails halfway (disk full) leaves
    nothing behind. Raises OSError when no complete copy could be made."""
    os.makedirs(folder, exist_ok=True)
    name = name or os.path.basename(source)
    stem, ext = os.path.splitext(name)
    target, n = os.path.join(folder, name), 1
    while os.path.lexists(target):
        # filecmp remembers answers by size and time, which another book of this name can share
        filecmp.clear_cache()
        if os.path.isfile(target) and filecmp.cmp(source, target, shallow=False):
            os.utime(target, None)
            return target
        n += 1
        target = os.path.join(folder, f"{stem} ({n}){ext}")
    temp = os.path.join(folder, f".{uuid.uuid4().hex}.tmp")
    try:
        shutil.copyfile(source, temp)
        os.replace(temp, target)
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise
    return target
