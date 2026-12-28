# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""`cps.py -d` and `cps.py -s user:pass` do their job and exit.

cwa-init runs `cps.py -d` on first boot to create app.db. Under gunicorn the dry run
exited the worker, the arbiter started another, and first boot never finished.
"""

import os
import subprocess
import sys

import pytest

from cps.main import _one_shot_command

pytestmark = pytest.mark.unit

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.mark.parametrize("argv,expected", [
    (["-d"], True),
    (["-p", "/config/app.db", "-d"], True),
    (["-ld"], True),
    (["-s", "admin:pw"], True),
    (["-sadmin:pw"], True),
    ([], False),
    (["-p", "/data/app.db"], False),
    (["-l", "-r"], False),
    (["-i", "::"], False),
])
def test_one_shot_detection(argv, expected):
    assert _one_shot_command(argv) is expected


def test_dry_run_exits_and_creates_app_db(tmp_path):
    env = dict(os.environ, CWA_SERVER="gunicorn", CALIBRE_DBPATH=str(tmp_path))
    proc = subprocess.run(
        [sys.executable, os.path.join(ROOT, "cps.py"), "-d",
         "-p", str(tmp_path / "app.db"), "-g", str(tmp_path / "gdrive.db")],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert (tmp_path / "app.db").exists()
    assert "Booting worker" not in proc.stdout + proc.stderr
