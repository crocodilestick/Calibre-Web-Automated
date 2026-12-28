# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Rebuilds a library's metadata.db from the metadata.opf files, in a folder of its own.

Runs under calibre's Python (``calibre-debug -e restore_helper.py <books folder> <folder>``),
so it must not import cps. It is ``calibredb restore_database`` except for where the result
goes. calibredb swaps the new file into the library, but every web worker has the old one
open in WAL mode, and the leftover metadata.db-wal is then read as part of the new file: the
old pages came back and the library could end up empty. calibredb also fails when
CALIBRE_OVERRIDE_DATABASE_PATH is set (a split library), so the caller leaves that out.
"""

import os
import sys


def main(argv):
    from calibre.db.restore import Restore

    books_dir, out_dir = argv[1], argv[2]

    class RestoreElsewhere(Restore):
        def replace_db(self):
            self.src_library_path = out_dir
            super().replace_db()

    total = [0]

    def progress(what, count):
        if what is None:
            total[0] = count
        else:
            print(f"{what} ... {count}/{total[0]}", flush=True)

    restore = RestoreElsewhere(books_dir, progress_callback=progress)
    restore.start()
    restore.join()
    if restore.errors_occurred:
        print(restore.report, flush=True)
    if restore.tb:
        sys.stderr.write(str(restore.tb) + "\n")
        return 1
    return 0 if os.path.isfile(os.path.join(out_dir, "metadata.db")) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
