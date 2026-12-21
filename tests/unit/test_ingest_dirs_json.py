# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Regression tests for parsing ingest_folder from compact or spaced dirs.json."""

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_SCRIPT = REPO_ROOT / "root" / "etc" / "s6-overlay" / "s6-rc.d" / "cwa-ingest-service" / "run"


def _bash_exe():
    for candidate in (r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash")):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def _run_parse(dirs_json_content: str | None, tmp_path: Path) -> str:
    bash = _bash_exe()
    if bash is None:
        pytest.skip("bash not available")
    dirs_file = tmp_path / "dirs.json"
    if dirs_json_content is not None:
        dirs_file.write_text(dirs_json_content, encoding="utf-8")

    # Convert paths to forward slashes for Git Bash compatibility on Windows and Linux
    run_posix = RUN_SCRIPT.as_posix()
    dirs_posix = dirs_file.as_posix()
    script = (
        f'export CWA_INGEST_SERVICE_TEST_MODE=1\n'
        f'export WATCH_FOLDER=/tmp/test-watch\n'
        f'export CWA_INGEST_PROCESSING_DIR="{(tmp_path / "proc").as_posix()}"\n'
        f'export CWA_INGEST_RECENT_DIR="{(tmp_path / "recent").as_posix()}"\n'
        f'export CWA_INGEST_RETRY_QUEUE="{(tmp_path / "retry").as_posix()}"\n'
        f'export CWA_INGEST_STATUS_FILE="{(tmp_path / "status").as_posix()}"\n'
        f'source "{run_posix}" >/dev/null\n'
        f'read_ingest_folder_from_dirs_json "{dirs_posix}"\n'
    )
    res = subprocess.run([bash, "-c", script], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr
    return res.stdout.strip()


def test_parses_compact_dirs_json_without_space_after_colon(tmp_path):
    """Stock dirs.json uses compact '"ingest_folder":"/cwa-book-ingest"' when
    DISABLE_LIBRARY_AUTOMOUNT=true skips auto_library.py's json.dump() rewrite."""
    compact = (
        '{\n'
        '    "ingest_folder":"/cwa-book-ingest",\n'
        '    "calibre_library_dir":"/calibre-library",\n'
        '    "tmp_conversion_dir":"/config/.cwa_conversion_tmp"\n'
        '}\n'
    )
    assert _run_parse(compact, tmp_path) == "/cwa-book-ingest"


def test_parses_spaced_dirs_json(tmp_path):
    spaced = '{"ingest_folder": "/custom/ingest path", "calibre_library_dir": "/calibre-library"}\n'
    assert _run_parse(spaced, tmp_path) == "/custom/ingest path"


def test_missing_dirs_json_returns_empty_for_default_fallback(tmp_path):
    assert _run_parse(None, tmp_path) == ""


def test_parses_unicode_escape_and_sets_watch_folder_without_env_override(tmp_path):
    bash = _bash_exe()
    if bash is None:
        pytest.skip("bash not available")
    dirs_file = tmp_path / "dirs.json"
    dirs_file.write_text('{"ingest_folder":"/ingest/caf\\u00e9"}\n', encoding="utf-8")
    run_posix = RUN_SCRIPT.as_posix()
    dirs_posix = dirs_file.as_posix()
    script = (
        f'export CWA_INGEST_SERVICE_TEST_MODE=1\n'
        f'unset WATCH_FOLDER\n'
        f'export CWA_DIRS_JSON="{dirs_posix}"\n'
        f'export CWA_INGEST_PROCESSING_DIR="{(tmp_path / "proc").as_posix()}"\n'
        f'export CWA_INGEST_RECENT_DIR="{(tmp_path / "recent").as_posix()}"\n'
        f'export CWA_INGEST_RETRY_QUEUE="{(tmp_path / "retry").as_posix()}"\n'
        f'export CWA_INGEST_STATUS_FILE="{(tmp_path / "status").as_posix()}"\n'
        f'source "{run_posix}" >/dev/null\n'
        f'printf "%s" "$WATCH_FOLDER"\n'
    )
    res = subprocess.run([bash, "-c", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert res.returncode == 0, res.stderr
    assert res.stdout == "/ingest/café"
