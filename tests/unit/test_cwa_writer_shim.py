# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""scripts/cwa_writer.py: the scripts' way to the library writer."""

import os
import sys

import pytest

pytestmark = pytest.mark.unit

SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "..", "scripts")


@pytest.fixture
def shim(monkeypatch):
    monkeypatch.syspath_prepend(os.path.abspath(SCRIPTS))
    import cwa_writer
    return cwa_writer


def test_scripts_always_get_a_calibredb_writer(shim, tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_LIBRARY_WRITER", "cache")
    writer = shim.library_writer(tmp_path / "lib-a", dict(os.environ))
    assert type(writer).__name__ == "CalibredbWriter"


def test_one_writer_module_per_process(shim):
    import cwa_ingest_batch
    assert cwa_ingest_batch.writer_module() is shim.writer
    assert shim.WriterError is shim.writer.WriterError
