# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Who gets past the door: every route asked without an account, as a visitor and as a plain
reader, plus what ends a sign-in and what must never leave the server."""

import base64
import io
import json
import logging
import sys
import types
import zipfile
from pathlib import Path

import pytest
from werkzeug.test import create_environ

from conftest import PASSWORD, _add_user, login, user_id

pytestmark = pytest.mark.unit

TOKEN = "0123456789abcdef0123456789abcdef"
# Routes that answer without an account by design: signing in, and an address that doesn't exist.
PUBLIC = {"auth_config", "auth_csrf", "auth_forgot", "auth_login", "auth_logout", "auth_me", "auth_notices",
          "auth_register", "auth_remote_start", "auth_remote_status", "health"}
# Changed by devices and CWA's own processes, which carry a token or password instead of a cookie.
NO_CSRF = ("kosync.", "grimmory_bridge.", "reader_sync.", "sync_pairing.", "kobo.", "readingservices_",
           "cwa_internal.", "gdrive.on_received_watch_confirmation")


def _routes(app, prefix, skip=()):
    """(method, address, endpoint) of every route below prefix, with 1 for each parameter."""
    urls = app.url_map.bind("localhost")
    for rule in app.url_map.iter_rules():
        if rule.rule.startswith(prefix):
            for method in sorted(rule.methods - {"HEAD", "OPTIONS", *skip}):
                yield method, urls.build(rule.endpoint, {name: 1 for name in rule.arguments}, method), rule.endpoint


def _open(client, method, url):
    return client.open(url, method=method, **({} if method == "GET" else {"json": {}}))


def test_the_api_needs_an_account(api_app, client):
    asked = [r for r in _routes(api_app, "/api/v1/") if r[2].split(".")[-1] not in PUBLIC]
    assert len(asked) > 250
    assert [r for r in asked if _open(client, *r[:2]).status_code != 401] == []


@pytest.mark.parametrize("who", ["reader", "visitor"])
def test_admin_routes_are_for_admins(api_app, client, monkeypatch, who):
    from cps import config
    if who == "visitor":
        monkeypatch.setattr(config, "config_anonbrowse", 1)
    else:
        login(client, who)
    asked = [r for r in _routes(api_app, "/api/v1/admin/")]
    assert len(asked) > 100
    assert [r for r in asked if _open(client, *r[:2]).status_code not in (401, 403)] == []


def test_changes_need_a_csrf_token(api_app, client, csrf_enabled):
    asked = [r for r in _routes(api_app, "/", skip=("GET",)) if not r[2].startswith(NO_CSRF)]
    assert len(asked) > 150
    passed = []
    for method, url, endpoint in asked:
        answer = _open(client, method, url)
        if answer.status_code != 400 or b"CSRF" not in answer.data:
            passed.append((method, url, answer.status_code))
    assert passed == []


def test_a_visitor_cannot_start_an_import(client, monkeypatch):
    from cps import config, cwa_functions
    monkeypatch.setattr(config, "config_anonbrowse", 1)
    monkeypatch.setattr(cwa_functions, "start_library_refresh", lambda app: pytest.fail("started"))
    assert client.post("/api/v1/cwa/library-refresh").status_code == 401


def test_the_catalog_wants_a_password_or_a_signed_header(client, monkeypatch):
    """Gateways let /opds past their login page, so a bare username header there can be anybody's."""
    from cps import cloudflare_access, config
    monkeypatch.setattr(config, "config_allow_reverse_proxy_header_login", True)
    monkeypatch.setattr(config, "config_reverse_proxy_login_header_name", "Remote-User")
    fake = {"Remote-User": "admin"}
    assert client.get("/api/v1/auth/me", headers=fake).status_code == 200  # the web app stays behind the gateway
    assert client.get("/opds", headers=fake).status_code == 401
    assert client.get("/opds/download/1/epub/", headers=fake).status_code == 401
    monkeypatch.setattr(config, "config_reverse_proxy_access_team_domain", "https://team.cloudflareaccess.com")
    monkeypatch.setattr(config, "config_reverse_proxy_access_aud", "aud")
    assert client.get("/opds", headers=fake).status_code == 401
    monkeypatch.setattr(cloudflare_access, "verified_email", lambda *a: "admin")
    assert client.get("/opds", headers=fake).status_code == 200


