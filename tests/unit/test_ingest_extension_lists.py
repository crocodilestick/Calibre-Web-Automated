# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Both ingest watchers pick up every format the ingest processor can import (#1626)."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


def _processor_formats():
    src = (ROOT / "scripts" / "ingest_processor.py").read_text()
    books = re.search(r"self\.supported_book_formats = \{(.*?)\}", src, re.S).group(1)
    audio = re.search(r"self\.supported_audiobook_formats = \{(.*?)\}", src, re.S).group(1)
    return set(re.findall(r"'([\w-]+)'", books + audio))


def test_worker_watcher_covers_every_processor_format():
    src = (ROOT / "scripts" / "cwa_ingest_jobs.py").read_text()
    block = re.search(r"SUPPORTED_EXTENSIONS = frozenset\((.*?)\.split\(\)\)", src, re.S).group(1)
    watched = set(" ".join(re.findall(r'"([^"]*)"', block)).split())
    assert _processor_formats() <= watched


def test_legacy_watcher_covers_every_processor_format():
    run = (ROOT / "root/etc/s6-overlay/s6-rc.d/cwa-ingest-service/run").read_text()
    regex = re.search(r"SUPPORTED_EXT_REGEX='\\.\((.*?)\)\$'", run).group(1)
    assert _processor_formats() <= set(regex.split("|"))
