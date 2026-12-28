# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Asks every GET route of the whole app for one book, as several people, while the book is
being imported, held for review, and released. Prints {state: {person: [urls that showed it]}}
as JSON on a line of its own (log lines may follow it).

Run by test_review_hold.py in a process of its own, because it changes the app's settings."""

import json
import os
import re
import sys
import sqlite3
import uuid
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import conftest  # noqa: E402

TITLE, AUTHOR, TOKEN = "Zyxwvut Unseen", "Qwertz Hidden", "hold-sweep-token"
# Ends the session, restarts the server, needs a sign-in provider, or asks Kobo's servers.
SKIP = ("readingservices", "web.logout", "static", "oauth.", "github.", "google.", "generic.", "gdrive.", "admin.shutdown")
WORDS = {"book_format": "epub", "auth_token": TOKEN, "sort_param": "new", "data": "root", "library": "library"}


def whole_app():
    app = next(conftest.api_app.__wrapped__())
    app.url_build_error_handlers.append(lambda error, endpoint, values: "#" + endpoint)  # OAuth
    app.config["PROPAGATE_EXCEPTIONS"] = False
    return app


def add_people():
    from cps import config, constants, ub
    conftest._add_user(ub, "editor", role=constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_EDIT
                       | constants.ROLE_UPLOAD | constants.ROLE_DELETE_BOOKS | constants.ROLE_EDIT_SHELFS)
    token = ub.RemoteAuthToken()
    token.auth_token, token.token_type = TOKEN, 1
    token.user_id = conftest.user_id(ub, "reader")
    token.expiration = datetime.now() + timedelta(days=1)
    ub.session.add(token)
    ub.session.commit()
    config.config_kobo_sync, config.config_kobo_proxy, config.config_anonbrowse = True, False, 1
    config.db_configured = True


def add_book(metadata_db, book_uuid):
    con = sqlite3.connect(metadata_db)
    con.create_function("title_sort", 1, lambda t: t)
    con.create_function("uuid4", 0, lambda: book_uuid)
    now = "2026-12-22 10:00:00+00:00"
    book_id = con.execute(
        "INSERT INTO books (title, author_sort, timestamp, pubdate, series_index, path, has_cover, last_modified) "
        "VALUES (?, ?, ?, ?, 1.0, 'x/y', 1, ?)", (TITLE, AUTHOR, now, now, now)).lastrowid
    for table, column in (("authors", "author"), ("tags", "tag"), ("series", "series"), ("publishers", "publisher")):
        row = con.execute(f"INSERT INTO {table} (name) VALUES (?)", (AUTHOR + " " + column,)).lastrowid
        con.execute(f"INSERT INTO books_{table}_link (book, {column}) VALUES (?, ?)", (book_id, row))
    con.execute("INSERT INTO data (book, format, uncompressed_size, name) VALUES (?, 'EPUB', 10, 'y')", (book_id,))
    con.commit()
    con.close()
    return book_id


KINDS = ("authors", "series", "tags", "publishers")


def urls(app, book_id, book_uuid):
    """Every GET route, with this book (or its author, tag, series, publisher) wherever a
    route takes a parameter."""
    from cps import config
    con = sqlite3.connect(os.path.join(config.config_calibre_dir, "metadata.db"))
    ids = {book_id} | {con.execute(f"SELECT id FROM {table} WHERE name LIKE ?", (AUTHOR + "%",)).fetchone()[0]
                       for table in ("authors", "tags", "series", "publishers")}
    con.close()
    found = {}
    for rule in app.url_map.iter_rules():
        if "GET" not in rule.methods or rule.endpoint.startswith(SKIP) or rule.arguments & {"filename", "path"}:
            continue
        for fill in [str(i) for i in sorted(ids)] + [book_uuid]:
            number = str(book_id) if fill == book_uuid else fill
            for kind in KINDS if "<kind>" in rule.rule else (None,):
                words = dict(WORDS, kind=kind) if kind else WORDS
                found[re.sub(r"<(\w+:)?(\w+)>",
                             lambda m: number if m[1] == "int:" else words.get(m[2], fill), rule.rule)] = True
    for word in ("Zyxwvut", "Qwertz"):
        for url in ("/search?query=", "/opds/search?query=", "/api/v1/search?q=", "/api/v1/table?search=",
                    "/ajax/listbooks?search=", "/get_matching_tags?q="):
            found[url + word] = True
    return list(found)


def sweep(app, book_id, book_uuid, people=("reader", "editor", "guest")):
    shown = {}
    for name in people:
        client = app.test_client()
        if name != "guest":
            conftest.login(client, name)
        shown[name] = []
        for url in urls(app, book_id, book_uuid):
            response = client.get(url)
            body = response.get_data()
            if TITLE.encode() in body or AUTHOR.encode() in body or (book_uuid not in url and book_uuid.encode() in body):
                shown[name].append(url)
    return shown


def main():
    app = whole_app()
    add_people()
    import book_review
    from cps import calibre_db, config, ub
    os.environ["CWA_APP_DB_PATH"] = ub.app_DB_path
    book_review.hold_enabled = lambda: True
    metadata_db = os.path.join(config.config_calibre_dir, "metadata.db")
    book_uuid = str(uuid.uuid4())
    book_review.begin_import(metadata_db)
    book_id = add_book(metadata_db, book_uuid)
    result = {}
    calibre_db.session.rollback()
    result["importing"] = sweep(app, book_id, book_uuid, ["reader"])
    book_review.settle_import(metadata_db)
    result["held"] = sweep(app, book_id, book_uuid)
    ub.session.query(ub.BookReview).update({"held": 0})
    ub.session.commit()
    calibre_db.session.rollback()
    result["released"] = sweep(app, book_id, book_uuid, ["reader"])
    result["asked"] = len(urls(app, book_id, book_uuid))
    print("\n" + json.dumps(result), flush=True)
    os._exit(0)  # the app's scheduler threads would hold the process open


if __name__ == "__main__":
    main()
