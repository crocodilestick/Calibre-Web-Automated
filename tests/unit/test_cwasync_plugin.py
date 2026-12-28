# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Runs the KOReader plugin's Lua unit tests (koreader/tests/*_spec.lua) when LuaJIT is installed."""

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "koreader" / "plugins" / "cwasync.koplugin"


@pytest.mark.skipif(shutil.which("luajit") is None and shutil.which("lua5.1") is None,
                    reason="needs luajit or lua5.1")
@pytest.mark.parametrize("spec, passed", [("cwasync_spec.lua", "all lua tests passed"),
                                          ("cwahighlights_spec.lua", "all highlight tests passed"),
                                          ("cwalibrary_spec.lua", "all library tests passed"),
                                          ("cwacard_spec.lua", "all card tests passed"),
                                          ("cwadark_spec.lua", "all dark tests passed"),
                                          ("cwadress_spec.lua", "all window tests passed"),
                                          ("cwalook_spec.lua", "all look tests passed"),
                                          ("cwanightshelf_spec.lua", "all night shelf tests passed"),
                                          ("cwapairing_spec.lua", "all pairing tests passed"),
                                          ("cwatimes_spec.lua", "all reading time tests passed"),
                                          ("cwaupdate_spec.lua", "all update tests passed"),
                                          ("cwazenos_spec.lua", "all ZenOS tests passed")])
def test_cwasync_plugin_spec(tmp_path, spec, passed):
    lua = shutil.which("luajit") or shutil.which("lua5.1")
    # The device fixture's times are Central European, as KOReader wrote them.
    done = subprocess.run([lua, str(ROOT / "koreader" / "tests" / spec), str(PLUGIN)],
                          env={"CWASYNC_SPEC_DIR": str(tmp_path), "PATH": "/usr/bin:/bin", "TZ": "Europe/Berlin"},
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    assert passed in done.stdout


def test_plugin_has_no_progress_code_of_its_own():
    """Progress belongs to KOReader's Progress sync now; the plugin only pairs."""
    main = (PLUGIN / "main.lua").read_text(encoding="utf-8")
    assert "/syncs/progress" not in main
    assert not (PLUGIN / "CWASyncClient.lua").exists()


def test_the_marker_matches_the_server():
    """The plugin knows a placeholder by the name of a file the server puts in it."""
    from cps.progress_syncing.placeholder import MARKER
    assert 'L.MARKER = "{}"'.format(MARKER) in (PLUGIN / "cwalibrary.lua").read_text(encoding="utf-8")
