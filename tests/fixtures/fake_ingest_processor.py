#!/usr/bin/env python3
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Stands in for ingest_processor.py in the ingest worker tests.

Every call appends a line to $FAKE_INGEST_LOG. By file name:
  busy*   exits 2 the first $FAKE_BUSY_TIMES calls (default 1), then imports
  bad*    exits 1, leaves the file
  hang*   sleeps forever (safety timeout)
  slow*   waits while <file>.hold exists, then imports
  other   marks the batch dirty, deletes the file, exits 0
--post-batch-follow-up exits $FAKE_FOLLOWUP_EXIT (default 0).
--post-import <ids> [<uploader tags json>] logs the ids (and the tags).
"""

import os
import sys
import time


def main():
    arg = sys.argv[1]
    with open(os.environ["FAKE_INGEST_LOG"], "a") as f:
        f.write(f"{os.getpid()} {arg}\n")
    if arg == "--post-batch-follow-up":
        return int(os.environ.get("FAKE_FOLLOWUP_EXIT", "0"))
    if arg == "--post-import":
        with open(os.environ["FAKE_INGEST_LOG"], "a") as f:
            extra = f" tags={sys.argv[3]}" if len(sys.argv) > 3 else ""
            f.write(f"{os.getpid()} post-import {sys.argv[2]}{extra}\n")
        return 0
    name = os.path.basename(arg)
    if name.startswith("busy"):
        counter = arg + ".busycount"
        n = int(open(counter).read()) if os.path.exists(counter) else 0
        if n < int(os.environ.get("FAKE_BUSY_TIMES", "1")):
            with open(counter, "w") as f:
                f.write(str(n + 1))
            return 2
        os.remove(counter)
    if name.startswith("bad"):
        return 1
    if name.startswith("hang"):
        time.sleep(3600)
    if name.startswith("slow"):
        while os.path.exists(arg + ".hold"):
            time.sleep(0.05)
    with open(os.environ["CWA_INGEST_BATCH_DIRTY_FILE"], "a"):
        pass
    os.remove(arg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
