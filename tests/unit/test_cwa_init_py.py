# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""scripts/cwa_init.py, the Python port of the cwa-init oneshot: the same cases
as test_cwa_init_ownership.py (which runs the bash version), plus the files,
folders, locks, theme, versions and the shipped app.db fallback."""

import json
import logging
import os
import sqlite3
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_init  # noqa: E402

pytestmark = pytest.mark.unit


def _exe(path, content="#!/bin/sh\n"):
    path.write_text(content)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def box(tmp_path):
    for d in ("config", "app/cps/cache", "calibre-library", "cwa-book-ingest", "usr/bin", "calibre", "release", "tmp"):
        (tmp_path / d).mkdir(parents=True)
    for tool in ("kepubify", "ebook-convert", "calibredb"):
        _exe(tmp_path / "usr" / "bin" / tool)
    (tmp_path / "app" / "dirs.json").write_text(json.dumps({
        "ingest_folder": f"{tmp_path}/cwa-book-ingest",
        "calibre_library_dir": f"{tmp_path}/calibre-library",
        "tmp_conversion_dir": f"{tmp_path}/config/.cwa_conversion_tmp",
    }))
    con = sqlite3.connect(tmp_path / "config" / "app.db")
    con.execute("CREATE TABLE settings (config_kepubifypath TEXT, config_converterpath TEXT, "
                "config_binariesdir TEXT, config_theme INTEGER)")
    con.execute("INSERT INTO settings VALUES ('', '', '', 0)")
    con.execute("CREATE TABLE user (id INTEGER, theme INTEGER)")
    con.execute("INSERT INTO user VALUES (1, 0)")
    con.commit()
    con.close()
    return tmp_path


class Boot:
    def __init__(self, tmp, uid=911, fail_on=None, **kw):
        self.calls = []
        self.fail_on = fail_on

        def chown(path, recursive):
            self.calls.append(("R " if recursive else "  ") + path)
            return not (self.fail_on and self.fail_on in path)
        self.ctx = cwa_init.Ctx(config=str(tmp / "config"), app=str(tmp / "app"),
                                library=str(tmp / "calibre-library"), calibre_dir=str(tmp / "calibre"),
                                usr_bin=str(tmp / "usr" / "bin"), release_dir=str(tmp / "release"),
                                tmp=str(tmp / "tmp"), uid=uid, gid=uid, chown=chown, **kw)

    def ownership(self):
        cwa_init.decide_ownership_pass(self.ctx)
        cwa_init.first_ownership(self.ctx)
        cwa_init.required_dirs(self.ctx)
        cwa_init.final_ownership(self.ctx)
        return self

    def recursive(self, suffix):
        return [c for c in self.calls if c.startswith("R ") and c.endswith(suffix)]

    def plain(self, suffix):
        return [c for c in self.calls if c.startswith("  ") and c.endswith(suffix)]


def test_first_boot_runs_full_pass_and_records_owner(box):
    b = Boot(box).ownership()
    assert b.recursive("/calibre-library") and b.recursive("/cwa-book-ingest") and b.recursive("/config")
    assert (box / "config" / ".cwa_ownership").read_text().strip() == "911:911"


def test_second_boot_skips_volumes_but_fixes_app(box):
    Boot(box).ownership()
    b = Boot(box).ownership()
    assert not b.recursive("/calibre-library") and not b.recursive("/cwa-book-ingest")
    assert b.recursive("/app")
    assert b.plain("/config") and b.plain("/cwa-book-ingest")   # the folders stay writable


def test_puid_change_runs_pass_again(box):
    Boot(box).ownership()
    b = Boot(box, uid=1000).ownership()
    assert b.recursive("/calibre-library")
    assert (box / "config" / ".cwa_ownership").read_text().strip() == "1000:1000"


def test_fix_ownership_always_and_never(box):
    Boot(box).ownership()
    assert Boot(box, fix_mode="always").ownership().recursive("/calibre-library")
    (box / "config" / ".cwa_ownership").unlink()
    assert not Boot(box, fix_mode="never").ownership().recursive("/calibre-library")
    assert not (box / "config" / ".cwa_ownership").exists()


def test_network_share_mode_skips_volumes(box):
    b = Boot(box, network_share=True).ownership()
    assert not b.recursive("/calibre-library") and not b.recursive("/config")
    assert not b.recursive("/cwa-book-ingest") and not b.plain("/cwa-book-ingest")
    assert b.recursive("/app")


def test_network_share_mode_hands_over_the_calibre_folder_root_made(box, monkeypatch):
    """A new install made it as root, and calibredb couldn't import: PDFs ended up in failed/."""
    base = box / "config" / ".config" / "calibre"
    (base / "plugins").mkdir(parents=True)
    (base / "global.py.json").write_text("{}")
    (base / "mine.json").write_text("{}")
    lstat = os.lstat

    def owners(path, **kw):
        st = lstat(path, **kw)
        return os.stat_result((*st[:4], 1000 if str(path).endswith("mine.json") else 0, *st[5:10]))

    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(os, "lstat", owners)
    b = Boot(box, network_share=True)
    cwa_init.calibre_settings_ownership(b.ctx)
    assert sorted(b.calls) == sorted(f"  {p}" for p in (base, base / "global.py.json", base / "plugins"))


