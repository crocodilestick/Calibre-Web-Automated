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


@pytest.mark.parametrize("bad_interval", ["0", "-1", "nan", "inf", "-inf"])
def test_watch_fallback_rejects_invalid_interval(tmp_path, capsys, bad_interval):
    rc = watch_fallback.main(["--path", str(tmp_path), f"--interval={bad_interval}"])
    assert rc == 2
    assert "--interval must be finite and > 0" in capsys.readouterr().err


@pytest.mark.parametrize("bad_stabilize", ["-0.5", "nan", "inf", "-inf"])
def test_watch_fallback_rejects_invalid_stabilize(tmp_path, capsys, bad_stabilize):
    rc = watch_fallback.main(["--path", str(tmp_path), f"--stabilize={bad_stabilize}"])
    assert rc == 2
    assert "--stabilize must be finite and >= 0" in capsys.readouterr().err
