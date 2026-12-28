# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Counts pages in book files with calibre 9's own page counter.

Runs under calibre's Python (``calibre-debug -e page_count_helper.py``), so it must not
import cps. cps.library.page_counter starts it and talks to it with one JSON object per
line on stdin/stdout:

    -> {"ready": true, "algorithm": 4, "formats": ["PDF", "CBZ", ..., "EPUB", "AZW3", ...]}
    <- {"id": 1, "path": "/library/A/B (1)/B - A.epub"}
    -> {"id": 1, "pages": 312}
    -> {"id": 1, "error": "...", "drm": false}

It never opens the library. calibre counts pages in a thread of whatever process has
the library open, and in CWA those processes are short-lived calibredb runs or a helper
that is stopped when idle: the thread is killed mid-count and the book is stored as
failed (-2), never to be retried. Counting here, in a process that lives for the whole
run, and writing the results from CWA avoids that.
"""

import json
import sys
import traceback


def _send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _format_order():
    """calibre's own preference: page-exact formats first, then its input format order."""
    from calibre.customize.ui import all_input_formats
    from calibre.utils.config import prefs

    countable = {f.upper() for f in all_input_formats()}
    order = {fmt.upper(): i for i, fmt in enumerate(prefs["input_format_order"])}
    for i, fmt in enumerate(("PDF", "CBZ", "CBR", "CB7", "TXT", "TEXT", "MD", "TEXTTILE", "MARKDOWN", "EPUB")):
        order[fmt] = -1000 + i
    return sorted(countable, key=lambda f: (order.get(f, len(order)), f))


def main():
    from calibre.library.page_count import Server, timeout_for_file

    with Server() as server:
        _send({"ready": True, "algorithm": Server.ALGORITHM, "formats": _format_order()})
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except ValueError:
                continue
            if req.get("op") == "quit":
                break
            rid, path = req.get("id"), req.get("path") or ""
            try:
                result = server.count_pages(path, timeout=timeout_for_file(path))
            except Exception as e:
                _send({"id": rid, "error": f"{type(e).__name__}: {e}", "drm": False})
                continue
            if isinstance(result, int):
                _send({"id": rid, "pages": result})
            else:
                msg, tb = result
                _send({"id": rid, "error": str(msg)[:500], "drm": "calibre.ebooks.DRMError:" in (tb or "")})


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        sys.exit(1)
