# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
"""Files the web app's reader can't open as they are, repacked as ones it can.

* comics in RAR, TAR and 7-Zip archives become a CBZ (``comic_to_cbz``);
* plain text becomes an FB2 (``text_to_fb2``), so highlights, search and text settings
  work as in any other book.
"""

import os
import re
import tarfile
import tempfile
import zipfile
from statistics import median
from xml.sax.saxutils import escape

import chardet

from . import config, logger

log = logger.create()

_IMAGES = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".jxl", ".avif"}


class CantRepack(Exception):
    """The archive can't be opened; the message is for the reader."""


def _natural(name):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def _extract(path, target):
    # By content: many .cbr files are really ZIPs.
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            archive.extractall(target)
        return
    if tarfile.is_tarfile(path):
        with tarfile.open(path) as archive:
            archive.extractall(target, filter="data")
        return
    import py7zr
    if py7zr.is_7zfile(path):
        with py7zr.SevenZipFile(path) as archive:
            archive.extractall(target)
        return
    import rarfile
    if not rarfile.is_rarfile(path):
        raise CantRepack("This file is not a comic archive")
    from .helper import set_rarfile_tool
    set_rarfile_tool(rarfile, config.config_rarfile_location)
    try:
        with rarfile.RarFile(path) as archive:
            archive.extractall(target)
    except rarfile.RarCannotExec as exc:
        raise CantRepack("This server has no unrar or unar, which RAR comics need") from exc


def comic_to_cbz(path):
    """An open temporary CBZ file with the comic's pages in reading order."""
    with tempfile.TemporaryDirectory(prefix="cwa-comic-") as folder:
        try:
            _extract(path, folder)
        except CantRepack:
            raise
        except Exception as exc:  # each archive library has errors of its own
            log.warning("Reader: can't unpack %s: %s", path, exc)
            raise CantRepack("This comic archive is damaged and can't be unpacked") from exc
        pages = []
        for parent, __, names in os.walk(folder):
            for name in names:
                full = os.path.join(parent, name)
                if (os.path.splitext(name)[1].lower() in _IMAGES and not name.startswith(".")
                        and os.path.isfile(full) and not os.path.islink(full)):
                    pages.append(full)
        if not pages:
            raise CantRepack("There are no pictures in this comic archive")
        pages.sort(key=lambda page: _natural(os.path.relpath(page, folder)))
        out = tempfile.TemporaryFile(prefix="cwa-comic-", suffix=".cbz")
        # Pictures are compressed already.
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, strict_timestamps=False) as archive:
            for number, page in enumerate(pages, 1):
                archive.write(page, "{:05d}{}".format(number, os.path.splitext(page)[1].lower()))
        out.seek(0)
        return out


def decode_text(data):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        encoding = chardet.detect(data[:200_000]).get("encoding") or "cp1252"
        try:
            return data.decode(encoding, "replace")
        except LookupError:
            return data.decode("cp1252", "replace")


_CHAPTER = re.compile(
    r"(chapter|part|book|prologue|epilogue|introduction|preface|kapitel|teil|chapitre|partie|cap[ií]tulo|"
    r"parte|capitolo|hoofdstuk|rozdzia[łl]|kapitola|глава|часть|пролог|эпилог)\b.{0,70}", re.I)
_SECTION_CHARS = 60_000


def _paragraphs(text):
    """Paragraphs as lists of lines. Lines wrapped at a fixed width are joined again."""
    lines = [line.rstrip() for line in text.split("\n")]
    full = [len(line) for line in lines if line.strip()]
    blank = len(lines) - len(full)
    if not full:
        return
    # A text wrapped by hand has lines of much the same length and blank lines between paragraphs.
    wrapped = blank >= len(full) / 40 and 45 <= median(full) <= 90 and max(full) <= 140
    if not wrapped:
        for line in lines:
            if line.strip():
                yield [line.strip()]
        return
    width = median(full)
    block = []
    for line in lines + [""]:
        if line.strip():
            block.append(line)
            continue
        if not block:
            continue
        out = [block[0].strip()]
        for before, this in zip(block, block[1:]):
            if len(before) >= width * 0.7:
                out[-1] += " " + this.strip()
            else:  # verse, an address, a list
                out.append(this.strip())
        yield out
        block = []


def text_to_fb2(data, title, language=""):
    """The bytes of an FB2 with the text's paragraphs, split at chapter headings."""
    text = decode_text(data).replace("\r\n", "\n").replace("\r", "\n")
    # Characters XML can't hold.
    text = re.sub("[^\t\n\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)
    sections = []
    body, heading, size = [], None, 0

    def close():
        if body or heading:
            head = "<title><p>{}</p></title>".format(escape(heading)) if heading else ""
            sections.append("<section>{}{}</section>".format(head, "".join(body) or "<p/>"))

    for paragraph in _paragraphs(text):
        if len(paragraph) == 1 and _CHAPTER.fullmatch(paragraph[0]):
            close()
            body, heading, size = [], paragraph[0], 0
            continue
        if size > _SECTION_CHARS:
            close()
            body, heading, size = [], None, 0
        for line in paragraph:
            body.append("<p>{}</p>".format(escape(line)))
            size += len(line)
    close()
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0"><description><title-info>'
            "<book-title>{}</book-title><lang>{}</lang></title-info></description><body>{}</body></FictionBook>"
            .format(escape(title), escape(language), "".join(sections) or "<section><p/></section>")).encode("utf-8")
