# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/admin/maintenance: one-off admin actions and log/debug downloads.

Every heavy call (metadata dirtying, thumbnail task, DB reconnect, calibredb restore)
is mocked.
"""

import os

import pytest


POSTS = ["/api/v1/admin/maintenance/metadata-backup", "/api/v1/admin/maintenance/thumbnails",
         "/api/v1/admin/maintenance/reconnect-db", "/api/v1/admin/maintenance/duplicates-cache",
         "/api/v1/admin/maintenance/restore-calibre-db"]
GETS = ["/api/v1/admin/maintenance/debug", "/api/v1/admin/maintenance/logs",
        "/api/v1/admin/maintenance/logs/main",
        "/api/v1/admin/maintenance/logs/epub-fixer"]


@pytest.fixture
def calls(monkeypatch):
    """Mock every side effect; return the list of calls made."""
    from cps import calibre_db, helper
    from cps import admin as classic
    from cps.tasks.thumbnail import TaskGenerateCoverThumbnails
    import cwa_db
    made = []
    monkeypatch.setattr(helper, "set_all_metadata_dirty", lambda: made.append("backup"))
    monkeypatch.setattr(helper, "update_thumbnail_cache", lambda: made.append("thumbs") or "t-1")
    monkeypatch.setattr(TaskGenerateCoverThumbnails, "get_books_with_covers",
                        staticmethod(lambda *a, **k: [1, 2, 3]))
    monkeypatch.setattr(calibre_db, "reconnect_db", lambda *a, **k: made.append("reconnect"))
    monkeypatch.setattr(cwa_db.CWA_DB, "invalidate_duplicate_cache", lambda self: made.append("dupes") or True)

    def fake_restore():
        made.append("restore")
        return True, "Restore complete. Backups saved to /config/backup/x."
    monkeypatch.setattr(classic, "restore_calibre_db", fake_restore)
    return made


@pytest.mark.unit
class TestAccess:
    def test_unauthenticated(self, client, calls):
        for path in POSTS:
            assert client.post(path, json={"confirm": "RESTORE"}).status_code == 401, path
        for path in GETS:
            assert client.get(path).status_code == 401, path
        assert calls == []

    def test_reader_forbidden(self, reader_client, calls):
        for path in POSTS:
            resp = reader_client.post(path, json={"confirm": "RESTORE"})
            assert resp.status_code == 403, path
            assert resp.get_json()["error"]["code"] == "forbidden"
        for path in GETS:
            assert reader_client.get(path).status_code == 403, path
        assert calls == []


@pytest.mark.unit
class TestActions:
    def test_metadata_backup(self, admin_client, calls):
        resp = admin_client.post("/api/v1/admin/maintenance/metadata-backup")
        assert resp.status_code == 202
        assert "message" in resp.get_json()
        assert calls == ["backup"]

    def test_thumbnails(self, admin_client, calls):
        resp = admin_client.post("/api/v1/admin/maintenance/thumbnails")
        assert resp.status_code == 202
        body = resp.get_json()
        assert body["task_id"] == "t-1" and body["book_count"] == 3
        assert "3 book(s)" in body["message"]

    def test_reconnect(self, admin_client, calls):
        assert admin_client.post("/api/v1/admin/maintenance/reconnect-db").status_code == 200
        assert calls == ["reconnect"]

    def test_duplicates_cache(self, admin_client, calls):
        assert admin_client.post("/api/v1/admin/maintenance/duplicates-cache").status_code == 200
        assert calls == ["dupes"]

    def test_duplicates_cache_failure(self, admin_client, calls, monkeypatch):
        import cwa_db
        monkeypatch.setattr(cwa_db.CWA_DB, "invalidate_duplicate_cache", lambda self: False)
        resp = admin_client.post("/api/v1/admin/maintenance/duplicates-cache")
        assert resp.status_code == 500
        assert resp.get_json()["error"]["code"] == "invalidate_failed"


@pytest.mark.unit
class TestRestore:
    URL = "/api/v1/admin/maintenance/restore-calibre-db"

    def test_requires_confirmation_word(self, admin_client, calls):
        for body in (None, {}, {"confirm": "restore"}, {"confirm": True}):
            resp = admin_client.post(self.URL, json=body)
            assert resp.status_code == 400
            assert resp.get_json()["error"]["code"] == "confirmation_required"
        assert calls == []

    def test_success(self, admin_client, calls):
        resp = admin_client.post(self.URL, json={"confirm": "RESTORE"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["message"] == "Restore complete. Backups saved to /config/backup/x."
        assert calls == ["restore"]

    def test_failure_is_reported(self, admin_client, monkeypatch):
        from cps import admin as classic
        monkeypatch.setattr(classic, "restore_calibre_db", lambda: (False, "Restore failed: boom"))
        resp = admin_client.post(self.URL, json={"confirm": "RESTORE"})
        assert resp.status_code == 500
        assert resp.get_json()["error"]["message"] == "Restore failed: boom"

    def test_in_progress(self, admin_client, calls, monkeypatch):
        from cps.api import maintenance
        monkeypatch.setattr(maintenance.os.path, "exists",
                            lambda p, _real=os.path.exists: p == maintenance.RESTORE_LOCK or _real(p))
        resp = admin_client.post(self.URL, json={"confirm": "RESTORE"})
        assert resp.status_code == 409
        assert calls == []


@pytest.fixture
def log_files(tmp_path, monkeypatch):
    from cps import cwa_functions
    archive = tmp_path / "log_archive"
    archive.mkdir()
    (archive / "epub-fixer-2026-01-02-030405.log").write_text("archived run")
    current = tmp_path / "epub-fixer.log"
    current.write_text("current run")
    (tmp_path / "secret.txt").write_text("do not serve")
    monkeypatch.setattr(cwa_functions, "LOG_ARCHIVE", str(archive))
    monkeypatch.setattr(cwa_functions, "EPUB_FIXER_LOG", str(current))
    monkeypatch.setattr(cwa_functions, "CONVERT_LIBRARY_LOG", str(tmp_path / "missing.log"))
    return tmp_path


@pytest.mark.unit
class TestDownloads:
    def test_debug_pack(self, admin_client):
        resp = admin_client.get("/api/v1/admin/maintenance/debug")
        assert resp.status_code == 200
        assert resp.data[:2] == b"PK"
        assert "attachment" in resp.headers["Content-Disposition"]

    def test_current_service_log(self, admin_client, log_files):
        resp = admin_client.get("/api/v1/admin/maintenance/logs/epub-fixer")
        assert resp.status_code == 200
        assert resp.data == b"current run"
        assert "epub-fixer.log" in resp.headers["Content-Disposition"]

    def test_missing_current_log(self, admin_client, log_files):
        resp = admin_client.get("/api/v1/admin/maintenance/logs/convert-library")
        assert resp.status_code == 404

    def test_archived_log(self, admin_client, log_files):
        resp = admin_client.get("/api/v1/admin/maintenance/logs/epub-fixer-2026-01-02-030405.log")
        assert resp.status_code == 200
        assert resp.data == b"archived run"

    def test_the_list_names_only_logs_with_a_file(self, admin_client):
        listed = admin_client.get("/api/v1/admin/maintenance/logs").get_json()["current"]
        for name in ("main", "access", "convert-library", "epub-fixer"):
            status = admin_client.get("/api/v1/admin/maintenance/logs/" + name).status_code
            assert (status == 200) == (name in listed), name

    def test_main_log(self, admin_client, tmp_path, monkeypatch):
        from cps import config, logger
        main = tmp_path / "calibre-web.log"
        main.write_text("main log")
        monkeypatch.setattr(config, "config_logfile", str(main))
        monkeypatch.setattr(logger, "get_logfile", lambda _v: str(main))
        resp = admin_client.get("/api/v1/admin/maintenance/logs/main")
        assert resp.status_code == 200
        assert resp.data == b"main log"

    def test_stdout_log_from_memory(self, admin_client, monkeypatch):
        from cps import config, logger
        monkeypatch.setattr(config, "config_logfile", logger.LOG_TO_STDOUT)
        logger.get("cps.test").warning("download marker")
        resp = admin_client.get("/api/v1/admin/maintenance/logs/main")
        assert resp.status_code == 200
        assert b"download marker" in resp.data

    @pytest.mark.parametrize("name", ["..%2Fsecret.txt", "..", "%2E%2E", "secret.txt",
                                      "..%2F..%2Fetc%2Fpasswd", "%2Fetc%2Fpasswd", "..%5Csecret.txt",
                                      "unknown"])
    def test_traversal_refused(self, admin_client, log_files, name):
        resp = admin_client.get("/api/v1/admin/maintenance/logs/" + name)
        assert resp.status_code == 404, name
        assert b"do not serve" not in resp.data
        assert b"root:" not in resp.data