def test_a_bare_header_is_nobody_on_the_device_routes(api_app, monkeypatch):
    """The same for sync: no way in without a password, and no way to become somebody else with one."""
    from cps import cloudflare_access, config
    from cps.cw_login import current_user
    monkeypatch.setattr(config, "config_allow_reverse_proxy_header_login", True)
    monkeypatch.setattr(config, "config_reverse_proxy_login_header_name", "Remote-User")
    for module in ("kosync", "reader_sync", "grimmory_bridge"):
        monkeypatch.setattr(sys.modules["cps.progress_syncing.protocols." + module], "is_koreader_sync_enabled",
                            lambda: True, raising=False)
    fake = {"Remote-User": "admin"}
    basic = {"Authorization": "Basic " + base64.b64encode(b"reader:secret123").decode()}
    client = api_app.test_client()
    for path in ("/kosync/users/auth", "/users/auth", "/kosync/syncs/progress/abc", "/api/sync/v1/hello",
                 "/api/sync/v1/books/1", "/grimmory/api/v1/books"):
        assert client.get(path, headers=fake).status_code == 401, path
    with client:
        for path in ("/kosync/users/auth", "/api/sync/v1/hello", "/opds"):
            assert client.get(path, headers={**fake, **basic}).status_code == 200, path
            assert current_user.name == "reader", path
    monkeypatch.setattr(config, "config_reverse_proxy_access_team_domain", "https://team.cloudflareaccess.com")
    monkeypatch.setattr(config, "config_reverse_proxy_access_aud", "aud")
    monkeypatch.setattr(cloudflare_access, "verified_email", lambda *a: "admin")
    assert client.get("/kosync/users/auth", headers=fake).status_code == 200


# --- signing in and out ------------------------------------------------------------------

def test_ldap_refuses_an_empty_password(monkeypatch):
    """Active Directory and others answer a bind without a password as an anonymous one: success."""
    class LDAP:
        def get_object_details(self, name):
            return {"name": name}

        def bind_user(self, name, password):
            return True
    ldap = types.ModuleType("ldap")
    fake = types.ModuleType("flask_simpleldap")
    fake.LDAP, fake.LDAPException, fake.ldap = LDAP, type("LDAPException", (Exception,), {}), ldap
    pkginfo = types.ModuleType("ldap.pkginfo")
    pkginfo.__version__ = "3"
    for name, module in (("ldap", ldap), ("ldap.pkginfo", pkginfo), ("flask_simpleldap", fake)):
        monkeypatch.setitem(sys.modules, name, module)
    import importlib.util
    path = Path(__file__).parents[2] / "cps/services/simpleldap.py"
    spec = importlib.util.spec_from_file_location("cps.services.simpleldap_under_test", path)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_ldap", LDAP())
    assert module.bind_user("admin", "right") == (True, None)
    for name, password in (("admin", ""), ("admin", None), ("", "x")):
        assert not module.bind_user(name, password)[0]


@pytest.fixture
def pat(api_app):
    from cps import constants, ub
    from cps.admin import _delete_user
    user = _add_user(ub, "pat", role=constants.ROLE_VIEWER | constants.ROLE_PASSWD)
    number = user.id
    yield number
    user = ub.session.get(ub.User, number)
    if user is not None:
        with api_app.test_request_context():
            _delete_user(user)


def _signed_in(client):
    return client.get("/api/v1/auth/me").status_code == 200


def test_a_new_password_signs_out_the_other_browsers(api_app, pat):
    here, there = api_app.test_client(), api_app.test_client()
    login(here, "pat")
    there.post("/api/v1/auth/login", json={"username": "pat", "password": PASSWORD, "remember": True})
    assert _signed_in(there)
    changed = here.patch("/api/v1/auth/me", json={"current_password": PASSWORD, "new_password": "Another-1-secret"})
    assert changed.status_code == 200, changed.get_json()
    assert _signed_in(here) and not _signed_in(there)


def test_an_admin_setting_a_password_signs_the_user_out(api_app, admin_client, pat):
    theirs = api_app.test_client()
    login(theirs, "pat")
    admin_client.patch(f"/api/v1/admin/users/{pat}", json={"email": "pat2@example.com"})
    assert _signed_in(theirs)
    changed = admin_client.patch(f"/api/v1/admin/users/{pat}", json={"password": "Another-1-secret"})
    assert changed.status_code == 200, changed.get_json()
    assert not _signed_in(theirs) and _signed_in(admin_client)


def test_deleting_a_user_leaves_nothing_of_theirs(api_app, pat):
    from sqlalchemy import text
    from cps import ub
    from cps.admin import _delete_user
    from cwa_db import CWA_DB
    from cps.progress_syncing.models import ReaderAnnotation, ensure_app_db_tables, ensure_reader_annotation_table
    reader = user_id(ub, "reader")
    ub.session.commit()
    with ub.session.get_bind().connect() as con:
        ensure_app_db_tables(con)
    ensure_reader_annotation_table(ub.session.get_bind())
    shelf = ub.MagicShelf(user_id=pat, name="Pat's", is_public=1, rules={})
    ub.session.add(shelf)
    ub.session.flush()
    ub.session.add_all([ub.HiddenMagicShelfTemplate(user_id=reader, shelf_id=shelf.id),
                        ub.OpdsMagicShelfExposure(user_id=pat, shelf_id=shelf.id),
                        ReaderAnnotation(user_id=pat, book_id=1, cfi="epubcfi(/6/2)", kind="highlight")])
    ub.session.commit()
    # cwa.db too: the next new account can get pat's id, and would find pat's days and runs.
    cwa_db = CWA_DB()
    cwa_db.log_activity(pat, "pat", "READ", 1, "Dune")
    cwa_db.cur.execute("INSERT INTO cwa_metadata_refreshes (started_at, user_id, user_name, fields) "
                       "VALUES ('2026-12-26T10:00:00Z', ?, 'pat', '[]')", (pat,))
    cwa_db.con.commit()
    with api_app.test_request_context():
        _delete_user(ub.session.get(ub.User, pat))
    ub.session.expire_all()
    for table in ("cwa_user_activity", "cwa_metadata_refreshes"):
        ids = [i for (i,) in cwa_db.cur.execute(f"SELECT user_id FROM {table} WHERE user_name = 'pat'")]
        assert ids and max(ids) < -1, table     # kept for the statistics; -1 is "Unknown User" there
    left = []
    for (table,) in ub.session.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).all():
        if "user_id" in [row[1] for row in ub.session.execute(text(f"PRAGMA table_info('{table}')"))]:
            if ub.session.execute(text(f"SELECT count(*) FROM '{table}' WHERE user_id = {pat}")).scalar():
                left.append(table)
    assert left == []
    assert ub.session.query(ub.HiddenMagicShelfTemplate).filter_by(user_id=reader).count() == 0


