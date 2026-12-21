# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Unit tests for watch_fallback.py argument validation."""

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import watch_fallback


def test_watch_fallback_rejects_non_positive_interval(tmp_path, capsys):
    rc = watch_fallback.main(["--path", str(tmp_path), "--interval", "0"])
    assert rc == 2
    assert "--interval must be > 0" in capsys.readouterr().err


def test_watch_fallback_rejects_negative_interval(tmp_path, capsys):
    rc = watch_fallback.main(["--path", str(tmp_path), "--interval", "-1"])
    assert rc == 2
    assert "--interval must be > 0" in capsys.readouterr().err


def test_watch_fallback_rejects_negative_stabilize(tmp_path, capsys):
    rc = watch_fallback.main(["--path", str(tmp_path), "--stabilize", "-0.5"])
    assert rc == 2
    assert "--stabilize must be >= 0" in capsys.readouterr().err