def test_network_share_mode_keeps_existing_folder_owners(box):
    (box / "config" / "log_archive").mkdir()
    b = Boot(box, network_share=True).ownership()
    assert not b.plain("/log_archive")              # existed: owner kept (#1531)
    assert b.plain("/processed_books/converted")    # created now: owned by the app user


def test_network_share_mode_hands_over_new_files_and_parent_folders(box):
    b = Boot(box, network_share=True)
    for _ in range(2):
        cwa_init.small_files(b.ctx)
        cwa_init.required_dirs(b.ctx)
    for new in ("client_secrets.json", "user_profiles.json", "processed_books", ".config", ".config/calibre"):
        assert len(b.plain(f"/config/{new}")) == 1, new   # when made, not on the next start


@pytest.mark.parametrize("refused", [False, True])
def test_network_share_mode_hands_over_a_new_library(tmp_path, monkeypatch, capsys, refused):
    """Left to root, metadata.db was read-only for the app and no book could be imported."""
    import pwd
    import types
    import auto_library
    calls = []

    def chown(path, uid, gid):
        calls.append((path, uid, gid))
        if refused:
            raise PermissionError(1, "Operation not permitted")

    monkeypatch.setenv("NETWORK_SHARE_MODE", "true")
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(os, "chown", chown)
    monkeypatch.setattr(pwd, "getpwnam", lambda _name: types.SimpleNamespace(pw_uid=911, pw_gid=911))
    (tmp_path / "empty.db").write_bytes(b"")
    lib = auto_library.AutoLibrary()
    lib.library_dir, lib.empty_metadb = str(tmp_path), str(tmp_path / "empty.db")
    lib.make_new_library()
    assert calls == [(str(tmp_path / "metadata.db"), 911, 911)]
    assert ("Could not set ownership" in capsys.readouterr().out) == refused


def test_failed_chown_is_not_recorded(box):
    Boot(box, fail_on="calibre-library").ownership()
    assert not (box / "config" / ".cwa_ownership").exists()


def test_boot_leaves_binary_columns_alone(box, monkeypatch):
    """calibre, kepubify and unrar are detected by the web app on every use; booting
    must not write paths into app.db (a stale converter path once hid calibre)."""
    for name in ("setup_imagemagick", "auto_library", "qt6_compat",
                 "calibre_binaries"):
        monkeypatch.setattr(cwa_init, name, lambda ctx: True)
    monkeypatch.setattr(cwa_init, "verify_environment", lambda ctx: True)
    boot = Boot(box)
    con = sqlite3.connect(box / "config" / "app.db")
    con.execute("UPDATE settings SET config_kepubifypath = '/old/kepubify', "
                "config_converterpath = '/usr/bin/ebook-convert', config_binariesdir = '/elsewhere'")
    con.commit()
    con.close()
    assert cwa_init.run_all(boot.ctx) == 0
    con = sqlite3.connect(box / "config" / "app.db")
    row = con.execute("SELECT config_kepubifypath, config_converterpath, config_binariesdir FROM settings").fetchone()
    con.close()
    assert row == ("/old/kepubify", "/usr/bin/ebook-convert", "/elsewhere")
    assert not hasattr(cwa_init, "fix_binary_settings")


