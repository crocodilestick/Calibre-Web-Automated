# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1 CWA admin features: settings, stats, services, runs, logs, duplicates.

Every subprocess launch (ingest, Convert Library, EPUB Fixer, the services check) is
mocked; no calibre tool ever runs.
"""

import os
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from conftest import login, _add_user

ADMIN_GETS = ["/api/v1/cwa/settings", "/api/v1/cwa/stats", "/api/v1/cwa/stats/imports", "/api/v1/cwa/stats-debug",
              "/api/v1/cwa/stats/library.csv", "/api/v1/cwa/status", "/api/v1/cwa/logs",
              "/api/v1/cwa/convert-library/status", "/api/v1/cwa/epub-fixer/status"]
ADMIN_POSTS = ["/api/v1/cwa/convert-library", "/api/v1/cwa/convert-library/cancel",
               "/api/v1/cwa/epub-fixer", "/api/v1/cwa/epub-fixer/cancel", "/api/v1/cwa/settings/reset",
               "/api/v1/duplicates/resolve"]


@pytest.fixture(scope="module")
def dup_editor(api_app):
    """A user with edit rights but not admin: allowed on duplicates, not on CWA admin pages."""
    from cps import constants, ub
    if not ub.session.query(ub.User).filter(ub.User.name == "dupeditor").first():
        _add_user(ub, "dupeditor", role=constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_EDIT)
    return "dupeditor"


@pytest.fixture
def cwa():
    from cps import cwa_functions
    return cwa_functions


@pytest.mark.unit
class TestAccess:
    def test_unauthenticated(self, client):
        for path in ADMIN_GETS + ["/api/v1/duplicates", "/api/v1/cwa/library-refresh/status"]:
            resp = client.get(path)
            assert resp.status_code == 401, path
            assert resp.get_json()["error"]["code"] == "unauthorized"
        assert client.patch("/api/v1/cwa/settings", json={}).status_code == 401
        assert client.post("/api/v1/cwa/library-refresh").status_code == 401
        assert client.post("/api/v1/duplicates/scan").status_code == 401

    def test_reader_forbidden(self, reader_client, cwa, monkeypatch):
        started = []
        monkeypatch.setattr(cwa, "start_convert_library_run", lambda: started.append(1))
        monkeypatch.setattr(cwa, "start_epub_fixer_run", lambda: started.append(1))
        for path in ADMIN_GETS + ["/api/v1/duplicates"]:
            resp = reader_client.get(path)
            assert resp.status_code == 403, path
            assert resp.get_json()["error"]["code"] == "forbidden"
        for path in ADMIN_POSTS + ["/api/v1/duplicates/scan", "/api/v1/duplicates/{}/dismiss".format("a" * 32)]:
            assert reader_client.post(path, json={}).status_code == 403, path
        assert reader_client.patch("/api/v1/cwa/settings", json={}).status_code == 403
        assert started == []

    def test_editor_gets_duplicates_but_not_admin_pages(self, client, dup_editor):
        login(client, dup_editor)
        assert client.get("/api/v1/duplicates").status_code == 200
        assert client.get("/api/v1/cwa/settings").status_code == 403
        resp = client.post("/api/v1/duplicates/resolve", json={"strategy": "newest"})
        assert resp.status_code == 403


@pytest.fixture
def restore_settings(admin_client):
    keys = ["auto_send_delay_minutes", "enable_mobile_blur", "auto_ingest_ignored_formats",
            "auto_convert_ignored_formats", "duplicate_scan_cron", "hardcover_auto_fetch_min_confidence",
            "hardcover_auto_fetch_schedule", "hardcover_auto_fetch_schedule_day",
            "archived_cleanup_schedule", "archived_cleanup_schedule_day", "duplicate_scan_frequency"]
    before = admin_client.get("/api/v1/cwa/settings").get_json()["settings"]
    yield before
    resp = admin_client.patch("/api/v1/cwa/settings", json={k: before[k] for k in keys})
    assert resp.status_code == 200, resp.get_data(as_text=True)


@pytest.mark.unit
class TestSettings:
    def test_get_shape(self, admin_client):
        body = admin_client.get("/api/v1/cwa/settings").get_json()
        settings = body["settings"]
        assert isinstance(settings["auto_convert"], bool)
        assert isinstance(settings["ingest_timeout_minutes"], int)
        assert isinstance(settings["hardcover_auto_fetch_min_confidence"], float)
        assert isinstance(settings["auto_convert_ignored_formats"], list)
        assert isinstance(settings["metadata_provider_hierarchy"], list)
        assert isinstance(settings["kobo_sync_magic_shelves"], bool)
        assert "epub" in body["options"]["target_formats"]
        assert "kepub" in body["options"]["formats"]
        # The settings page builds the provider hierarchy from this list.
        providers = body["metadata_providers"]
        assert providers and all(set(p) == {"id", "name", "community", "configurable", "setup"} for p in providers)
        assert not any(p["community"] for p in providers)
        assert {"google", "ibdb"} <= {p["id"] for p in providers}
        assert isinstance(body["server_timezone"], str) and body["server_timezone"]

    def test_defaults_match_settings_shapes(self, admin_client):
        # Each settings tab restores its own fields from these.
        body = admin_client.get("/api/v1/cwa/settings").get_json()
        defaults = body["defaults"]
        assert set(defaults) == set(body["settings"])
        for name, value in body["settings"].items():
            if value is not None and defaults[name] is not None:
                assert type(defaults[name]) is type(value), name
        assert defaults["ingest_timeout_minutes"] == 15
        assert defaults["hardcover_auto_fetch_min_confidence"] == 0.85
        assert defaults["kobo_sync_magic_shelves"] is False

    def test_schedules_round_trip(self, admin_client, restore_settings):
        resp = admin_client.patch("/api/v1/cwa/settings", json={
            "hardcover_auto_fetch_schedule": "monthly", "hardcover_auto_fetch_schedule_day": "14",
            "archived_cleanup_schedule": "weekly", "archived_cleanup_schedule_day": "friday",
            "duplicate_scan_frequency": "manual",
        })
        assert resp.status_code == 200, resp.get_data(as_text=True)
        after = resp.get_json()["settings"]
        assert after["hardcover_auto_fetch_schedule"] == "monthly"
        assert after["hardcover_auto_fetch_schedule_day"] == "14"
        assert after["archived_cleanup_schedule"] == "weekly"
        assert after["archived_cleanup_schedule_day"] == "friday"
        assert after["duplicate_scan_frequency"] == "manual"

    @pytest.mark.parametrize("name, pending", [("duplicate_detection_language", 1), ("duplicate_scan_debounce_seconds", 0)])
    def test_new_duplicate_criteria_outdate_the_index(self, admin_client, restore_settings, monkeypatch, name, pending):
        from cps import duplicate_index
        reasons = []
        monkeypatch.setattr(duplicate_index, "mark_duplicate_index_pending", lambda reason=None: reasons.append(reason))
        now = admin_client.get("/api/v1/cwa/settings").get_json()["settings"][name]
        value = not now if isinstance(now, bool) else now + 1
        resp = admin_client.patch("/api/v1/cwa/settings", json={name: value})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert len(reasons) == pending

    def test_round_trip_with_classic_coercion(self, admin_client, restore_settings):
        before = restore_settings
        resp = admin_client.patch("/api/v1/cwa/settings", json={
            "auto_send_delay_minutes": 999,  # classic clamps to 1..60
            "enable_mobile_blur": not before["enable_mobile_blur"],
            "auto_ingest_ignored_formats": ["cbz", "chm"],
            # The target format can't be ignored: classic drops it again.
            "auto_convert_ignored_formats": ["pdf", before["auto_convert_target_format"]],
            "hardcover_auto_fetch_min_confidence": 0.9,
        })
        assert resp.status_code == 200, resp.get_data(as_text=True)
        after = resp.get_json()["settings"]
        assert after["auto_send_delay_minutes"] == 60
        assert after["enable_mobile_blur"] is (not before["enable_mobile_blur"])
        assert sorted(after["auto_ingest_ignored_formats"]) == ["cbz", "chm"]
        assert after["auto_convert_ignored_formats"] == ["pdf"]
        assert after["hardcover_auto_fetch_min_confidence"] == 0.9
        # Untouched fields keep their values.
        for key in ("auto_convert", "ingest_timeout_minutes", "metadata_provider_hierarchy",
                    "auto_convert_target_format", "duplicate_format_priority", "kobo_sync_magic_shelves"):
            assert after[key] == before[key], key
        assert admin_client.get("/api/v1/cwa/settings").get_json()["settings"] == after

        from cwa_db import CWA_DB
        stored = CWA_DB().cwa_settings
        assert stored["auto_send_delay_minutes"] == 60

    @pytest.mark.parametrize("payload,fragment", [
        ({"no_such_setting": 1}, "Unknown setting"),
        ({"auto_send_delay_minutes": "ten"}, "auto_send_delay_minutes"),
        ({"enable_mobile_blur": "yes"}, "enable_mobile_blur"),
        ({"auto_convert_target_format": "docx"}, "auto_convert_target_format"),
        ({"auto_ingest_ignored_formats": ["exe"]}, "auto_ingest_ignored_formats"),
        ({"metadata_provider_hierarchy": "google"}, "metadata_provider_hierarchy"),
        ({"duplicate_scan_cron": "not a cron"}, "cron"),
        ({"hardcover_auto_fetch_schedule": "fortnightly"}, "hardcover_auto_fetch_schedule"),
        ({"archived_cleanup_schedule": "hourly"}, "archived_cleanup_schedule"),
        ({"duplicate_scan_frequency": "daily"}, "duplicate_scan_frequency"),
        ({"hardcover_auto_fetch_schedule_day": "funday"}, "hardcover_auto_fetch_schedule_day"),
        ({"archived_cleanup_schedule_day": "29"}, "archived_cleanup_schedule_day"),
    ])
    def test_validation_errors_save_nothing(self, admin_client, restore_settings, payload, fragment):
        payload = dict(payload, auto_send_delay_minutes=payload.get("auto_send_delay_minutes", 7))
        resp = admin_client.patch("/api/v1/cwa/settings", json=payload)
        assert resp.status_code == 400
        error = resp.get_json()["error"]
        assert error["code"] == "invalid_setting"
        assert fragment in error["message"]
        after = admin_client.get("/api/v1/cwa/settings").get_json()["settings"]
        assert after == restore_settings

    def test_not_an_object(self, admin_client):
        resp = admin_client.patch("/api/v1/cwa/settings", data="[1]", content_type="application/json")
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_body"

    def test_csrf_enforced(self, admin_client, csrf_enabled):
        resp = admin_client.patch("/api/v1/cwa/settings", json={})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "bad_request"
        token = admin_client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
        resp = admin_client.patch("/api/v1/cwa/settings", json={}, headers={"X-CSRFToken": token})
        assert resp.status_code == 200, resp.get_data(as_text=True)


@pytest.fixture
def import_rows(api_app):
    from cwa_db import CWA_DB
    db = CWA_DB()
    names = ["api-test-{}.epub".format(i) for i in range(3)]
    for name in names:
        db.import_add_entry(name, 1)
    yield names
    db.cur.execute("DELETE FROM cwa_import WHERE filename LIKE 'api-test-%'")
    db.con.commit()


@pytest.mark.unit
class TestStats:
    def test_summary(self, admin_client):
        body = admin_client.get("/api/v1/cwa/stats").get_json()
        assert isinstance(body["totals"]["total_books"], int)  # read from the container library path
        assert {"cwa_enforcement", "cwa_conversions", "epub_fixes"} <= set(body["totals"])
        assert {"activity", "library", "api", "enforcement", "imports", "conversions", "epub_fixer"} \
            <= set(body["tabs"])

    def test_history_tab_paged(self, admin_client, import_rows):
        body = admin_client.get("/api/v1/cwa/stats/imports?per_page=2").get_json()
        assert body["tab"] == "imports"
        assert body["columns"] == ["timestamp", "filename", "original_backed_up"]
        assert body["total"] == 3 and body["pages"] == 2 and body["per_page"] == 2
        assert len(body["items"]) == 2
        page2 = admin_client.get("/api/v1/cwa/stats/imports?per_page=2&page=2").get_json()
        names = {r["filename"] for r in body["items"] + page2["items"]}
        assert names == set(import_rows)
        for tab in ("enforcement", "enforcement_paths", "conversions", "epub_fixer", "epub_fixer_fixes"):
            resp = admin_client.get("/api/v1/cwa/stats/" + tab)
            assert resp.status_code == 200, tab
            assert set(resp.get_json()) >= {"items", "page", "per_page", "total", "pages"}

    @pytest.mark.parametrize("tab,key", [("activity", "dashboard"), ("library", "library_formats"),
                                         ("api", "usage_breakdown")])
    def test_dashboard_tabs(self, admin_client, tab, key):
        resp = admin_client.get("/api/v1/cwa/stats/{}?days=all".format(tab))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert key in resp.get_json()
        ranged = admin_client.get("/api/v1/cwa/stats/{}?start_date=2026-01-01&end_date=2026-02-01".format(tab))
        assert ranged.status_code == 200
        assert ranged.get_json()["start_date"] == "2026-01-01"

    def test_bad_filters_and_unknown_tab(self, admin_client):
        assert admin_client.get("/api/v1/cwa/stats/activity?days=-3").status_code == 400
        assert admin_client.get("/api/v1/cwa/stats/activity?start_date=2026-01-01").status_code == 400
        assert admin_client.get("/api/v1/cwa/stats/nope").status_code == 404
        assert admin_client.get("/api/v1/cwa/stats/imports.csv").status_code == 404

    def test_debug_parses_extra_data(self, admin_client):
        from cwa_db import CWA_DB
        db = CWA_DB()
        db.cur.executemany(
            "INSERT INTO cwa_user_activity (user_name, event_type, item_title, extra_data, timestamp) "
            "VALUES (?, ?, ?, ?, '2099-01-01 00:00:00')",
            [("admin", "DOWNLOAD", "Debug Good", '{"format": "EPUB"}'),
             ("admin", "READ", "Debug Bad", "{not json")])
        db.con.commit()
        try:
            body = admin_client.get("/api/v1/cwa/stats-debug").get_json()
            sample = {r["item"]: r for r in body["sample_records"]}
            assert sample["Debug Good"]["parsed_data"] == {"format": "EPUB"}
            assert sample["Debug Bad"]["is_valid_json"] is False and sample["Debug Bad"]["parse_error"]
            assert body["json_stats"]["invalid_in_sample"] >= 1
            assert any(c["event_type"] == "DOWNLOAD" for c in body["event_counts"])
            assert "traceback" not in body
        finally:
            db.cur.execute("DELETE FROM cwa_user_activity WHERE item_title IN ('Debug Good', 'Debug Bad')")
            db.con.commit()

    def test_csv_export(self, admin_client):
        resp = admin_client.get("/api/v1/cwa/stats/library.csv")
        assert resp.status_code == 200
        assert resp.headers["Content-Type"].startswith("text/csv")
        assert "attachment" in resp.headers["Content-Disposition"]
        text = resp.get_data(as_text=True)
        assert text.startswith("=== LIBRARY STATISTICS ===")
        assert "Total Books," in text
        for tab in ("activity", "api"):
            resp = admin_client.get("/api/v1/cwa/stats/{}.csv?days=all".format(tab))
            assert resp.status_code == 200
            assert resp.headers["Content-Type"].startswith("text/csv")


@pytest.mark.unit
class TestServices:
    @staticmethod
    def _workers(monkeypatch, rows):
        from cps.services import task_jobs
        monkeypatch.delenv("CWA_AUTOMATION", raising=False)
        monkeypatch.setattr(task_jobs, "store", lambda: SimpleNamespace(workers=lambda: rows))

    def test_status_shape(self, admin_client, cwa, monkeypatch):
        now = time.time()
        self._workers(monkeypatch, [{"pid": 7, "started_at": now - 600, "heartbeat_at": now - 3, "jobs_done": 12,
                                     "services": "auto-zipper,ingest-watcher"}])
        body = admin_client.get("/api/v1/cwa/status").get_json()
        svc = body["services"]
        assert (svc["ok"], svc["code"], svc["mode"], svc["ingest"], svc["metadata_change_detector"]) == \
            (False, 1, "worker", True, False)
        assert svc["worker"]["alive"] and svc["worker"]["pid"] == 7
        assert svc["worker"]["services"] == ["auto-zipper", "ingest-watcher"]
        assert "Metadata Change Detector" in svc["message"]
        assert {"state", "filename", "timestamp", "detail", "retry_queue_size"} <= set(body["ingest"])
        assert body["convert_library"] in ("idle", "running", "finished", "cancelled")
        assert body["duplicate_scan_running"] is False

    def test_all_services_in_a_live_worker(self, admin_client, cwa, monkeypatch):
        now = time.time()
        self._workers(monkeypatch, [{"pid": 7, "started_at": now - 600, "heartbeat_at": now - 1, "jobs_done": 0,
                                     "services": "ingest-watcher,metadata-change-watcher"}])
        svc = admin_client.get("/api/v1/cwa/status").get_json()["services"]
        assert svc["ok"] and svc["code"] == 0

    def test_young_worker_is_starting(self, admin_client, cwa, monkeypatch):
        now = time.time()
        self._workers(monkeypatch, [{"pid": 7, "started_at": now - 2, "heartbeat_at": now - 1, "jobs_done": 0,
                                     "services": None}])
        svc = admin_client.get("/api/v1/cwa/status").get_json()["services"]
        assert svc["ok"] and svc["worker"]["starting"]

    def test_no_live_worker(self, admin_client, cwa, monkeypatch):
        now = time.time()
        self._workers(monkeypatch, [{"pid": 7, "started_at": now - 900, "heartbeat_at": now - 120,
                                     "services": "ingest-watcher,metadata-change-watcher"}])
        svc = admin_client.get("/api/v1/cwa/status").get_json()["services"]
        assert (svc["ok"], svc["code"], svc["ingest"], svc["worker"]["alive"]) == (False, 4, False, False)
        assert "job worker is not running" in svc["message"]

    def test_legacy_asks_s6(self, admin_client, cwa, monkeypatch):
        monkeypatch.setenv("CWA_AUTOMATION", "legacy")
        monkeypatch.setattr(cwa.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=2))
        svc = admin_client.get("/api/v1/cwa/status").get_json()["services"]
        assert (svc["mode"], svc["code"], svc["ingest"], svc["metadata_change_detector"]) == \
            ("legacy", 2, False, True)

    def test_status_when_worker_table_cannot_be_read(self, admin_client, cwa, monkeypatch):
        from cps.services import task_jobs

        def boom():
            raise OSError("cwa.db")
        monkeypatch.delenv("CWA_AUTOMATION", raising=False)
        monkeypatch.setattr(task_jobs, "store", boom)
        services = admin_client.get("/api/v1/cwa/status").get_json()["services"]
        assert services["ok"] is False and services["code"] is None and services["ingest"] is None

    def test_library_refresh(self, reader_client, cwa, monkeypatch):
        calls = []

        def fake_run(args, *a, **k):
            calls.append(args)
            return SimpleNamespace(returncode=0)
        monkeypatch.setattr(cwa, "get_ingest_dir", lambda: "/nonexistent-ingest")
        monkeypatch.setattr(cwa.subprocess, "run", fake_run)
        # Classic lets any signed-in user trigger a refresh.
        resp = reader_client.post("/api/v1/cwa/library-refresh")
        assert resp.status_code == 202
        assert resp.get_json()["started"] is True
        messages = []
        deadline = time.time() + 10
        while not messages and time.time() < deadline:
            messages = reader_client.get("/api/v1/cwa/library-refresh/status").get_json()["messages"]
            time.sleep(0.05)
        assert len(messages) == 1 and "complete" in messages[0]
        assert calls and calls[0][-1] == "/nonexistent-ingest" and calls[0][1].endswith("ingest_processor.py")
        # Reading the messages clears them, as in classic.
        assert reader_client.get("/api/v1/cwa/library-refresh/status").get_json()["messages"] == []


@pytest.mark.unit
class TestRuns:
    @pytest.mark.parametrize("service,starter,canceller", [
        ("convert-library", "start_convert_library_run", "request_convert_library_cancel"),
        ("epub-fixer", "start_epub_fixer_run", "request_epub_fixer_cancel"),
    ])
    def test_start_schedule_cancel(self, admin_client, cwa, monkeypatch, service, starter, canceller):
        calls = []
        monkeypatch.setattr(cwa, starter, lambda: calls.append("start"))
        monkeypatch.setattr(cwa, canceller, lambda: calls.append("cancel"))
        monkeypatch.setattr(cwa, "_schedule_library_op",
                            lambda job, title, task, delay, user: (calls.append((job, delay, user)) or
                                                                   (datetime(2026, 1, 1, 12, 0), 7)))
        resp = admin_client.post("/api/v1/cwa/" + service)
        assert resp.status_code == 202
        assert resp.get_json() == {"started": True, "scheduled": False}
        resp = admin_client.post("/api/v1/cwa/" + service, json={"delay_minutes": 5})
        assert resp.status_code == 202
        assert resp.get_json()["schedule_id"] == 7
        assert resp.get_json()["run_at"] == "2026-01-01T12:00:00"
        assert admin_client.post("/api/v1/cwa/" + service, json={"delay_minutes": 99}).status_code == 400
        assert admin_client.post("/api/v1/cwa/{}/cancel".format(service)).status_code == 202
        job = service.replace("-", "_")
        assert calls == ["start", (job, 5, "admin"), "cancel"]

    def test_status_reads_bounded_log(self, admin_client, cwa, monkeypatch, tmp_path):
        log_file = tmp_path / "convert-library.log"
        monkeypatch.setattr(cwa, "CONVERT_LIBRARY_LOG", str(log_file))
        body = admin_client.get("/api/v1/cwa/convert-library/status").get_json()
        assert body["state"] == "idle" and body["log"] == [] and body["progress"] == {"current": 0, "total": 0}
        log_file.write_text("\n".join("Converting book {}/40".format(i) for i in range(1, 31)))
        body = admin_client.get("/api/v1/cwa/convert-library/status?lines=5").get_json()
        assert body["state"] == "running"
        assert body["progress"] == {"current": 30, "total": 40}
        assert body["log"] == ["Converting book {}/40".format(i) for i in range(26, 31)]
        assert body["truncated"] is True
        assert body["target_format"] == body["target_format"].upper()
        log_file.write_text("done\nCWA Convert Library Service - Run Ended: now\n")
        assert admin_client.get("/api/v1/cwa/convert-library/status").get_json()["state"] == "finished"

    def test_editor_polls_epub_fixer_progress_without_log(self, client, dup_editor, cwa, monkeypatch,
                                                           tmp_path):
        log_file = tmp_path / "epub-fixer.log"
        log_file.write_text("/books/Secret Author/Hidden Title.epub\n2/5\n")
        monkeypatch.setattr(cwa, "EPUB_FIXER_LOG", str(log_file))
        login(client, dup_editor)
        resp = client.get("/api/v1/cwa/epub-fixer/status")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body == {"state": "running", "progress": {"current": 2, "total": 5}, "log": [],
                        "truncated": False}
        assert "Hidden Title" not in resp.get_data(as_text=True)
        # Polling is all editors get: library-wide runs stay admin-only.
        assert client.post("/api/v1/cwa/epub-fixer", json={}).status_code == 403
        assert client.post("/api/v1/cwa/epub-fixer/cancel", json={}).status_code == 403

    def test_admin_status_keeps_log(self, admin_client, cwa, monkeypatch, tmp_path):
        log_file = tmp_path / "epub-fixer.log"
        log_file.write_text("/books/A/B.epub\n2/5\n")
        monkeypatch.setattr(cwa, "EPUB_FIXER_LOG", str(log_file))
        body = admin_client.get("/api/v1/cwa/epub-fixer/status").get_json()
        assert body["log"] == ["/books/A/B.epub", "2/5"] and "size_bytes" in body

    def test_epub_fixer_status_cancelled(self, admin_client, cwa, monkeypatch, tmp_path):
        log_file = tmp_path / "epub-fixer.log"
        log_file.write_text("1/3\nCWA EPUB FIXER PROCESS TERMINATED BY USER AT now")
        monkeypatch.setattr(cwa, "EPUB_FIXER_LOG", str(log_file))
        body = admin_client.get("/api/v1/cwa/epub-fixer/status").get_json()
        assert body["state"] == "cancelled" and body["progress"] == {"current": 1, "total": 3}


@pytest.mark.unit
class TestLogs:
    @pytest.fixture
    def logs(self, cwa, monkeypatch, tmp_path):
        current = tmp_path / "convert-library.log"
        current.write_text("".join("line {}\n".format(i) for i in range(5000)))
        archive = tmp_path / "archive"
        archive.mkdir()
        (archive / "epub-fixer-2026-01-01-101010.log").write_text("archived run\n")
        monkeypatch.setattr(cwa, "CONVERT_LIBRARY_LOG", str(current))
        monkeypatch.setattr(cwa, "EPUB_FIXER_LOG", str(tmp_path / "missing.log"))
        monkeypatch.setattr(cwa, "LOG_ARCHIVE", str(archive))
        return tmp_path

    def test_list(self, admin_client, logs):
        items = admin_client.get("/api/v1/cwa/logs").get_json()["items"]
        by_name = {i["name"]: i for i in items}
        assert set(by_name) == {"convert-library", "epub-fixer-2026-01-01-101010.log"}
        assert by_name["convert-library"]["kind"] == "current"
        assert by_name["epub-fixer-2026-01-01-101010.log"]["kind"] == "archive"

    def test_tail_is_bounded(self, admin_client, logs):
        body = admin_client.get("/api/v1/cwa/logs?name=convert-library&lines=3").get_json()
        assert body["lines"] == ["line 4997", "line 4998", "line 4999"]
        assert body["truncated"] is True
        body = admin_client.get("/api/v1/cwa/logs?name=convert-library&lines=100000").get_json()
        assert len(body["lines"]) == 2000
        body = admin_client.get("/api/v1/cwa/logs?name=epub-fixer-2026-01-01-101010.log").get_json()
        assert body["lines"] == ["archived run"] and body["truncated"] is False

    def test_unknown_or_unsafe_names(self, admin_client, logs):
        (logs / "secret.log").write_text("nope")
        for name in ("epub-fixer", "../secret.log", "nope.log", "/etc/passwd"):
            resp = admin_client.get("/api/v1/cwa/logs", query_string={"name": name})
            assert resp.status_code == 404, name


def _rebuild_duplicate_index():
    from cps.duplicate_index import get_duplicate_groups_from_index, rebuild_duplicate_index
    from cwa_db import CWA_DB
    db = CWA_DB()
    meta = rebuild_duplicate_index(db.cwa_settings)
    groups = get_duplicate_groups_from_index(db.cwa_settings, include_dismissed=True)
    db.update_duplicate_cache(groups, len(groups), meta["max_book_id"])


@pytest.fixture
def dupe_pair(api_app):
    """A second "Emma" by Jane Austen (book 3), with an EPUB on disk, indexed as duplicates."""
    from cps import calibre_db, config, db, ub
    calibre_db.create_functions(config)
    session = calibre_db.session
    now = datetime.now(timezone.utc)
    book = db.Books("Emma", "Emma", "Austen, Jane", now, datetime(2000, 1, 1), 1.0, now,
                    "placeholder/placeholder", None, [], [])
    session.add(book)
    session.flush()
    book.path = "Jane Austen/Emma ({})".format(book.id)
    book.authors.append(session.query(db.Authors).filter(db.Authors.name == "Jane Austen").one())
    book.languages.append(session.query(db.Languages).filter(db.Languages.lang_code == "eng").one())
    session.add(db.Data(book.id, "EPUB", 10, "Emma"))
    session.commit()
    book_id = book.id
    folder = os.path.join(config.get_book_path(), book.path)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "Emma.epub"), "wb") as f:
        f.write(b"x" * 10)
    _rebuild_duplicate_index()
    yield book_id
    ub.session.query(ub.DismissedDuplicateGroup).delete()
    ub.session.commit()
    if calibre_db.session.query(db.Books).filter(db.Books.id == book_id).first():
        cleanup = api_app.test_client()
        login(cleanup, "admin")
        assert cleanup.delete("/api/v1/books/{}".format(book_id)).status_code == 204
    _rebuild_duplicate_index()


@pytest.mark.unit
class TestDuplicates:
    def test_seeded_library_has_none(self, admin_client):
        _rebuild_duplicate_index()
        body = admin_client.get("/api/v1/duplicates").get_json()
        assert body["items"] == [] and body["total"] == 0
        assert body["needs_full_scan"] is False

    def test_list_dismiss_undismiss(self, admin_client, dupe_pair):
        body = admin_client.get("/api/v1/duplicates").get_json()
        assert body["total"] == 1 and body["page"] == 1
        group = body["items"][0]
        assert group["title"] == "Emma" and group["author"] == "Jane Austen" and group["count"] == 2
        assert {b["id"] for b in group["books"]} == {3, dupe_pair}
        assert all(b["authors"] == ["Jane Austen"] for b in group["books"])
        group_hash = group["group_hash"]

        resp = admin_client.post("/api/v1/duplicates/{}/dismiss".format(group_hash))
        assert resp.status_code == 200
        assert resp.get_json() == {"group_hash": group_hash, "dismissed": True, "already_dismissed": False,
                                   "count": 0}
        again = admin_client.post("/api/v1/duplicates/{}/dismiss".format(group_hash)).get_json()
        assert again["already_dismissed"] is True
        assert admin_client.get("/api/v1/duplicates").get_json()["total"] == 0

        resp = admin_client.delete("/api/v1/duplicates/{}/dismiss".format(group_hash))
        assert resp.get_json()["was_dismissed"] is True and resp.get_json()["count"] == 1
        assert admin_client.get("/api/v1/duplicates").get_json()["total"] == 1
        assert admin_client.post("/api/v1/duplicates/not-a-hash/dismiss").status_code == 400

    def test_list_shows_converted_formats(self, admin_client, dupe_pair):
        from cwa_db import CWA_DB
        db = CWA_DB()
        db.format_origin_set(dupe_pair, "EPUB", "MOBI")
        try:
            group = admin_client.get("/api/v1/duplicates").get_json()["items"][0]
            by_id = {b["id"]: b for b in group["books"]}
            assert by_id[dupe_pair]["format_origins"] == {"EPUB": "MOBI"}
            assert by_id[3]["format_origins"] == {}
        finally:
            db.format_origin_clear(dupe_pair)

    def test_dismissal_is_per_user(self, client, dup_editor, dupe_pair):
        login(client, "admin")
        group_hash = client.get("/api/v1/duplicates").get_json()["items"][0]["group_hash"]
        client.post("/api/v1/duplicates/{}/dismiss".format(group_hash))
        client.post("/api/v1/auth/logout")
        login(client, dup_editor)
        assert client.get("/api/v1/duplicates").get_json()["total"] == 1

    def test_resolve_dry_run(self, admin_client, dupe_pair, monkeypatch):
        from cps import duplicates
        # Book 3 has no file on disk here, and a copy without files is never the one kept.
        monkeypatch.setattr(duplicates, "_has_files", lambda book: book.id == 3)
        resp = admin_client.post("/api/v1/duplicates/resolve", json={"strategy": "oldest"})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["dry_run"] is True and body["success"] is True
        assert body["resolved_count"] == 1 and body["deleted_count"] == 1
        preview = body["preview"][0]
        assert preview["kept_book_id"] == 3 and preview["deleted_book_ids"] == [dupe_pair]
        from cps import calibre_db, db
        assert calibre_db.session.query(db.Books).filter(db.Books.id == dupe_pair).first() is not None

        none = admin_client.post("/api/v1/duplicates/resolve", json={"group_hashes": ["0" * 32]}).get_json()
        assert none["resolved_count"] == 0
        assert admin_client.post("/api/v1/duplicates/resolve", json={"strategy": "rm -rf"}).status_code == 400
        assert admin_client.post("/api/v1/duplicates/resolve", json={"dry_run": "no"}).status_code == 400

    def test_scan_queues_task(self, admin_client, monkeypatch):
        from cps import cwa_functions
        from cps.services.worker import WorkerThread
        queued = []
        monkeypatch.setattr(WorkerThread, "add", lambda user, task, hidden=False: queued.append((user, task)))
        resp = admin_client.post("/api/v1/duplicates/scan")
        assert resp.status_code == 202, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["queued"] is True and body["task_id"]
        assert len(queued) == 1 and queued[0][0] == "admin"
        assert queued[0][1].__class__.__name__ == "TaskDuplicateScan" and queued[0][1].full_scan is True

        monkeypatch.setattr(cwa_functions, "_duplicate_full_scan_running", lambda: True)
        body = admin_client.post("/api/v1/duplicates/scan").get_json()
        assert body == {"queued": False, "already_running": True}
        assert len(queued) == 1
        _rebuild_duplicate_index()

    def test_scan_without_worker_does_not_scan_inline(self, admin_client, monkeypatch):
        from cps.services.worker import WorkerThread

        def refuse(*a, **k):
            raise RuntimeError("worker down")
        monkeypatch.setattr(WorkerThread, "add", refuse)
        resp = admin_client.post("/api/v1/duplicates/scan")
        assert resp.status_code == 503
        assert resp.get_json()["error"]["code"] == "scan_unavailable"
        _rebuild_duplicate_index()


@pytest.fixture
def scheduled_rows(api_app):
    """A future auto-send, Convert Library run and EPUB Fixer run, plus one already dispatched."""
    from cwa_db import CWA_DB
    db = CWA_DB()
    soon = "2999-01-01T10:00:00Z"
    ids = {
        "auto_send": db.scheduled_add_autosend(1, 1, "2999-01-01T09:00:00Z", "admin", "Dune"),
        "convert_library": db.scheduled_add_job("convert_library", soon, username="admin", title="Convert Library"),
        "epub_fixer": db.scheduled_add_job("epub_fixer", "2999-01-01T11:00:00Z", username="admin",
                                           title="EPUB Fixer"),
        "dispatched": db.scheduled_add_job("epub_fixer", soon, username="admin", title="EPUB Fixer"),
    }
    db.scheduled_mark_dispatched(ids["dispatched"])
    yield ids
    db.cur.execute("DELETE FROM cwa_scheduled_jobs WHERE id IN ({})".format(",".join("?" * len(ids))),
                   list(ids.values()))
    db.con.commit()


@pytest.mark.unit
class TestScheduledJobs:
    def test_access(self, client, scheduled_rows):
        assert client.get("/api/v1/cwa/scheduled-jobs").status_code == 401
        cancel = "/api/v1/cwa/scheduled-jobs/{}/cancel".format(scheduled_rows["epub_fixer"])
        assert client.post(cancel).status_code == 401
        login(client, "reader")
        assert client.get("/api/v1/cwa/scheduled-jobs").status_code == 403
        assert client.post(cancel).status_code == 403
        from cwa_db import CWA_DB
        assert CWA_DB().scheduled_get_by_id(scheduled_rows["epub_fixer"])["state"] == "scheduled"

    def test_list_and_cancel(self, admin_client, scheduled_rows, cwa, monkeypatch):
        removed = []
        monkeypatch.setattr(cwa, "BackgroundScheduler",
                            lambda: SimpleNamespace(remove_job=lambda job_id: removed.append(job_id)))
        from cwa_db import CWA_DB
        CWA_DB().scheduled_update_job_id(scheduled_rows["convert_library"], "aps-123")

        body = admin_client.get("/api/v1/cwa/scheduled-jobs").get_json()
        mine = [i for i in body["items"] if i["id"] in scheduled_rows.values()]
        assert [i["job_type"] for i in mine] == ["auto_send", "convert_library", "epub_fixer"]
        assert mine[0]["book_id"] == 1 and mine[0]["title"] == "Dune" and mine[0]["state"] == "scheduled"
        assert set(body["duplicate_scan"]) == {"next_run", "debounce_pending", "running"}

        resp = admin_client.post("/api/v1/cwa/scheduled-jobs/{}/cancel".format(scheduled_rows["convert_library"]))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert resp.get_json()["state"] == "cancelled" and resp.get_json()["job_type"] == "convert_library"
        assert removed == ["aps-123"]
        assert CWA_DB().scheduled_get_by_id(scheduled_rows["convert_library"])["state"] == "cancelled"
        ids = {i["id"] for i in admin_client.get("/api/v1/cwa/scheduled-jobs").get_json()["items"]}
        assert scheduled_rows["convert_library"] not in ids and scheduled_rows["epub_fixer"] in ids

        again = admin_client.post("/api/v1/cwa/scheduled-jobs/{}/cancel".format(scheduled_rows["convert_library"]))
        assert again.status_code == 409 and again.get_json()["error"]["code"] == "not_cancellable"
        assert admin_client.post("/api/v1/cwa/scheduled-jobs/{}/cancel".format(
            scheduled_rows["dispatched"])).status_code == 409
        assert admin_client.post("/api/v1/cwa/scheduled-jobs/999999999/cancel").status_code == 404

    def test_csrf_enforced(self, admin_client, csrf_enabled, scheduled_rows):
        url = "/api/v1/cwa/scheduled-jobs/{}/cancel".format(scheduled_rows["epub_fixer"])
        resp = admin_client.post(url)
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "bad_request"
        token = admin_client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
        assert admin_client.post(url, headers={"X-CSRFToken": token}).status_code == 200


@pytest.fixture(scope="module")
def fix_editor(api_app):
    """Edit rights but no admin, and the "Private" tag hidden like reader's."""
    from cps import constants, ub
    if not ub.session.query(ub.User).filter(ub.User.name == "fixeditor").first():
        _add_user(ub, "fixeditor", denied_tags="Private",
                  role=constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_EDIT)
    return "fixeditor"


