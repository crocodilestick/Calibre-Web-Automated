# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests verifying cover_enforcer skips book-dir resolution when disabled."""

import importlib
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def _import_cover_enforcer():
    if "cover_enforcer" in sys.modules:
        return sys.modules["cover_enforcer"]
    lock_file = os.path.join(tempfile.gettempdir(), "cover_enforcer.lock")
    if os.path.exists(lock_file):
        os.remove(lock_file)
    return importlib.import_module("cover_enforcer")


def test_disabled_enforcer_skips_book_dir_resolution_and_deletes_log(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()

    logs_dir = tmp_path / "metadata_change_logs"
    logs_dir.mkdir()
    log_name = "20261220120000-42.json"
    log_file = logs_dir / log_name
    log_file.write_text(json.dumps({"title": "Sample: Book", "authors": "Author"}), encoding="utf-8")

    monkeypatch.setattr(ce, "change_logs_dir", str(logs_dir))
    monkeypatch.setattr(sys, "argv", ["cover_enforcer.py", "--log", log_name])

    deleted = []
    dir_lookup_called = False

    class FakeEnforcer:
        def __init__(self, args):
            self.args = args
            self.enforcer_on = False

        def read_log(self, auto=True, log_path="None"):
            return {"book_id": "42", "title": "Sample: Book", "authors": "Author"}

        def select_latest_log_for_book(self, book_id, current_log_path=None):
            return current_log_path

        def get_book_dir_from_log(self, log_info):
            nonlocal dir_lookup_called
            dir_lookup_called = True
            raise AssertionError("get_book_dir_from_log must not run when enforcer is disabled")

        def enforce_cover(self, book_dir):
            raise AssertionError("enforce_cover must not run when enforcer is disabled")

        def delete_log(self, auto=True, log_path="None"):
            deleted.append((auto, log_path))

    monkeypatch.setattr(ce, "Enforcer", FakeEnforcer)

    with pytest.raises(SystemExit) as exc:
        ce.main()

    assert exc.value.code == 0
    assert not dir_lookup_called
    assert len(deleted) == 1
