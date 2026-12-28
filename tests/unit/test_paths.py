# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cps/paths.py: resolution order, Docker defaults, and the scripts shim."""

import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]

ENV_VARS = (
    "CWA_CONFIG_DIR", "CALIBRE_DBPATH", "CWA_DB_PATH", "CWA_APP_DB_PATH",
    "CWA_LIBRARY_DIR", "CWA_INGEST_DIR", "WATCH_FOLDER", "CWA_TMP_DIR",
    "CWA_STATE_DIR", "CWA_RUNTIME_DIR", "CWA_DIRS_JSON", "CWA_CALIBRE_DIR",
    "CWA_KEPUBIFY_PATH", "CWA_RELEASE_DIR", "CWA_UNRAR_PATH", "CWA_CALIBRE_INSTALL_DIR",
)


def _load_paths():
    spec = importlib.util.spec_from_file_location("paths_under_test", ROOT / "cps" / "paths.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def paths(monkeypatch, tmp_path):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    # No dirs.json unless a test writes one
    monkeypatch.setenv("CWA_DIRS_JSON", str(tmp_path / "missing-dirs.json"))
    return _load_paths()


def _write_app_db(path, library):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE settings (config_calibre_dir TEXT)")
    con.execute("INSERT INTO settings VALUES (?)", (library,))
    con.commit()
    con.close()


def test_docker_defaults_match_old_literals(paths):
    assert paths.config_dir() == "/config"
    assert paths.app_db_path() == "/config/app.db"
    assert paths.cwa_db_path() == "/config/cwa.db"
    assert paths.processed_books_dir("failed") == "/config/processed_books/failed"
    assert paths.ingest_dir() == "/cwa-book-ingest"
    assert paths.library_mount_dir() == "/calibre-library"
    assert paths.release_file("CWA_RELEASE") == "/app/CWA_RELEASE"


def test_no_dirs_json_is_shipped_and_defaults_match_the_old_one(monkeypatch, paths):
    assert not (ROOT / "dirs.json").exists()
    monkeypatch.setenv("CWA_DIRS_JSON", str(ROOT / "dirs.json"))
    assert paths.ingest_dir() == "/cwa-book-ingest"
    assert paths.conversion_tmp_dir() == "/config/.cwa_conversion_tmp"
    assert paths.library_dir() == "/calibre-library"


def test_config_dir_env_and_aliases(monkeypatch, paths, tmp_path):
    monkeypatch.setenv("CALIBRE_DBPATH", "/old")
    assert paths.config_dir() == "/old"
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    assert paths.config_dir() == str(tmp_path)
    assert paths.app_db_path() == str(tmp_path / "app.db")
    monkeypatch.setenv("CWA_DB_PATH", "/elsewhere")
    assert paths.cwa_db_path() == "/elsewhere/cwa.db"


def test_library_order_env_then_app_db_then_dirs_json(monkeypatch, paths, tmp_path):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    dirs = tmp_path / "dirs.json"
    dirs.write_text(json.dumps({"calibre_library_dir": "/from-dirs-json"}))
    monkeypatch.setenv("CWA_DIRS_JSON", str(dirs))
    assert paths.library_dir() == "/from-dirs-json"

    _write_app_db(tmp_path / "app.db", "/from-app-db")
    assert paths.library_dir() == "/from-app-db"
    assert paths.metadata_db_path() == "/from-app-db/metadata.db"

    monkeypatch.setenv("CWA_LIBRARY_DIR", "/from-env")
    assert paths.library_dir() == "/from-env"
    assert paths.library_mount_dir() == "/from-env"


def test_unreadable_app_db_falls_through(monkeypatch, paths, tmp_path):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    (tmp_path / "app.db").write_text("not a database")
    assert paths.library_dir() == "/calibre-library"


def test_ingest_dir_env_and_watch_folder_alias(monkeypatch, paths):
    monkeypatch.setenv("WATCH_FOLDER", "/watched")
    assert paths.ingest_dir() == "/watched"
    monkeypatch.setenv("CWA_INGEST_DIR", "/ingest")
    assert paths.ingest_dir() == "/ingest"


def test_state_dir_outside_docker_goes_under_config(monkeypatch, paths, tmp_path):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(paths, "in_docker_layout", lambda: False)
    assert paths.state_dir() == str(tmp_path / ".cwa")
    assert paths.metadata_change_logs_dir() == str(tmp_path / ".cwa" / "metadata_change_logs")


def test_state_dir_in_docker_layout_keeps_app(monkeypatch, paths):
    monkeypatch.setattr(paths, "in_docker_layout", lambda: True)
    assert paths.state_dir() == "/app"


def test_runtime_dir(monkeypatch, paths, tmp_path):
    monkeypatch.setenv("CWA_RUNTIME_DIR", str(tmp_path))
    assert paths.runtime_path("x.lock") == str(tmp_path / "x.lock")


def test_calibre_bin(monkeypatch, paths, tmp_path):
    monkeypatch.setenv("CWA_CALIBRE_DIR", str(tmp_path))
    assert paths.calibre_bin("ebook-convert") == str(tmp_path / "ebook-convert")
    monkeypatch.delenv("CWA_CALIBRE_DIR")
    monkeypatch.setenv("PATH", str(tmp_path))
    tool = tmp_path / "ebook-polish"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    assert paths.calibre_bin("ebook-polish") == str(tool)
    monkeypatch.setenv("CWA_KEPUBIFY_PATH", "/opt/kepubify")
    assert paths.tool_bin("kepubify", "CWA_KEPUBIFY_PATH") == "/opt/kepubify"


def _exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return str(path)


@pytest.fixture
def no_tools(monkeypatch, paths, tmp_path):
    """Nothing on PATH, no known install places: each test adds what it needs."""
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    monkeypatch.setenv("CWA_CALIBRE_INSTALL_DIR", str(tmp_path / "cwa-calibre"))
    monkeypatch.setattr(paths, "CALIBRE_DIRS", (str(tmp_path / "app-calibre"),))
    monkeypatch.setattr(paths, "KEPUBIFY_PATHS", (str(tmp_path / "usr-bin" / "kepubify"),))
    monkeypatch.setattr(paths, "RAR_DIRS", (str(tmp_path / "usr-bin"),))
    return paths


def test_calibre_dir_detection_order(no_tools, monkeypatch, tmp_path):
    paths = no_tools
    assert paths.calibre_dir() == "" and paths.find_calibre_tool("ebook-convert") == ""
    _exe(tmp_path / "app-calibre" / "calibredb")
    _exe(tmp_path / "app-calibre" / "ebook-convert")
    assert paths.calibre_dir() == str(tmp_path / "app-calibre")
    # what `cwa install-calibre` unpacked beats the image's copy
    _exe(tmp_path / "cwa-calibre" / "calibredb")
    _exe(tmp_path / "cwa-calibre" / "ebook-convert")
    assert paths.calibre_dir() == str(tmp_path / "cwa-calibre")
    # PATH beats both, and the converter comes from the same folder as calibredb
    _exe(tmp_path / "onpath" / "calibredb")
    conv = _exe(tmp_path / "onpath" / "ebook-convert")
    monkeypatch.setenv("PATH", str(tmp_path / "onpath"))
    assert paths.calibre_dir() == str(tmp_path / "onpath")
    assert paths.find_calibre_tool("ebook-convert") == conv
    monkeypatch.setenv("CWA_CALIBRE_DIR", "/forced")
    assert paths.calibre_dir() == "/forced"


def test_stale_saved_calibre_folder_never_wins(no_tools, tmp_path):
    """The preview bug (2026-12-21): a saved folder pointed somewhere else than the
    saved converter, and KEPUB conversion was skipped without a word."""
    paths = no_tools
    legacy = tmp_path / "old-calibre"
    _exe(legacy / "calibredb")
    conv = _exe(legacy / "ebook-convert")
    # nothing else found: the saved folder keeps an odd upgrade working
    assert paths.calibre_dir(str(legacy)) == str(legacy)
    assert paths.find_calibre_tool("ebook-convert", str(legacy)) == conv
    # a broken saved folder is ignored
    assert paths.calibre_dir(str(tmp_path / "gone")) == ""
    # a working calibre found by detection wins over the saved folder
    _exe(tmp_path / "app-calibre" / "calibredb")
    _exe(tmp_path / "app-calibre" / "ebook-convert")
    assert paths.calibre_dir(str(legacy)) == str(tmp_path / "app-calibre")
    assert paths.find_calibre_tool("ebook-convert", str(legacy)) == str(tmp_path / "app-calibre" / "ebook-convert")


def test_kepubify_and_rar_tool(no_tools, monkeypatch, tmp_path):
    paths = no_tools
    assert paths.kepubify_path() == "" and paths.rar_tool_path() == ""
    assert paths.tool_bin("kepubify", "CWA_KEPUBIFY_PATH") == "kepubify"
    legacy = _exe(tmp_path / "old" / "kepubify-linux-64bit")
    assert paths.kepubify_path(legacy) == legacy
    image = _exe(tmp_path / "usr-bin" / "kepubify")
    assert paths.kepubify_path(legacy) == image
    unrar = _exe(tmp_path / "usr-bin" / "unrar")
    assert paths.rar_tool_path() == unrar
    unar = _exe(tmp_path / "onpath" / "unar")
    monkeypatch.setenv("PATH", str(tmp_path / "onpath"))
    assert paths.rar_tool_path() == unar          # on PATH beats the usual places
    unrar = _exe(tmp_path / "onpath" / "unrar")
    assert paths.rar_tool_path() == unrar         # unrar first: unar breaks on RAR5 comics
    monkeypatch.setenv("CWA_UNRAR_PATH", "/x/unrar")
    monkeypatch.setenv("CWA_KEPUBIFY_PATH", "/x/kepubify")
    assert paths.rar_tool_path() == "/x/unrar" and paths.kepubify_path() == "/x/kepubify"


def test_scripts_shim_does_not_import_cps():
    code = (
        "import sys; sys.path.insert(0, %r); "
        "from cwa_paths import paths; "
        "assert 'cps' not in sys.modules, sorted(m for m in sys.modules if m.startswith('cps')); "
        "assert 'flask' not in sys.modules; "
        "print(paths.config_dir())"
    ) % str(ROOT / "scripts")
    env = {k: v for k, v in os.environ.items() if k not in ENV_VARS}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
    assert out.stdout.strip() == "/config"


def test_ingest_processor_never_chowns():
    """Ingest runs as the app user; a recursive chown per file only walked the library."""
    source = (ROOT / "scripts" / "ingest_processor.py").read_text()
    assert "chown" not in source
    assert "set_library_permissions" not in source


def test_convert_library_never_chowns():
    source = (ROOT / "scripts" / "convert_library.py").read_text()
    assert "chown" not in source


# Literals that must come from cps/paths.py. Files still being reworked by the
# freeze-fix plan (editbooks, helper, admin, kobo, search_metadata, db, api/*)
# are listed so new literals elsewhere still fail; remove entries as they move.
PATH_LITERAL = re.compile(r"""['"](/config(/[^'"]*)?|/calibre-library(/[^'"]*)?|/cwa-book-ingest(/[^'"]*)?|/app/calibre-web-automated[^'"]*)['"]""")
ALLOWED = {
    "cps/paths.py",
    "cps/editbooks.py", "cps/helper.py", "cps/admin.py", "cps/kobo.py",
    "cps/search_metadata.py", "cps/db.py", "cps/__init__.py",
}
ALLOWED_PREFIXES = ("cps/api/",)


def test_no_new_hardcoded_paths():
    offenders = []
    for base in ("cps", "scripts"):
        for path in (ROOT / base).rglob("*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if rel in ALLOWED or rel.startswith(ALLOWED_PREFIXES) or "/static/" in rel:
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                stripped = line.strip()
                if stripped.startswith("#") or "help=" in line:
                    continue
                if PATH_LITERAL.search(line):
                    offenders.append(f"{rel}:{lineno}: {stripped}")
    assert not offenders, "Use cps/paths.py instead of:\n" + "\n".join(offenders)
