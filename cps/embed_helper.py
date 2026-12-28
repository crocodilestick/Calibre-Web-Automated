# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import shutil
import tempfile
from uuid import uuid4

from .file_helper import get_temp_dir
from .library.writer import CalibredbWriter, WriterError
from . import logger, config
from . import paths as cwa_paths
from .constants import SUPPORTED_CALIBRE_BINARIES
from .utils.epub_layout_meta import read_layout_metas, restore_layout_metas

log = logger.create()


# A reader waits this long for its turn with calibredb, then gets the stored file.
EXPORT_LOCK_WAIT = 60
EXPORT_TIMEOUT = 120


def do_calibre_export(book_id, book_format):
    """(folder, file name without extension) of a copy of the book with its metadata written
    in, or (None, None) when calibre could not make one.

    The folder holds this copy alone; delete it when done. calibredb refuses to start while
    another one runs, so it waits for its turn with every other user of the library."""
    folder = None
    try:
        calibredb_binarypath = get_calibre_binarypath("calibredb")
        if not calibredb_binarypath:
            return None, None
        my_env = os.environ.copy()
        if config.config_calibre_split:
            my_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = os.path.join(config.config_calibre_dir, "metadata.db")
        folder = tempfile.mkdtemp(prefix="export-", dir=get_temp_dir())
        writer = CalibredbWriter(config.get_book_path(), calibredb=calibredb_binarypath, env=my_env,
                                 lock_wait=EXPORT_LOCK_WAIT)
        writer.export_format(book_id, book_format, folder, str(uuid4()), timeout=EXPORT_TIMEOUT)
        # calibredb puts the file in the folder itself or in one named after the template.
        for parent, __, names in os.walk(folder):
            for name in names:
                if name.lower().endswith('.' + book_format.lower()):
                    path = os.path.join(folder, name)
                    if parent != folder:
                        os.rename(os.path.join(parent, name), path)
                        shutil.rmtree(parent, ignore_errors=True)
                    _keep_layout_meta(book_id, book_format, path)
                    return folder, os.path.splitext(name)[0]
        log.warning("calibredb exported no %s file for book %s", book_format, book_id)
    except WriterError as ex:
        log.error("Metadata embedder encountered an error: %s %s", ex, (ex.output or "").strip()[-500:])
    except OSError as ex:
        log.error_or_exception(ex)
    if folder:
        shutil.rmtree(folder, ignore_errors=True)
    return None, None


def _keep_layout_meta(book_id, book_format, exported_path):
    """Put back fixed-layout metadata the export dropped (#1537)."""
    if str(book_format).lower() not in ("epub", "kepub"):
        return
    try:
        from . import calibre_db
        book = calibre_db.get_book(book_id)
        data = next((d for d in book.data if d.format.lower() == str(book_format).lower()), None) if book else None
        if not data:
            return
        source = os.path.join(config.get_book_path(), book.path, data.name + "." + str(book_format).lower())
        if restore_layout_metas(exported_path, read_layout_metas(source)):
            log.debug("Restored fixed-layout metadata in the export of book %s", book_id)
    except Exception as ex:  # never fail a download over this
        log.debug("Could not check fixed-layout metadata for book %s: %s", book_id, ex)


def get_calibre_binarypath(binary):
    """Path of a calibre tool, detected where calibre is (cps/paths.py); "" when it is nowhere."""
    name = SUPPORTED_CALIBRE_BINARIES.get(binary) or binary + (".exe" if os.name == "nt" else "")
    found = cwa_paths.find_calibre_tool(name, config._legacy_tool("config_binariesdir"))
    if not found:
        log.error("calibre's %s was not found (PATH, %s)", name,
                  ", ".join(cwa_paths._calibre_known_dirs()))
    return found
