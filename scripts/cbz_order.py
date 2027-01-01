# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Keep foldered CBZ pages in reading order through ebook-convert.

calibre orders comic pages by file name, so a CBZ laid out as
``Chapter 1/Page01.png``, ``Chapter 2/Page01.png`` converts interleaved
(Ch1P1, Ch2P1, Ch1P2, ...). Repacking the pages under sequential names,
in natural full-path order, makes the converted book follow the folders.
Flat CBZs are left alone.
"""

import re
import zipfile
from pathlib import Path

IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.avif', '.jxl'}


def _natural_key(name):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r'(\d+)', name)]


def _pages(names):
    return sorted(
        (name for name in names
         if not name.endswith('/')
         and '__MACOSX' not in Path(name).parts
         and Path(name).suffix.lower() in IMAGE_EXTENSIONS),
        key=_natural_key)


def needs_repack(names):
    pages = _pages(names)
    basenames = [Path(name).name.lower() for name in pages]
    return any('/' in name for name in pages) or len(set(basenames)) != len(basenames)


def repack_cbz(source, target):
    """Write `source` to `target` with pages renamed in reading order.

    Returns True when a repacked file was written, False when the archive
    is already flat (caller should convert the original). Non-page entries
    such as ComicInfo.xml keep their names.
    """
    with zipfile.ZipFile(source) as archive:
        names = archive.namelist()
        if not needs_repack(names):
            return False
        pages = _pages(names)
        renamed = {name: f'{index:05d}{Path(name).suffix.lower()}'
                   for index, name in enumerate(pages, start=1)}
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as out:
            for name in names:
                if name.endswith('/') or '__MACOSX' in Path(name).parts:
                    continue
                out.writestr(renamed.get(name, name), archive.read(name))
    return True
