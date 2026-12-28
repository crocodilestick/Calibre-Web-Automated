# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings of features merged from the main repo, reachable from the 5.0 API.

Kobo page/word/subtitle columns (#1374/#1375), the book subtitle column (#1375),
Cloudflare Access verification (#1570), the Amazon store and the auto-metadata ignore
sentinel (#1158), and labelled eReader addresses (#1673).
"""

import pytest
from sqlalchemy import text

from conftest import login
from test_merged_delete_cleanup import _add_book, _delete, _session

pytestmark = pytest.mark.unit


@pytest.fixture
def admin(client):
    login(client, "admin")
    return client


@pytest.fixture
def restore_config(api_app):
    from cps import config
    keys = ("config_kobo_pages_cc", "config_kobo_words_cc", "config_kobo_subtitle_cc",
            "config_kobo_subtitle_prefix", "config_kobo_subtitle_suffix", "config_subtitle_column",
            "config_reverse_proxy_access_team_domain", "config_reverse_proxy_access_aud")
    saved = {k: getattr(config, k) for k in keys}
    yield
    for k, v in saved.items():
        setattr(config, k, v)
    config.save()


class TestKoboColumns:
    def test_fields_and_column_choices(self, admin):
        body = admin.get("/api/v1/admin/config").get_json()
        features = body["features"]
        for key in ("kobo_pages_column", "kobo_words_column", "kobo_subtitle_column", "kobo_subtitle_prefix",
                    "kobo_subtitle_suffix", "reverse_proxy_access_team_domain", "reverse_proxy_access_aud"):
            assert key in features, key
        choices = body["choices"]["features"]
        assert [c["label"] for c in choices["kobo_pages_column"]] == ["None", "Pagecount", "Wordcount"]
        assert {c["label"] for c in choices["kobo_subtitle_column"]} == {"None", "Genre", "Shelfmark", "Subtitle"}

    def test_save(self, admin, restore_config):
        from cps import config
        resp = admin.patch("/api/v1/admin/config", json={"features": {
            "kobo_pages_column": 3, "kobo_words_column": 4, "kobo_subtitle_column": 5,
            "kobo_subtitle_prefix": "(", "kobo_subtitle_suffix": ")"}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert (config.config_kobo_pages_cc, config.config_kobo_words_cc, config.config_kobo_subtitle_cc) == (3, 4, 5)
        assert (config.config_kobo_subtitle_prefix, config.config_kobo_subtitle_suffix) == ("(", ")")
        assert resp.get_json()["config"]["features"]["kobo_pages_column"] == 3

    @pytest.mark.parametrize("key,value", [("kobo_pages_column", 1), ("kobo_words_column", 99),
                                           ("kobo_subtitle_column", 3)])
    def test_wrong_column_type_refused(self, admin, restore_config, key, value):
        from cps import config
        before = config.config_kobo_pages_cc
        resp = admin.patch("/api/v1/admin/config", json={"features": {key: value}})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_column"
        assert config.config_kobo_pages_cc == before


class TestCloudflareAccess:
    def test_team_domain_without_aud_is_refused(self, admin, restore_config):
        from cps import config
        resp = admin.patch("/api/v1/admin/config", json={"features": {
            "reverse_proxy_access_team_domain": "https://team.cloudflareaccess.com"}})
        assert resp.status_code == 400
        assert not config.config_reverse_proxy_access_team_domain

    def test_clearing_both_is_fine(self, admin, restore_config):
        resp = admin.patch("/api/v1/admin/config", json={"features": {
            "reverse_proxy_access_team_domain": "", "reverse_proxy_access_aud": ""}})
        assert resp.status_code == 200, resp.get_data(as_text=True)


class TestSubtitleColumn:
    def test_view_config_saves_and_book_detail_shows_it(self, admin, restore_config):
        body = admin.get("/api/v1/admin/view-config").get_json()
        assert {c["name"] for c in body["choices"]["subtitle_columns"]} == {"Genre", "Shelfmark", "Subtitle"}
        resp = admin.patch("/api/v1/admin/view-config", json={"view": {"subtitle_column": 5}})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["view"]["subtitle_column"] == 5

        book_id = _add_book("Subtitled", notes="<p>A &amp; <b>Novel</b></p>")
        try:
            assert admin.get(f"/api/v1/books/{book_id}").get_json()["subtitle"] == "A & Novel"
            assert admin.get("/api/v1/books/1").get_json()["subtitle"] is None
        finally:
            _delete(admin, book_id)

    def test_int_column_refused(self, admin, restore_config):
        resp = admin.patch("/api/v1/admin/view-config", json={"view": {"subtitle_column": 3}})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_subtitle_column"

    def test_off_by_default(self, admin, restore_config):
        from cps import config
        config.config_subtitle_column = 0
        assert admin.get("/api/v1/books/1").get_json()["subtitle"] is None


@pytest.fixture
def restore_cwa(admin):
    before = admin.get("/api/v1/cwa/settings").get_json()["settings"]
    yield
    keys = ("metadata_amazon_stores", "auto_metadata_ignore_sentinel")
    admin.patch("/api/v1/cwa/settings", json={k: before[k] for k in keys})


class TestMetadataSettings:
    def test_amazon_store_and_sentinel(self, admin, restore_cwa):
        resp = admin.patch("/api/v1/cwa/settings",
                           json={"metadata_amazon_stores": "de", "auto_metadata_ignore_sentinel": "[keep]"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        settings = admin.get("/api/v1/cwa/settings").get_json()["settings"]
        assert settings["metadata_amazon_stores"] == "de"
        assert settings["auto_metadata_ignore_sentinel"] == "[keep]"

    def test_unknown_amazon_store_refused(self, admin, restore_cwa):
        resp = admin.patch("/api/v1/cwa/settings", json={"metadata_amazon_stores": "xx"})
        assert resp.status_code == 400


@pytest.fixture
def labelled(api_app, monkeypatch):
    from cps import config, ub
    from cps.services import worker as w
    import threading
    fake = w.WorkerThread.__new__(w.WorkerThread)
    fake.dequeued, fake.doLock, fake.queue, fake.num = [], threading.Lock(), w.ImprovedQueue(), 0
    monkeypatch.setattr(w.WorkerThread, "_instance", fake)
    monkeypatch.setattr(config, "get_mail_server_configured", lambda: True)
    import cps.web
    monkeypatch.setattr(cps.web, "log_email_activity", lambda *a: None)
    admin = ub.session.query(ub.User).filter(ub.User.name == "admin").one()
    saved = admin.kindle_mail, admin.allow_additional_ereader_emails
    admin.kindle_mail = "My Paperwhite <pw@kindle.com>, other@kindle.com"
    admin.allow_additional_ereader_emails = False
    ub.session.commit()
    yield fake
    admin.kindle_mail, admin.allow_additional_ereader_emails = saved
    ub.session.commit()


class TestLabelledEreaders:
    def test_list_gives_bare_addresses_and_labels(self, admin, labelled):
        data = admin.get("/api/v1/ereaders").get_json()
        assert data["emails"] == ["pw@kindle.com", "other@kindle.com"]
        assert data["ereaders"] == [{"address": "pw@kindle.com", "label": "My Paperwhite"},
                                    {"address": "other@kindle.com", "label": ""}]

    def test_picking_a_labelled_address_is_allowed(self, admin, labelled):
        resp = admin.post("/api/v1/books/1/send", json={"format": "epub", "email": ["pw@kindle.com"]})
        assert resp.status_code == 202, resp.get_data(as_text=True)
        assert [q.task.recipient for q in labelled.queue.to_list()] == ["pw@kindle.com"]

    def test_an_address_not_on_the_list_is_still_refused(self, admin, labelled):
        resp = admin.post("/api/v1/books/1/send", json={"format": "epub", "email": "else@kindle.com"})
        assert resp.status_code == 403

    def test_profile_accepts_labels(self, admin, labelled):
        resp = admin.patch("/api/v1/auth/me", json={"kindle_mail": "Kobo Libra <libra@kobo.example>, pw@kindle.com"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
