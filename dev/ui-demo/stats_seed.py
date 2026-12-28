# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Sample stats for the demo: 90 days of user activity and CWA service history.

server.py calls seed_stats() on start; it does nothing once cwa.db has activity rows.
Run it alone with `python dev/ui-demo/stats_seed.py <cwa.db> <metadata.db>` to refill.
Seeded with a fixed number so every demo shows the same month.
"""

import json
import random
import sqlite3
import sys
from datetime import datetime, timedelta

USERS = [(1, "admin", 1.0), (3, "reader", 0.65), (4, "editor", 0.4), (2, "Guest", 0.12)]
# events per active day for an average user
EVENTS = {"LOGIN": 1.2, "DOWNLOAD": 0.9, "READ": 1.8, "EMAIL": 0.25, "SEARCH": 1.3,
          "KOBO_SYNC": 3.5, "OPDS_ACCESS": 1.6}
FORMATS = [("EPUB", 6), ("KEPUB", 3), ("PDF", 1), ("AZW3", 1)]
SOURCES = [("search", 4), ("book_page", 3), ("magic_shelf", 2), ("hot_books", 1), ("discover", 1)]
DEVICES = [("kobo", 4), ("mobile", 3), ("desktop", 3), ("tablet", 1)]
ENDPOINTS = {
    "KOBO_SYNC": ["/kobo/v1/library/sync", "/kobo/v1/library/<id>/state", "/kobo/v1/initialization"],
    "OPDS_ACCESS": ["/opds/new", "/opds/search", "/opds/hot"],
}
SHELVES = [("Yet to Read", "shelf"), ("Currently Reading", "shelf"), ("Highly Rated", "magic"), ("Gift ideas", "shelf")]
FIXES = ["Missing language tag", "Bad XML declaration", "Stray img tags", "Body ID links", "Encoding"]
TRIGGERS = ["metadata edit", "cover change", "auto"]


def _pick(rng, weighted):
    total = sum(w for _, w in weighted)
    r = rng.uniform(0, total)
    for item, w in weighted:
        r -= w
        if r <= 0:
            return item
    return weighted[-1][0]


def _hour(rng, event):
    if event == "KOBO_SYNC" and rng.random() < 0.5:
        return rng.randint(1, 4)
    peaks = [(21, 2.5, 5), (12.5, 1.4, 2), (7.5, 1.0, 1.5), (15, 3.0, 1)]
    centre, spread, _ = _pick(rng, [((c, s, w), w) for c, s, w in peaks])
    return max(0, min(23, int(round(rng.gauss(centre, spread)))))


def seed_stats(cwa_db_path, metadata_db_path, today=None, seed=20261209):
    con = sqlite3.connect(cwa_db_path)
    if con.execute("SELECT count(*) FROM cwa_user_activity").fetchone()[0]:
        con.close()
        return False
    books = sqlite3.connect(metadata_db_path).execute("SELECT id, title, path FROM books").fetchall()
    rng = random.Random(seed)
    today = today or datetime.now().replace(minute=0, second=0, microsecond=0)
    favourites = rng.sample(books, min(8, len(books)))
    rows = []
    for back in range(89, -1, -1):
        day = today - timedelta(days=back)
        weekend = 1.5 if day.weekday() >= 5 else 1.0
        trend = 0.7 + (89 - back) / 150
        for uid, name, activity in USERS:
            for event, rate in EVENTS.items():
                if uid == 2 and event in ("KOBO_SYNC", "EMAIL"):
                    continue
                n = int(rate * activity * weekend * trend * rng.uniform(0.3, 1.7) + rng.random())
                for _ in range(n):
                    ts = day.replace(hour=_hour(rng, event), minute=rng.randint(0, 59), second=rng.randint(0, 59))
                    if ts > today:
                        continue
                    book = rng.choice(favourites) if rng.random() < 0.45 else rng.choice(books)
                    item_id = item_title = None
                    extra = {}
                    if event in ("DOWNLOAD", "READ", "EMAIL"):
                        item_id, item_title = book[0], book[1]
                        extra = {"format": _pick(rng, FORMATS), "source": _pick(rng, SOURCES),
                                 "device_type": _pick(rng, DEVICES)}
                    elif event == "SEARCH":
                        extra = rng.choice(books)[1].split()[0].lower()
                    elif event == "LOGIN":
                        extra = {"device_type": _pick(rng, DEVICES)}
                    elif event in ENDPOINTS:
                        extra = {"endpoint": rng.choice(ENDPOINTS[event])}
                    rows.append((uid, name, event, item_id, item_title,
                                 extra if isinstance(extra, str) else json.dumps(extra),
                                 ts.strftime("%Y-%m-%d %H:%M:%S")))
            if rng.random() < 0.12 * activity:
                shelf, kind = rng.choice(SHELVES)
                ev = "MAGIC_SHELF_VIEW" if kind == "magic" else _pick(rng, [("SHELF_ADD", 3), ("SHELF_REMOVE", 1)])
                rows.append((uid, name, ev, books[0][0], books[0][1],
                             json.dumps({"shelf_name": shelf, "shelf_type": kind}),
                             day.replace(hour=20).strftime("%Y-%m-%d %H:%M:%S")))
        if rng.random() < 0.08:
            rows.append((None, None, "LOGIN_FAILED", None, None,
                         json.dumps({"ip": rng.choice(["172.28.0.3", "10.0.4.18"]),
                                     "username_attempted": rng.choice(["admin", "reader", "root"])}),
                         day.replace(hour=rng.randint(0, 23)).strftime("%Y-%m-%d %H:%M:%S")))
    con.executemany("INSERT INTO cwa_user_activity (user_id, user_name, event_type, item_id, item_title,"
                    " extra_data, timestamp) VALUES (?,?,?,?,?,?,?)", rows)

    imports, conversions, fixes, enforcement = [], [], [], []
    for back in range(89, -1, -1):
        day = today - timedelta(days=back)
        for _ in range(rng.choice([0, 0, 0, 1, 1, 2, 4])):
            book = rng.choice(books)
            ts = min(today, day.replace(hour=rng.randint(8, 23), minute=rng.randint(0, 59)))
            ts = ts.strftime("%Y-%m-%d %H:%M:%S")
            fmt = _pick(rng, [("epub", 8), ("mobi", 3), ("azw3", 2), ("pdf", 1), ("cbz", 1)])
            name = f"{book[1]}.{fmt}"
            imports.append((ts, name, "True"))
            if fmt != "epub":
                conversions.append((ts, name, fmt.upper(), "True", "EPUB" if rng.random() > 0.06 else ""))
            n = rng.randint(0, 4)
            if n:
                fixes.append((ts, f"{book[1]}.epub", "False", str(n), "True", f"{book[2]}/{book[1]}.epub",
                              json.dumps(rng.sample(FIXES, min(n, len(FIXES))))))
        if back in (60, 34, 12):  # fixer runs over the whole library
            for book in rng.sample(books, min(30, len(books))):
                fixes.append((day.replace(hour=3).strftime("%Y-%m-%d %H:%M:%S"), f"{book[1]}.epub", "True",
                               str(rng.randint(1, 5)), "True", f"{book[2]}/{book[1]}.epub", "[]"))
        for _ in range(rng.choice([0, 0, 1, 2, 3])):
            book = rng.choice(books)
            ts = min(today, day.replace(hour=rng.randint(8, 23)))
            enforcement.append((ts.strftime("%Y-%m-%d %H:%M:%S"), book[0],
                                book[1], "Unknown", f"{book[2]}/{book[1]}.epub", rng.choice(TRIGGERS)))
    con.executemany("INSERT INTO cwa_import (timestamp, filename, original_backed_up) VALUES (?,?,?)", imports)
    con.executemany("INSERT INTO cwa_conversions (timestamp, filename, original_format, original_backed_up,"
                    " end_format) VALUES (?,?,?,?,?)", conversions)
    con.executemany("INSERT INTO epub_fixes (timestamp, filename, manually_triggered, num_of_fixes_applied,"
                    " original_backed_up, file_path, fixes_applied) VALUES (?,?,?,?,?,?,?)", fixes)
    con.executemany("INSERT INTO cwa_enforcement (timestamp, book_id, book_title, author, file_path,"
                    " trigger_type) VALUES (?,?,?,?,?,?)", enforcement)
    con.commit()
    con.close()
    return True


if __name__ == "__main__":
    print("seeded" if seed_stats(sys.argv[1], sys.argv[2]) else "cwa.db already has activity; nothing done")
