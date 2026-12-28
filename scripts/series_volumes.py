# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Keep the volumes of a series apart when an import goes through calibredb.

calibredb compares title, authors and language to tell whether a book is in the library already.
Volumes that share one title ("Saga" 1 and 2) then replace each other with automerge "overwrite",
and with "ignore" only the first one gets in. The batch path (cps/library) checks this itself.
"""

import os
import re
import sqlite3
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from cwa_paths import paths

READ_TIMEOUT = 120


def _title_key(title):
    words = re.findall(r"[^\W_]+", (title or "").casefold())
    return " ".join(words[1:] if len(words) > 1 and words[0] in ("the", "a", "an") else words)


def read_volume(path, env=None):
    """(title, series, number) as calibre reads them from the file; series is None without one."""
    with tempfile.TemporaryDirectory() as folder:
        opf = os.path.join(folder, "book.opf")
        subprocess.run([paths.calibre_bin("ebook-meta"), str(path), "--to-opf=" + opf], env=env, check=True,
                       timeout=READ_TIMEOUT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        root = ET.parse(opf).getroot()
    title = root.findtext(".//{http://purl.org/dc/elements/1.1/}title")
    metas = {m.get("name"): m.get("content") for m in root.iter() if m.tag.endswith("}meta") and m.get("name")}
    return title, metas.get("calibre:series"), metas.get("calibre:series_index")


def has_other_volume(metadata_db, title, series, number):
    """Whether the library has a book with this title and another number in the same series."""
    con = sqlite3.connect(metadata_db, timeout=30)
    try:
        rows = con.execute("SELECT b.title, b.series_index, s.name FROM books b JOIN books_series_link l ON l.book = b.id"
                           " JOIN series s ON s.id = l.series").fetchall()
    finally:
        con.close()
    return any(name.casefold() == series.strip().casefold() and float(index) != float(number)
               and _title_key(other) == _title_key(title) for other, index, name in rows)


def automerge_for(automerge, metadata_db, path, volume=None, env=None):
    """The automerge mode to import a file with: "new_record" when merging could hit another volume.
    volume: its (title, series, number) when known, else they are read from the file."""
    if automerge == "new_record":
        return automerge
    try:
        title, series, number = volume or read_volume(path, env)
        if series and number not in (None, "") and has_other_volume(metadata_db, title, series, number):
            print(f"[ingest-processor] {title} {number} is another volume of {series} in the library; "
                  "adding it as a book of its own", flush=True)
            return "new_record"
    except Exception as e:  # noqa: BLE001 - then calibre's own comparison decides, as before
        print(f"[ingest-processor] WARN: Could not compare series numbers for {os.path.basename(str(path))}: {e}", flush=True)
    return automerge
