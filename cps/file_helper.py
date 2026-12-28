# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from tempfile import gettempdir
import os
import shutil
import time
import zipfile
import mimetypes
from io import BytesIO

from . import logger

log = logger.create()

try:
    import magic
    error = None
except ImportError as e:
    error = "Cannot import python-magic, checking uploaded file metadata will not work: {}".format(e)


def get_mimetype(ext):
    # overwrite some mimetypes for proper file detection
    mimes = {".cbz": "application/zip",
             ".cbr": "application/x-rar",
             ".cbt": "application/x-tar",
             ".kfx": "application/octet-stream",
             ".kfx-zip": "application/zip",
             }
    return mimes.get(ext, mimetypes.types_map[ext])


def get_temp_dir():
    tmp_dir = os.path.join(gettempdir(), 'calibre_web')
    if not os.path.isdir(tmp_dir):
        os.mkdir(tmp_dir)
    return tmp_dir


def del_temp_dir(older_than=6 * 3600):
    """Empty the temp folder, except for what is newer than `older_than` seconds: this also runs
    when one web worker of several starts, and another one may be converting a book in there."""
    tmp_dir = os.path.join(gettempdir(), 'calibre_web')
    oldest = time.time() - older_than
    with os.scandir(tmp_dir) as entries:
        for entry in entries:
            if entry.stat(follow_symlinks=False).st_mtime > oldest:
                continue
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.remove(entry.path)


# What libmagic calls a file, where that differs from the type CWA serves it as. A match on part
# of the name counts, so "text/" stands for every kind of text.
_ZIP = ("application/zip", "application/octet-stream")
_RAR = ("application/vnd.rar", "application/x-rar")
_MOBI = ("application/x-mobipocket-ebook", "application/vnd.amazon.mobi8-ebook")
_OGG = ("audio/ogg", "application/ogg", "video/ogg")
_MP4 = ("audio/mp4", "audio/x-m4a", "video/mp4", "video/x-m4v")
_PLAIN = ("text/", "application/octet-stream")
_DETECTED_TYPES = {
    "cbr": _RAR,
    "doc": ("application/msword", "application/x-ole-storage", "application/CDFV2"),
    "docx": ("application/vnd.openxmlformats-officedocument", *_ZIP),
    "docm": ("application/vnd.openxmlformats-officedocument", "application/vnd.ms-word", *_ZIP),
    "odt": ("application/vnd.oasis.opendocument.text", *_ZIP),
    "cbc": _ZIP, "fbz": _ZIP, "htmlz": _ZIP, "pmlz": _ZIP, "txtz": _ZIP,
    "azw": _MOBI, "azw3": _MOBI, "azw4": _MOBI, "prc": _MOBI,
    "chm": ("application/vnd.ms-htmlhelp", "application/octet-stream"),
    "pdb": ("application/vnd.palm", "application/octet-stream"),
    "lrf": ("application/octet-stream",), "rb": ("application/octet-stream",),
    "snb": ("application/octet-stream",), "tcr": ("application/octet-stream",),
    "flac": ("audio/flac", "audio/x-flac"),
    "m4a": _MP4, "m4b": _MP4, "mp4": _MP4,
    "mp3": ("audio/mpeg", "application/octet-stream"),
    "ogg": _OGG, "opus": _OGG,
    "wav": ("audio/x-wav", "audio/wav", "audio/vnd.wave"),
    "txt": _PLAIN, "text": _PLAIN, "md": _PLAIN, "markdown": _PLAIN, "textile": _PLAIN, "pml": _PLAIN,
    "htm": ("text/",), "html": ("text/",), "shtm": ("text/",), "shtml": ("text/",),
    "xhtm": ("text/", "application/xhtml+xml"), "xhtml": ("text/", "application/xhtml+xml"),
    "fb2": ("text/xml", "application/xml", "application/x-fictionbook"),
    "acsm": ("text/xml", "application/xml"),
}


def validate_mime_type(file_buffer, allowed_extensions):
    if error:
        log.error(error)
        return False
    mime = magic.Magic(mime=True)
    allowed_mimetypes = list()
    for x in allowed_extensions:
        allowed_mimetypes.extend(_DETECTED_TYPES.get(x, ()))
        try:
            allowed_mimetypes.append(get_mimetype("." + x))
        except KeyError:
            if x not in _DETECTED_TYPES:
                log.error("Unknown mimetype for extension: {}".format(x))
    tmp_mime_type = mime.from_buffer(file_buffer.read())
    file_buffer.seek(0)
    if any(mime_type in tmp_mime_type for mime_type in allowed_mimetypes):
        return True
    # Some epubs show up as zip mimetypes
    elif "zip" in tmp_mime_type:
        try:
            with zipfile.ZipFile(BytesIO(file_buffer.read()), 'r') as epub:
                file_buffer.seek(0)
                if "mimetype" in epub.namelist():
                    return True
                # A zipped FB2 (.fbz / .fb2.zip, #59)
                if "fbz" in allowed_extensions and any(n.lower().endswith(".fb2") for n in epub.namelist()):
                    return True
        except:
            file_buffer.seek(0)
    log.error("Mimetype '{}' not found in allowed types".format(tmp_mime_type))
    return False
