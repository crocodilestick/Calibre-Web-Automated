# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Gives the scripts ``cps/library/writer.py`` without importing the ``cps`` package.

Every script that changes metadata.db goes through the library writer, so they all
take the same per-library lock as the web app and the job worker; two calibredb
processes on one library fail with "Another calibre program is running".

    from cwa_writer import library_writer, WriterError
    writer = library_writer(library_dir, env)
    writer.add_format(book_id, path)
"""

import importlib.util
import os
import sys

_NAME = "cwa_library_writer"  # the name scripts/cwa_ingest_batch.py loads it under

writer = sys.modules.get("cps.library.writer") or sys.modules.get(_NAME)
if writer is None:
    _file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "cps", "library", "writer.py")
    _spec = importlib.util.spec_from_file_location(_NAME, _file)
    writer = importlib.util.module_from_spec(_spec)
    sys.modules[_NAME] = writer
    _spec.loader.exec_module(writer)

WriterError = writer.WriterError
AddResult = writer.AddResult


def library_writer(library_dir, env=None):
    """A calibredb writer for one-shot scripts. Never the long-lived calibre helper
    (CWA_LIBRARY_WRITER=cache): starting it costs seconds and a script exits soon after."""
    return writer.get_writer(library_dir, kind="calibredb", env=env)
