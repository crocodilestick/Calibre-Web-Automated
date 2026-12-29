# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The Dockerfile deletes the Google API files CWA doesn't use. 5.0.0 deleted Gmail's too, so
signing in to Gmail and sending through it failed with "name: oauth2 version: v2"."""

import re
import shlex
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
FOLDER = "/lsiopy/lib/python3.13/site-packages/googleapiclient/discovery_cache/documents"


def _cleanup_command():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8").replace("\\\n", " ")
    return re.search(r"find " + re.escape(FOLDER) + r".*?-delete", text).group(0)


def _gmail_services():
    source = (ROOT / "cps" / "services" / "gmail.py").read_text(encoding="utf-8")
    return {f"{name}.{version}.json" for name, version in
            re.findall(r"build\((?:serviceName=)?'(\w+)',\s*(?:version=)?'(\w+)'", source)}


def test_the_image_keeps_the_google_files_cwa_uses(tmp_path):
    used = _gmail_services() | {"drive.v2.json"}  # PyDrive2 asks for drive v2
    assert used == {"gmail.v1.json", "oauth2.v2.json", "drive.v2.json"}
    for name in used | {"youtube.v3.json", "gmailpostmastertools.v1.json"}:
        (tmp_path / name).write_text("{}")
    subprocess.run([str(tmp_path) if part == FOLDER else part for part in shlex.split(_cleanup_command())],
                   check=True)
    assert {p.name for p in tmp_path.iterdir()} == used
