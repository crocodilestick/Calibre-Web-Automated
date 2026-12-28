# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Finds the other app's files on this server.

The dump names each file as that app saw it (/books/Ann/Plain.epub). Here its folders are
somewhere below one folder the administrator names, usually /cwa-move with a subfolder for the
books and one for the covers. Nothing in it is ever changed.
"""

import glob
import os
import re
import unicodedata

from ..constants import EXTENSIONS_AUDIO
from ..progress_syncing.checksums import calculate_koreader_partial_md5

_AUDIO = {e.lower() for e in EXTENSIONS_AUDIO} | {"m4b"}


def _in_order(name):
    """Track 2 before track 10."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", name.casefold())]


class Files:
    def __init__(self, folder):
        self.folder = os.path.realpath(folder)
        try:
            with os.scandir(self.folder) as entries:
                below = sorted(e.path for e in entries if e.is_dir())
        except OSError:
            below = []
        self.roots = [self.folder, *below]
        self._names = [self._listed(root) for root in self.roots]

    @staticmethod
    def _plain(name):
        return unicodedata.normalize("NFC", name).casefold()

    @classmethod
    def _listed(cls, root):
        try:
            return {cls._plain(name) for name in os.listdir(root)}
        except OSError:
            return set()

    def _parts(self, path):
        parts = [p for p in re.split(r"[/\\]", path or "") if p not in ("", ".")]
        return [] if ".." in parts else parts

    def find(self, file):
        """Where a model.BookFile is here (a file, or the folder of an audiobook), or None.

        The most of its path that is here wins. Two of the other app's libraries can hold the
        same path below their own folders: then the contents tell which one it is."""
        parts = self._parts(file.path)
        for skip in range(len(parts)):
            found = [path for root, names in zip(self.roots, self._names) if self._plain(parts[skip]) in names
                     for path in [self._at(root, parts[skip:])] if path]
            bare = skip == len(parts) - 1   # a file name alone says little: the contents must be right
            if len(found) == 1 and not bare:
                return found[0]
            path = next((p for p in found if self._has(file, p)), None)
            if path or (found and not bare):
                return path or found[0]
        return None

    @staticmethod
    def _at(root, parts):
        path = os.path.join(root, *parts)
        return next((p for p in dict.fromkeys((path, unicodedata.normalize("NFC", path), unicodedata.normalize("NFD", path)))
                     if os.path.exists(p)), None)

    @staticmethod
    def _has(file, path):
        """Whether the file has the contents the other app knew, as far as that can be told."""
        return not file.checksums or not os.path.isfile(path) or calculate_koreader_partial_md5(path) in file.checksums

    def content(self, file):
        """(the file to import, how many more belong to it): an audiobook can be a folder of
        files, and calibre keeps one file for each format of a book."""
        path = self.find(file)
        if path is None or os.path.isfile(path):
            return path, 0
        try:
            tracks = sorted((n for n in os.listdir(path) if n.rsplit(".", 1)[-1].lower() in _AUDIO
                             and not n.startswith(".")), key=_in_order)
        except OSError:
            tracks = []
        return (os.path.join(path, tracks[0]), len(tracks) - 1) if tracks else (None, 0)

    @staticmethod
    def kepub(path):
        """The KEPUB beside this EPUB, as calibre keeps one. Neither app has it in its database."""
        stem, dot = os.path.splitext(path)
        beside = stem + ".kepub"
        return beside if dot.lower() == ".epub" and os.path.isfile(beside) else None

    def cover(self, book):
        """The cover picture the other app kept for this book, or None."""
        parts = self._parts(book.cover)
        if not parts:
            return None
        for root in self.roots:
            path = os.path.join(root, *parts)
            if path.endswith(".*"):
                found = sorted(glob.glob(glob.escape(path[:-1]) + "*"))
                if found:
                    return found[0]
            elif os.path.isfile(path):
                return path
        return None


def format_of(file, path):
    return (os.path.splitext(path)[1].lstrip(".") or file.fmt).upper()
