# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""An app.db from before bookmark.device gets the column on start.

A fresh database already has it (create_all), so only an existing one shows whether
the migration runs: without it every bookmark query fails with "no such column".
"""

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from cps import ub

pytestmark = pytest.mark.unit


def test_an_old_bookmark_table_gets_the_device_column(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "app.db"))
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE bookmark (id INTEGER PRIMARY KEY, user_id INTEGER, book_id INTEGER, "
                          "format VARCHAR, bookmark_key VARCHAR)"))
        conn.execute(text("INSERT INTO bookmark VALUES (1, 1, 7, 'EPUB', 'epubcfi(/6/2)')"))
    session = sessionmaker(bind=engine)()
    ub.migrate_bookmark_table(engine, session)
    columns = {c["name"] for c in inspect(engine).get_columns("bookmark")}
    assert {"last_modified", "device"} <= columns
    row = session.query(ub.Bookmark).one()
    assert (row.bookmark_key, row.device) == ("epubcfi(/6/2)", None)
