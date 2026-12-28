# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Regression tests for bugs reported on the main repo's issue tracker."""

from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from conftest import _add_user, login, user_id
from test_api_shelves import magic  # noqa: F401  (fixture)

pytestmark = pytest.mark.unit


def test_magic_shelf_cache_hit_applies_new_view_restrictions(client, magic):  # noqa: F811
    """#1639: a cached magic shelf must not show books the user was restricted from since."""
    from cps import ub
    reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
    saved = reader.denied_tags
    reader.denied_tags = ""
    ub.session.commit()
    try:
        login(client, "reader")
        url = f"/api/v1/magic-shelves/{magic['public']}/books"
        warm = {b["title"] for b in client.get(url).get_json()["books"]["items"]}
        assert "Secret Diary" in warm
        reader.denied_tags = "Private"
        ub.session.commit()
        cached = {b["title"] for b in client.get(url).get_json()["books"]["items"]}
        assert "Secret Diary" not in cached
    finally:
        reader.denied_tags = saved
        ub.session.commit()


class TestHealth:
    """#1134: /health reports the library state and is never sent to the DB setup page."""

    def test_ok_with_a_readable_library(self, client):
        from cps import config
        with patch("cps.web.cwa_get_library_location", return_value=config.config_calibre_dir):
            resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "ok"

    def test_unconfigured_library_is_503_not_a_redirect(self, client):
        from cps import config
        with patch("cps.web.cwa_get_library_location", return_value=config.config_calibre_dir), \
             patch.object(config, "db_configured", False):
            resp = client.get("/health")
            live = client.get("/health/live")
        assert resp.status_code == 503
        assert resp.get_json()["status"] == "degraded"
        assert live.status_code == 200

    def test_missing_library_is_503_and_creates_no_file(self, client, tmp_path):
        with patch("cps.web.cwa_get_library_location", return_value=str(tmp_path)):
            resp = client.get("/health")
        assert resp.status_code == 503
        assert not (tmp_path / "metadata.db").exists()


