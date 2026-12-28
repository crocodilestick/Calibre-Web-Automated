# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""As root, calibre's Qt WebEngine (EPUB to PDF) needs --no-sandbox (#1247)."""

from unittest.mock import patch

import pytest

from cps import paths

pytestmark = pytest.mark.unit


def test_root_gets_no_sandbox_once():
    with patch.object(paths.os, "geteuid", return_value=0):
        env = paths.calibre_env({"QTWEBENGINE_CHROMIUM_FLAGS": "--disable-gpu"})
        assert env["QTWEBENGINE_CHROMIUM_FLAGS"] == "--disable-gpu --no-sandbox"
        assert paths.calibre_env(env)["QTWEBENGINE_CHROMIUM_FLAGS"] == "--disable-gpu --no-sandbox"
    assert env["HOME"] == paths.config_dir()


def test_calibres_own_disable_gpu_is_kept():
    # The variable replaces calibre's own arguments, --disable-gpu among them. Without it,
    # EPUB to PDF aborts on a machine without a GPU, which is most servers.
    with patch.object(paths.os, "geteuid", return_value=0):
        assert paths.calibre_env({})["QTWEBENGINE_CHROMIUM_FLAGS"] == "--no-sandbox --disable-gpu"
    with patch.object(paths.os, "geteuid", return_value=911):
        env = paths.calibre_env({"QTWEBENGINE_CHROMIUM_FLAGS": "--no-sandbox"})
        assert env["QTWEBENGINE_CHROMIUM_FLAGS"] == "--no-sandbox --disable-gpu"


def test_non_root_keeps_the_sandbox():
    with patch.object(paths.os, "geteuid", return_value=911):
        assert "QTWEBENGINE_CHROMIUM_FLAGS" not in paths.calibre_env({})
