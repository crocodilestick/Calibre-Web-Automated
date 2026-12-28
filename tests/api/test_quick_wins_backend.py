# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Backend checks for the quick-wins batch that had none: restricted enumeration columns,
Kobo descriptions, the table's Added column (#1342), KEPUB download names (#914),
doubled XML declarations (#994), OPDS series (#1361)."""

import os
import re
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from lxml import etree

pytestmark = pytest.mark.unit


class TestRestrictedEnumerationColumn:
    def test_offered_and_accepted(self, admin_client):
        from cps import config
        data = admin_client.get("/api/v1/admin/view-config").get_json()
        offered = {c["id"] for c in data["choices"]["restricted_columns"]}
        assert {1, 2, 6} <= offered  # genre, shelfmark (text) and mood (enumeration)
        assert 3 not in offered  # int columns can't restrict
        saved = config.config_restricted_column
        try:
            resp = admin_client.patch("/api/v1/admin/view-config", json={"view": {"restricted_column": 2}})
            assert resp.status_code == 200, resp.get_data(as_text=True)
            assert config.config_restricted_column == 2
            resp = admin_client.patch("/api/v1/admin/view-config", json={"view": {"restricted_column": 3}})
            assert resp.status_code == 400
        finally:
            admin_client.patch("/api/v1/admin/view-config", json={"view": {"restricted_column": saved or 0}})


@pytest.mark.parametrize("text, expected", [
    ("<p>One</p>\n<p>Two</p>", "<p>One</p> <p>Two</p>"),
    ("<div>\r\n  <p>Spice</p>\r\n\r\n</div>\n", "<div> <p>Spice</p> </div>"),
    ("No newlines", "No newlines"),
    ("", ""),
])
def test_kobo_description_collapses_newlines(api_app, text, expected):
    from cps import kobo
    assert kobo.get_description(SimpleNamespace(comments=[SimpleNamespace(text=text)])) == expected
    assert kobo.get_description(SimpleNamespace(comments=[])) is None


class TestTableAddedColumn:
    def test_rows_carry_date_added_and_it_is_read_only(self, admin_client):
        data = admin_client.get("/api/v1/table?sort=timestamp&order=asc&per_page=50").get_json()
        assert "timestamp" in {c["key"] for c in data["columns"]}
        first = data["items"][0]
        assert first["id"] == 1 and first["timestamp"].startswith("2026-01-01")
        resp = admin_client.patch("/api/v1/table/1", json={"timestamp": "2020-01-01"})
        assert resp.status_code == 400 and resp.get_json()["error"]["field"] == "timestamp"


@pytest.fixture
def kepub_book(api_app, admin_client):
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    s = calibre_db.session
    now = datetime.now(timezone.utc)
    book = db.Books("Kepub Name", "Kepub Name", "Author, Test", now, datetime(2000, 1, 1), 1.0, now,
                    "placeholder/placeholder", None, [], [])
    s.add(book)
    s.flush()
    book.path = "Test Author/Kepub Name ({})".format(book.id)
    book.authors.append(s.query(db.Authors).filter(db.Authors.name == "Frank Herbert").one())
    s.add(db.Data(book.id, "KEPUB", 10, "Kepub Name"))
    s.commit()
    folder = os.path.join(config.get_book_path(), book.path)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "Kepub Name.kepub"), "wb") as f:
        f.write(b"PK kepub")
    yield book.id
    admin_client.delete("/api/v1/books/{}".format(book.id))


def test_kepub_downloads_as_kepub_epub_for_every_client(admin_client, kepub_book, monkeypatch):
    """#914: a bare .kepub is useless on a computer or another reader."""
    from cps import config
    monkeypatch.setattr(config, "config_embed_metadata", False)
    resp = admin_client.get("/download/{}/kepub".format(kepub_book))
    assert resp.status_code == 200, resp.status
    disposition = resp.headers["Content-Disposition"]
    assert ".kepub.epub" in disposition and ".kepub.epub.epub" not in disposition


@pytest.mark.parametrize("raw", [
    b'<?xml version="1.0" encoding="UTF-8"?><?xml version="1.0" encoding="utf-8"?>\n<package/>',
    b'\xef\xbb\xbf<?xml version="1.0"?>\n  <?xml version="1.0" encoding="UTF-8"?><package/>',
    '<?xml version="1.0"?><?xml version="1.0"?><package/>',
])
def test_doubled_xml_declaration_still_parses(api_app, raw):
    """#994: older CWA versions wrote a second declaration into the OPF."""
    from cps.epub_helper import _strip_xml_leading_noise
    cleaned = _strip_xml_leading_noise(raw)
    as_bytes = cleaned.encode() if isinstance(cleaned, str) else cleaned
    assert as_bytes.count(b"<?xml") == 1
    assert etree.fromstring(as_bytes).tag == "package"


def test_single_declaration_left_alone(api_app):
    from cps.epub_helper import _strip_xml_leading_noise
    raw = b'<?xml version="1.0"?>\n<package><?xml-stylesheet href="x"?></package>'
    assert _strip_xml_leading_noise(raw) == raw


def test_opds_entries_carry_series(admin_client):
    """#1361: calibre:series, schema:Series and a link to the series feed."""
    import base64
    auth = {"Authorization": "Basic " + base64.b64encode(b"admin:admin123").decode()}
    resp = admin_client.get("/opds/search/Dune", headers=auth)
    assert resp.status_code == 200, resp.status
    root = etree.fromstring(resp.data)
    ns = {"a": "http://www.w3.org/2005/Atom", "calibre": "http://calibre.kovidgoyal.net/2009/metadata",
          "schema": "http://schema.org/"}
    entries = {e.findtext("a:title", namespaces=ns): e for e in root.findall("a:entry", ns)}
    messiah = entries["Dune Messiah"]
    assert messiah.findtext("calibre:series", namespaces=ns) == "Dune"
    assert messiah.findtext("calibre:series_index", namespaces=ns) == "2"
    series = messiah.find("schema:Series", ns)
    assert series.get("{http://schema.org/}position") == "2"
    related = [l.get("href") for l in messiah.findall("a:link", ns) if l.get("rel") == "related"]
    assert related and re.search(r"/opds/series/\d+", related[0])


@pytest.mark.parametrize("raw", [None, "/opds/search/Dune+Messiah", "/opds/search/Dune%20Messiah?page=1"])
def test_opds_search_without_the_servers_raw_path(admin_client, raw):
    """RAW_URI is a gunicorn extra: the server CWA runs on doesn't have to set it."""
    import base64
    app = admin_client.application
    inner = app.wsgi_app

    def server(environ, start_response):
        environ.pop("RAW_URI", None)
        if raw:
            environ["RAW_URI"] = raw
        return inner(environ, start_response)
    server.is_proxied = getattr(inner, "is_proxied", False)
    app.wsgi_app = server
    try:
        reply = admin_client.get("/opds/search/Dune%20Messiah", headers={
            "Authorization": "Basic " + base64.b64encode(b"admin:admin123").decode()})
    finally:
        app.wsgi_app = inner
    assert reply.status_code == 200 and b"Dune Messiah" in reply.data