def test_files_folders_and_locks(box):
    for name in ("ingest_processor.lock", "cover_enforcer.lock", "keep.lock"):
        (box / "tmp" / name).write_text("")
    b = Boot(box)
    cwa_init.small_files(b.ctx)
    cwa_init.decide_ownership_pass(b.ctx)
    cwa_init.required_dirs(b.ctx)
    assert cwa_init.remove_stale_locks(b.ctx) == 2
    assert (box / "tmp" / "keep.lock").exists()
    assert json.loads((box / "config" / "client_secrets.json").read_text()) == {}
    assert json.loads((box / "config" / "user_profiles.json").read_text()) == {}
    for d in ("processed_books/converted", "processed_books/duplicates", "log_archive", ".cwa_conversion_tmp",
              ".config/calibre/plugins"):
        assert (box / "config" / d).is_dir(), d


def test_dark_theme_is_forced(box):
    cwa_init.force_dark_theme(Boot(box).ctx)
    con = sqlite3.connect(box / "config" / "app.db")
    assert con.execute("SELECT config_theme FROM settings").fetchone() == (1,)
    assert con.execute("SELECT theme FROM user").fetchone() == (1,)
    con.close()


def test_missing_app_db_falls_back_to_the_shipped_one(box):
    (box / "config" / "app.db").unlink()
    (box / "app" / "empty_library").mkdir()
    sqlite3.connect(box / "app" / "empty_library" / "app.db").close()
    (box / "app" / "cps.py").write_text("raise SystemExit(1)\n")   # cps.py -d fails
    cwa_init.create_app_db(Boot(box).ctx)
    assert (box / "config" / "app.db").exists()


def test_essential_folder_missing_stops_the_start(box):
    (box / "calibre").rmdir()
    assert cwa_init.run_all(Boot(box).ctx) == 1


def test_ingest_state_files_are_handed_over(box):
    (box / "config" / "cwa_ingest_status").write_text("idle")
    b = Boot(box, uid=os.getuid() + 1)
    cwa_init.ingest_state_ownership(b.ctx)
    assert b.plain("/cwa_ingest_status")


def test_ingest_folder_comes_from_env_then_old_dirs_json_then_default(box, monkeypatch):
    monkeypatch.delenv("CWA_INGEST_DIR", raising=False)
    monkeypatch.delenv("WATCH_FOLDER", raising=False)
    assert Boot(box).ctx.ingest == f"{box}/cwa-book-ingest"           # the old file, still honoured
    monkeypatch.setenv("CWA_INGEST_DIR", "/from-env")
    assert Boot(box).ctx.ingest == "/from-env"
    monkeypatch.delenv("CWA_INGEST_DIR")
    (box / "app" / "dirs.json").unlink()
    assert Boot(box).ctx.ingest == cwa_init.paths.DEFAULT_INGEST_DIR


def test_dirs_json_notice_names_the_env_vars(box, caplog):
    import logging
    caplog.set_level(logging.WARNING)
    cwa_init.dirs_json_notice(Boot(box).ctx)
    text = caplog.text
    assert "dirs.json is deprecated" in text
    assert f"CWA_INGEST_DIR={box}/cwa-book-ingest" in text
    assert "CWA_TMP_DIR" not in text          # the conversion folder is the default one
    caplog.clear()
    (box / "app" / "dirs.json").unlink()
    cwa_init.dirs_json_notice(Boot(box).ctx)
    assert caplog.text == ""
