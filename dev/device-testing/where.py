#!/usr/bin/env python3
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Where does CWA think the test user is in each test book?

One table per run: the place the web reader would open (newest wins) and every
other place CWA holds (KOReader devices, Kobo, web reader), with times.
Run it after each device step and paste the output into the results sheet.
See README.md in this folder.

Usage:
  python3 where.py                       # uses ./devtest.txt and ./books.json
  python3 where.py --base http://192.168.1.10:18083 T01 T03

devtest.txt: two lines, user name then account password (mode 600).
books.json: {"T01": 1234, ...} written by the preview setup.
Standard library only. The login endpoint allows 3 logins a minute.
"""
import argparse
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*", help="test IDs (T01...) or book ids; default: all in books.json")
    ap.add_argument("--base", default="http://192.168.1.10:18083")
    ap.add_argument("--creds", default=os.path.join(HERE, "devtest.txt"))
    ap.add_argument("--books", default=os.path.join(HERE, "books.json"))
    a = ap.parse_args()

    books = {}
    if os.path.exists(a.books):
        with open(a.books) as f:
            books = json.load(f)
    wanted = a.ids or list(books)
    with open(a.creds) as f:
        user, pw = f.read().split("\n")[:2]

    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(path, body=None, headers=None):
        h = {"Accept": "application/json"}
        h.update(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(a.base + path, data=data, headers=h)
        with op.open(req, timeout=20) as r:
            return json.loads(r.read() or b"null")

    token = call("/api/v1/auth/csrf")["csrf_token"]
    call("/api/v1/auth/login", {"username": user, "password": pw},
         {"X-CSRFToken": token, "Origin": a.base})

    print(f"{'ID':4} {'book':>6}  {'opens from':12} {'%':>6}  {'device':18} at / others")
    for key in wanted:
        book_id = books.get(key, key)
        try:
            r = call(f"/api/v1/books/{book_id}/reader")
        except (urllib.error.URLError, ValueError) as e:
            print(f"{key:4} {book_id!s:>6}  error: {e}")
            continue
        s = r.get("start") or {}
        pct = s.get("percentage")
        pct = f"{pct:.1f}" if isinstance(pct, (int, float)) else "-"
        exact = "exact" if s.get("cfi") else "percent"
        print(f"{key:4} {book_id!s:>6}  {s.get('source','none')+' '+exact:12} {pct:>6}  "
              f"{(s.get('device') or '-')[:18]:18} {s.get('at','-')}")
        for o in s.get("others") or []:
            op_ = o.get("percentage")
            op_ = f"{op_:.1f}" if isinstance(op_, (int, float)) else "-"
            print(f"{'':4} {'':>6}    also {o.get('source','?'):9} {op_:>6}  "
                  f"{(o.get('device') or '-')[:18]:18} {o.get('at','-')}")


if __name__ == "__main__":
    sys.exit(main())
