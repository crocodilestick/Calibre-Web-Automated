# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Writes metadata into many book files with one start of calibre.

Runs under calibre's Python (``calibre-debug -e file_update_helper.py``), so it must not
import cps. scripts/cwa_file_updater.py starts it and talks to it with one JSON object per
line on stdin/stdout:

    {"op": "opfs", "library": "/path/to/library", "ids": [1, 2], "dir": "/tmp/x"}
    {"op": "polish", "args": ["-o", "/tmp/x/1.opf", "-U", "book.epub", "copy.epub"]}
    {"op": "quit"}

Every request gets one reply line. "opfs" opens the library, writes <dir>/<id>.opf as
``calibredb export`` would, and closes it again; the caller holds the library lock for it.
"polish" is ``ebook-polish`` with those arguments.
"""

import contextlib
import io
import json
import os
import sys
import traceback


def write_opfs(library_dir, ids, folder):
    import calibre.db.cache as cache_module
    # calibre 9 counts pages in a background thread that writes to the library
    if hasattr(cache_module, "MaintainPageCounts"):
        class NoPageCounts:
            failure_log_path = ""

            def __init__(self, db):
                pass

            def start(self):
                pass

            def queue_scan(self, book_id=0):
                pass

            def shutdown(self):
                pass

            def wait_for_worker_shutdown(self, timeout=None):
                pass
        cache_module.MaintainPageCounts = NoPageCounts
    from calibre.ebooks.metadata.opf2 import metadata_to_opf
    from calibre.library import db
    from calibre.utils.date import as_local_time

    cache = db(library_dir).new_api
    written = []
    try:
        known = cache.all_book_ids()
        for book_id in ids:
            if book_id not in known:
                continue
            mi = cache.get_metadata(book_id)
            # What calibredb export does before it writes the OPF
            if mi.pubdate:
                mi.pubdate = as_local_time(mi.pubdate)
            if mi.timestamp:
                mi.timestamp = as_local_time(mi.timestamp)
            mi.cover = "cover.jpg" if cache.field_for("cover", book_id) else None
            with open(os.path.join(folder, f"{book_id}.opf"), "wb") as f:
                f.write(metadata_to_opf(mi))
            written.append(book_id)
    finally:
        cache.close()
    return {"written": written}


def polish(args):
    from calibre.ebooks.oeb.polish.main import main as polish_main
    printed = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        try:
            code = polish_main(list(args)) or 0
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else int(bool(exc.code))
        except Exception:
            code = 1
            traceback.print_exc()
    return {"code": code, "output": printed.getvalue()[-4000:]}


def main():
    out = sys.stdout
    sys.stdout = sys.stderr   # calibre prints; keep the replies clean

    def reply(message):
        out.write(json.dumps(message) + "\n")
        out.flush()

    reply({"ready": True})
    for line in sys.stdin:
        request = json.loads(line)
        try:
            if request["op"] == "opfs":
                reply(write_opfs(request["library"], request["ids"], request["dir"]))
            elif request["op"] == "polish":
                reply(polish(request["args"]))
            else:
                break
        except Exception as exc:
            traceback.print_exc()
            reply({"error": f"{type(exc).__name__}: {exc}"})


if __name__ == "__main__":
    main()