# --- books ---------------------------------------------------------------------------------

def _add_format(monkeypatch, tmp_path, fmt, content):
    """Give Dune a file of this format, for this test only."""
    from cps import calibre_db, config, db
    book = calibre_db.get_book(1)
    monkeypatch.setattr(config, "get_book_path", lambda: str(tmp_path))
    folder = tmp_path / book.path
    folder.mkdir(parents=True)
    (folder / f"Dune.{fmt}").write_bytes(content)
    row = db.Data(1, fmt.upper(), len(content), "Dune")
    calibre_db.session.add(row)
    calibre_db.session.commit()
    return row


@pytest.mark.parametrize("fmt, mimetype, sandboxed", [("txt", "text/plain", False), ("html", "text/html", True),
                                                      ("xhtml", "application/xhtml+xml", True)])
def test_an_uploaded_page_cannot_run_scripts(admin_client, monkeypatch, tmp_path, fmt, mimetype, sandboxed):
    from cps import calibre_db
    row = _add_format(monkeypatch, tmp_path, fmt, b"<html><script>alert(document.domain)</script></html>")
    try:
        answer = admin_client.get(f"/show/1/{fmt}")
        assert answer.status_code == 200 and b"alert" in answer.data
        assert answer.mimetype == mimetype
        assert ("sandbox" in answer.headers["Content-Security-Policy"]) == sandboxed
    finally:
        calibre_db.session.delete(row)
        calibre_db.session.commit()


@pytest.mark.parametrize("target", ["/../../../x.epub", "epub/../x", "e pub"])
def test_a_conversion_stays_in_the_books_folder(admin_client, monkeypatch, tmp_path, target):
    from cps import config, helper
    monkeypatch.setattr(helper.WorkerThread, "add", lambda *a, **k: pytest.fail("queued"))
    folder = tmp_path / "Frank Herbert/Dune (1)"
    folder.mkdir(parents=True)
    (folder / "Dune.epub").write_bytes(b"PK")
    monkeypatch.setattr(config, "get_book_path", lambda: str(tmp_path))
    answer = admin_client.post("/api/v1/books/1/convert", json={"from": "EPUB", "to": target})
    assert answer.status_code == 400
    bulk = admin_client.post("/api/v1/books/bulk", json={"action": "convert", "book_ids": [1], "to": target})
    assert bulk.get_json()["ok"] == []


def test_opds_download_without_a_user_agent(client):
    basic = {"Authorization": "Basic " + base64.b64encode(f"reader:{PASSWORD}".encode()).decode()}
    environ = create_environ("/opds/download/1/epub/", headers=basic)
    assert "HTTP_USER_AGENT" not in environ
    assert client.open(environ).status_code == 404  # the seeded book has no file


# --- secrets ---------------------------------------------------------------------------------

def test_the_debug_pack_holds_no_secrets(admin_client, monkeypatch):
    from cps import config
    secrets = {"config_hardcover_token": "hc-secret", "mail_gmail_token": {"refresh_token": "gm-secret"},
               "mail_password": "mail-secret", "config_ldap_serv_password": "ldap-secret",
               "config_limiter_uri": "redis://:redis-secret@host",
               "config_google_drive_watch_changes_response": {"token": "drive-secret"},
               "mail_password_e": "mail-e-secret", "config_notifications_e": "bot-secret",
               "config_goodreads_api_key": "gr-secret"}
    for key, value in secrets.items():
        monkeypatch.setattr(config, key, value)
    with zipfile.ZipFile(io.BytesIO(admin_client.get("/api/v1/admin/maintenance/debug").data)) as pack:
        settings = pack.read("settings.txt").decode()
    # The values end in "-secret"; a setting may have "secret" in its name.
    assert "-secret" not in json.dumps(json.loads(settings))


def test_logs_hide_the_kobo_token():
    from cps import logger
    record = logging.LogRecord("cps.kobo", logging.DEBUG, "", 1, "GET %s", (f"/kobo/{TOKEN}/v1/library/sync",), None)
    for formatter in (logger.FORMATTER, logger.ACCESS_FORMATTER_GEVENT, logger.ACCESS_FORMATTER_TORNADO):
        line = formatter.format(record)
        assert TOKEN not in line and "/kobo/***/v1/library/sync" in line
