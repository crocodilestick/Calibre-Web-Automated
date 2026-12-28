# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""An app.db the app user can't open must be reported as such, not as "not found, it will
be created" (#1504: NFS /config with mismatched ID mapping)."""

import pytest

from cps import ub

pytestmark = pytest.mark.unit


def test_permission_denied_names_the_cause(monkeypatch, tmp_path):
    path = str(tmp_path / "app.db")

    def denied(_p, *a, **k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(ub.os, "stat", denied)
    reason = ub._app_db_unreadable_reason(path)
    assert "may not open it" in reason and "ID mapping" in reason


def test_missing_in_a_writable_folder_is_a_fresh_install(tmp_path):
    assert ub._app_db_unreadable_reason(str(tmp_path / "app.db")) is None


def test_missing_in_a_read_only_folder_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(ub.os, "access", lambda *_a, **_k: False)
    reason = ub._app_db_unreadable_reason(str(tmp_path / "app.db"))
    assert "not writable" in reason


def test_healthcheck_logs_an_error_not_the_fresh_install_warning(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(ub, "_app_db_unreadable_reason", lambda _p: "app.db exists but nope")
    monkeypatch.setattr(ub.log, "error", lambda msg, *a: seen.append(("error", msg)))
    monkeypatch.setattr(ub.log, "warning", lambda msg, *a: seen.append(("warning", msg)))
    ub._healthcheck_app_db(str(tmp_path / "app.db"))
    assert seen == [("error", "app.db exists but nope")]