def test_kobo_init_keeps_the_external_port_when_host_has_none(api_app):
    """#1670: the Kobo omits the port from Host; oauth_host and reading_services_host must
    still point at CWA's external port, like image_host."""
    from cps import config, ub
    if "kobo" not in api_app.blueprints:
        pytest.skip("Kobo blueprint not available")
    token = ub.RemoteAuthToken()
    token.auth_token = "port-test-token"
    token.user_id = user_id(ub, "admin")
    token.token_type = 1
    token.expiration = datetime.now() + timedelta(days=1)
    ub.session.add(token)
    ub.session.commit()
    saved = (config.config_kobo_sync, config.config_kobo_proxy, config.config_external_port)
    config.config_kobo_sync, config.config_kobo_proxy, config.config_external_port = True, False, 8083
    try:
        resp = api_app.test_client().get("/kobo/port-test-token/v1/initialization",
                                         headers={"Host": "192.168.1.20"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        res = resp.get_json()["Resources"]
        assert res["image_host"] == "http://192.168.1.20:8083"
        assert res["oauth_host"] == "http://192.168.1.20:8083/kobo/port-test-token/oauth"
        assert res["reading_services_host"] == "http://192.168.1.20:8083"
        # #879: the OpenID discovery document must name the same host and port.
        disc = api_app.test_client().get("/kobo/port-test-token/oauth/.well-known/openid-configuration",
                                         headers={"Host": "192.168.1.20"}).get_json()
        assert disc["token_endpoint"] == res["oauth_host"] + "/token"
        tok = api_app.test_client().get("/kobo/port-test-token/oauth/token",
                                        headers={"Host": "192.168.1.20"}).get_json()
        assert tok["access_token"] and tok["user_id"] == str(token.user_id)
    finally:
        config.config_kobo_sync, config.config_kobo_proxy, config.config_external_port = saved
        ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.auth_token == "port-test-token").delete()
        ub.session.commit()


def test_replaced_metadata_db_is_detected(api_app, tmp_path):
    """#1701: a metadata.db renamed over the open one is noticed (the web app then
    reconnects)."""
    import os
    import shutil
    from cps import calibre_db, config
    db_path = os.path.join(config.config_calibre_dir, "metadata.db")
    assert calibre_db.library_file_replaced() is False
    saved = type(calibre_db)._db_file_id
    try:
        fake = tmp_path / "metadata.db"
        shutil.copy(db_path, fake)
        st = os.stat(fake)
        type(calibre_db)._db_file_id = (str(fake), st.st_dev, st.st_ino)
        assert calibre_db.library_file_replaced() is False
        new = tmp_path / "metadata.db.tmp"
        shutil.copy(db_path, new)
        os.replace(new, fake)
        assert calibre_db.library_file_replaced() is True
    finally:
        type(calibre_db)._db_file_id = saved


def test_an_edit_right_after_a_swap_goes_to_the_new_metadata_db(api_app):
    """Reads look for a new file every 2 seconds; an edit in between was lost."""
    from cps import calibre_db
    client = api_app.test_client()
    with patch.object(type(calibre_db), "library_file_replaced", return_value=False):
        client.get("/api/v1/auth/csrf")     # the check for the next 2 seconds
    with patch.object(type(calibre_db), "library_file_replaced", return_value=True), \
            patch.object(type(calibre_db), "reconnect_db") as reconnect:
        client.get("/api/v1/auth/csrf")
        assert not reconnect.called
        client.patch("/api/v1/books/1", json={"title": "x"})
        assert reconnect.call_count == 1


def test_kobo_store_gets_are_proxied_not_redirected(api_app):
    """#1679: Kobo firmware 6 stops syncing at a 307, so store GETs are fetched for it."""
    import requests
    from cps import config
    if "kobo" not in api_app.blueprints:
        pytest.skip("Kobo blueprint not available")
    store = requests.Response()
    store.status_code = 200
    store._content = b'{"Deals": []}'
    store.headers["Content-Type"] = "application/json"
    store.headers["Content-Encoding"] = "gzip"
    saved = config.config_kobo_proxy
    config.config_kobo_proxy = True
    try:
        with patch("cps.kobo.requests.request", return_value=store) as fetch:
            resp = api_app.test_client().get("/kobo/any-token/v1/deals")
        assert resp.status_code == 200
        assert resp.get_data() == b'{"Deals": []}'
        assert "Content-Encoding" not in resp.headers
        assert fetch.call_args.kwargs["url"].startswith("https://storeapi.kobo.com/v1/deals")
        with patch("cps.kobo.requests.request", side_effect=requests.exceptions.ConnectTimeout()):
            resp = api_app.test_client().get("/kobo/any-token/v1/deals")
        assert resp.status_code == 307
    finally:
        config.config_kobo_proxy = saved


def test_cover_lookup_skips_relationship_loads(api_app):
    """#1509: the cover route reads the book row only, not its nine relationships."""
    from sqlalchemy import event
    from cps import calibre_db
    engine = type(calibre_db).engine

    def statements_for(**kwargs):
        seen = []
        listener = lambda conn, cursor, statement, *a: seen.append(statement)  # noqa: E731
        event.listen(engine, "before_cursor_execute", listener)
        try:
            with api_app.test_request_context():
                calibre_db.session.expire_all()
                assert calibre_db.get_filtered_book(1, allow_show_archived=True, **kwargs).id == 1
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        return len(seen)

    assert statements_for(load_relations=False) == 1
    assert statements_for() > 1


def test_calibre_connections_enforce_foreign_keys(api_app):
    """#1523: as in calibre itself, so ON DELETE CASCADE children are removed."""
    from sqlalchemy import text
    from cps import calibre_db
    with api_app.test_request_context():
        assert calibre_db.session.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_deleting_a_user_removes_their_kosync_rows(admin_client):
    """#1523: app.db runs without foreign keys, so the user's KOReader rows go by hand."""
    from sqlalchemy import text
    from cps import ub
    user = _add_user(ub, "leaver")
    existing = {r[0] for r in ub.session.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}
    if "kosync_progress" not in existing:
        pytest.skip("KOReader sync tables not created in this test app")
    ub.session.execute(text("DELETE FROM kosync_progress WHERE user_id = :u"), {"u": user.id})
    cols = [r[1] for r in ub.session.execute(text("PRAGMA table_info(kosync_progress)"))]
    row = {c: None for c in cols if c != "id"}
    row.update(user_id=user.id, document="doc-leaver", progress="0.5", percentage=0.5,
               device="dev", device_id="devid")
    row = {k: v for k, v in row.items() if k in cols}
    ub.session.execute(text("INSERT INTO kosync_progress ({}) VALUES ({})".format(
        ", ".join(row), ", ".join(":" + k for k in row))), row)
    ub.session.commit()
    resp = admin_client.delete(f"/api/v1/admin/users/{user.id}")
    assert resp.status_code in (200, 204), resp.get_data(as_text=True)
    left = ub.session.execute(text("SELECT count(*) FROM kosync_progress WHERE user_id = :u"),
                              {"u": user.id}).scalar()
    assert left == 0


def test_oauth_callback_behind_plain_http_proxy_counts_as_https(api_app):
    """#702: with an https redirect host, the callback URL oauthlib checks must be https."""
    from cps import oauth_bb
    with api_app.test_request_context("/login/generic/authorized?code=x&state=y",
                                      base_url="http://books.example.com"):
        from flask import request
        assert request.url.startswith("http://")
        oauth_bb._force_https_scheme()
        assert request.url.startswith("https://books.example.com/login/generic/authorized")


def test_adding_a_converted_format_marks_the_book_changed(api_app):
    """#323: shelf-only Kobo sync picks books by last_modified; a new EPUB must bump it."""
    from datetime import datetime
    from cps import calibre_db, db
    from cps.tasks import convert
    with api_app.app_context():
        book = calibre_db.session.get(db.Books, 2)
        old = book.last_modified
        book.last_modified = datetime(2000, 1, 1)
        calibre_db.session.commit()
        try:
            convert._touch_book(calibre_db, 2)
            calibre_db.session.commit()
            calibre_db.session.expire_all()
            assert calibre_db.session.get(db.Books, 2).last_modified.year >= 2026
        finally:
            calibre_db.session.get(db.Books, 2).last_modified = old
            calibre_db.session.commit()


def test_on_demand_kepub_keeps_the_book_unchanged_for_kobo_sync(api_app):
    """A Kobo downloading a book with no KEPUB yet gets one made on demand. The new
    format must not mark the book changed: the next sync would send it again, and
    the Kobo drops the copy it just downloaded (seen on a Libra Colour, 22 Dec)."""
    from types import SimpleNamespace
    from werkzeug.exceptions import NotFound
    from cps import calibre_db, db, helper
    from cps.tasks import convert
    with api_app.test_request_context("/kobo/token/download/2/kepub"):
        book = calibre_db.session.get(db.Books, 2)
        old = book.last_modified
        book.last_modified = datetime(2001, 1, 1)
        calibre_db.session.commit()

        def fake_convert(book_id, *_a, **_k):
            convert._touch_book(calibre_db, book_id)  # what adding the format does
            calibre_db.session.commit()
            return None

        def formats(book_id, fmt):
            return SimpleNamespace(name="x", format="EPUB") if fmt == "EPUB" else None

        try:
            with patch.object(calibre_db, "get_filtered_book", return_value=book), \
                 patch.object(calibre_db, "get_book_format", side_effect=formats), \
                 patch.object(helper, "kepub_available", return_value=True), \
                 patch.object(helper, "convert_book_format", side_effect=fake_convert):
                with pytest.raises(NotFound):  # the fake made no KEPUB file
                    helper.get_download_link(2, "kepub", "kobo")
            calibre_db.session.expire_all()
            assert calibre_db.session.get(db.Books, 2).last_modified.year == 2001
        finally:
            calibre_db.session.get(db.Books, 2).last_modified = old
            calibre_db.session.commit()


def test_kobo_sync_tables_are_indexed(api_app):
    """#1112: Kobo sync joins these per library book; existing app.db files get the indexes too."""
    from sqlalchemy import text
    from cps import ub
    wanted = {"ix_archived_book_user_book", "ix_kobo_synced_books_user_book", "ix_kobo_reading_state_user_book",
              "ix_kobo_bookmark_state", "ix_kobo_statistics_state", "ix_book_shelf_link_book",
              "ix_book_shelf_link_shelf", "ix_book_read_link_user_book"}
    engine = ub.session.get_bind()
    with engine.begin() as con:
        for name in wanted:
            con.execute(text(f"DROP INDEX IF EXISTS {name}"))
    ub.migrate_user_session_table(engine, ub.session)
    with engine.connect() as con:
        names = {r[0] for r in con.execute(text("SELECT name FROM sqlite_master WHERE type='index'"))}
    assert wanted <= names
