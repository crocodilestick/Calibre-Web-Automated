# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The addresses the ingest scripts post to must exist in the web app. When one was deleted
with the classic pages, every ingest ended in a follow-up that failed and retried for ever."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
POSTED = re.compile(r"""(?:_post_internal_endpoint|get_internal_api_url)\(\s*["'](/[^"']+)["']""")


def test_every_internal_endpoint_the_scripts_call_has_a_route():
    called = {path for script in (ROOT / "scripts").glob("*.py") for path in POSTED.findall(script.read_text())}
    assert "/cwa-internal/reconnect-db" in called  # the pattern still matches the scripts
    source = (ROOT / "cps" / "cwa_functions.py").read_text()
    routes = set(re.findall(r"""@cwa_internal\.route\(["']([^"']+)["']""", source))
    assert called <= routes


def test_follow_up_completes_when_the_web_app_answers(monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import cwa_db
    import ingest_processor
    posted, invalidated = [], []
    monkeypatch.setattr(ingest_processor, "_post_internal_endpoint", lambda path: posted.append(path) or True)
    monkeypatch.setattr(cwa_db, "CWA_DB", lambda: type("Db", (), {
        "invalidate_duplicate_cache": lambda self: invalidated.append(1) or True})())
    assert ingest_processor.run_post_batch_follow_up() == 0
    assert invalidated and posted == ["/cwa-internal/reconnect-db", "/cwa-internal/queue-duplicate-scan"]