@pytest.fixture
def dune_epub(api_app):
    """Dune's EPUB on disk (the seeded library has only metadata)."""
    from cps import config
    folder = os.path.join(config.get_book_path(), "Frank Herbert", "Dune (1)")
    path = os.path.join(folder, "Dune.epub")
    existed = os.path.exists(path)
    if not existed:
        os.makedirs(folder, exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"x" * 10)
    yield path
    if not existed:
        os.remove(path)


@pytest.mark.unit
class TestBookEpubFixer:
    @pytest.fixture
    def runs(self, cwa, monkeypatch):
        runs = []
        monkeypatch.setattr(cwa, "start_epub_fixer_for_file", runs.append)
        return runs

    def test_access(self, client, runs, dune_epub):
        assert client.post("/api/v1/books/1/epub-fixer").status_code == 401
        login(client, "reader")
        resp = client.post("/api/v1/books/1/epub-fixer")
        assert resp.status_code == 403 and resp.get_json()["error"]["code"] == "forbidden"
        assert runs == []

    def test_editor_runs_fixer(self, client, fix_editor, runs, dune_epub):
        login(client, fix_editor)
        resp = client.post("/api/v1/books/1/epub-fixer")
        assert resp.status_code == 202, resp.get_data(as_text=True)
        body = resp.get_json()
        assert body["started"] is True and body["book_id"] == 1 and body["format"] == "EPUB" and body["message"]
        assert runs == [dune_epub]

    def test_errors(self, client, fix_editor, runs, dune_epub):
        login(client, fix_editor)
        # Hidden by the user's tag filter, and missing: both 404.
        for book_id in (5, 999):
            resp = client.post("/api/v1/books/{}/epub-fixer".format(book_id))
            assert resp.status_code == 404 and resp.get_json()["error"]["code"] == "not_found"
        resp = client.post("/api/v1/books/4/epub-fixer")  # PDF only
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "no_epub"
        resp = client.post("/api/v1/books/3/epub-fixer")  # EPUB in metadata, no file on disk
        assert resp.status_code == 404 and resp.get_json()["error"]["code"] == "file_not_found"
        assert runs == []

    def test_subprocess_gets_the_file(self, admin_client, cwa, monkeypatch, dune_epub, tmp_path):
        """The real launcher, with the subprocess and the kill watcher replaced."""
        launched = []

        class FakeProcess:
            def terminate(self):
                pass
        monkeypatch.setattr(cwa.subprocess, "Popen", lambda args: launched.append(args) or FakeProcess())
        monkeypatch.setattr(cwa, "kill_epub_fixer", lambda q: None)
        monkeypatch.setattr(cwa, "EPUB_FIXER_LOG", str(tmp_path / "epub-fixer.log"))
        threads = []
        real_thread = cwa.Thread

        def tracking_thread(*a, **k):
            t = real_thread(*a, **k)
            threads.append(t)
            return t
        monkeypatch.setattr(cwa, "Thread", tracking_thread)
        assert admin_client.post("/api/v1/books/1/epub-fixer").status_code == 202
        for t in threads:
            t.join(5)
        assert len(launched) == 1 and launched[0][-2:] == ["--input_file", dune_epub]


def test_turning_on_koreader_sync_fingerprints_the_library_at_once(admin_client):
    """The checksums used to come only after a restart, so books copied to a device by hand
    weren't recognised until then."""
    from cps.services import task_jobs
    store = task_jobs.store()

    def queued():
        return [j for j in store.list(kind="checksum_backfill", limit=50) if j.state == "queued"]

    def turn(on):
        response = admin_client.patch("/api/v1/cwa/settings", json={"koreader_sync_enabled": on})
        assert response.status_code == 200, response.get_data(as_text=True)

    def forget():
        store.con.execute("DELETE FROM cwa_jobs WHERE kind = 'checksum_backfill'")

    turn(False)
    forget()
    try:
        turn(True)
        assert [j.lane for j in queued()] == ["writer"]
        turn(True)  # saving the settings again starts nothing new
        assert len(queued()) == 1
    finally:
        turn(False)
        forget()
