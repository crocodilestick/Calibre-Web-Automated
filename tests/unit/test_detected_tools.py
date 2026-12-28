# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""calibre, kepubify and unar/unrar are detected on every read, never stored.

The old settings (config_binariesdir, config_converterpath, config_kepubifypath,
config_rarfile_location) let the converter path drift away from the binaries folder:
on the preview KEPUB conversion for Kobo was skipped without a word (2026-12-21).
"""

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cps import config_sql
from cps import paths as cwa_paths

pytestmark = pytest.mark.unit


def _exe(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return str(path)


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    for var in ("CWA_CALIBRE_DIR", "CWA_KEPUBIFY_PATH", "CWA_UNRAR_PATH"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty-path"))
    monkeypatch.setenv("CWA_CALIBRE_INSTALL_DIR", str(tmp_path / "cwa-calibre"))
    monkeypatch.setattr(cwa_paths, "CALIBRE_DIRS", (str(tmp_path / "app-calibre"),))
    monkeypatch.setattr(cwa_paths, "KEPUBIFY_PATHS", (str(tmp_path / "usr-bin" / "kepubify"),))
    monkeypatch.setattr(cwa_paths, "RAR_DIRS", (str(tmp_path / "usr-bin"),))
    return tmp_path


def _config(tmp_path, **stored):
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    session = sessionmaker(bind=engine)()
    config_sql.load_configuration(session, Fernet.generate_key())
    row = session.query(config_sql._Settings).first()
    for k, v in stored.items():
        setattr(row, k, v)
    row.config_logfile = ""  # stdout
    session.commit()
    conf = config_sql.ConfigSQL()
    conf._session = session
    conf._settings = None
    conf._fernet = Fernet(Fernet.generate_key())
    conf.load()
    return conf, session


def test_stale_converter_path_is_ignored(isolated):
    """The preview case: saved folder /config/.calibre/calibre, saved converter
    /usr/bin/ebook-convert (gone). The converter now always sits beside calibredb."""
    tmp = isolated
    real = tmp / "config" / ".calibre" / "calibre"
    _exe(real / "calibredb")
    conv = _exe(real / "ebook-convert")
    conf, _ = _config(tmp, config_binariesdir=str(real),
                      config_converterpath="/usr/bin/ebook-convert-gone")
    assert conf.config_binariesdir == str(real)
    assert conf.config_converterpath == conv


def test_detection_beats_saved_values_and_picks_up_new_installs(isolated):
    tmp = isolated
    conf, _ = _config(tmp, config_binariesdir="/nowhere", config_kepubifypath="/nowhere/kepubify",
                      config_rarfile_location="/nowhere/unrar")
    assert (conf.config_binariesdir, conf.config_converterpath,
            conf.config_kepubifypath, conf.config_rarfile_location) == ("", "", "", "")
    # `cwa install-calibre` while CWA runs: seen at the next read, no restart, no setting
    _exe(tmp / "cwa-calibre" / "calibredb")
    conv = _exe(tmp / "cwa-calibre" / "ebook-convert")
    kepubify = _exe(tmp / "usr-bin" / "kepubify")
    unrar = _exe(tmp / "usr-bin" / "unrar")
    assert conf.config_converterpath == conv
    assert conf.config_kepubifypath == kepubify
    assert conf.config_rarfile_location == unrar


def test_saving_other_settings_keeps_the_old_columns(isolated):
    """The columns stay in app.db untouched (a downgrade still finds its values)."""
    tmp = isolated
    conf, session = _config(tmp, config_binariesdir="/old/calibre")
    conf.config_calibre = "--some-option"
    conf.save()
    row = session.query(config_sql._Settings).first()
    session.refresh(row)
    assert row.config_binariesdir == "/old/calibre"
    assert row.config_calibre == "--some-option"
    with pytest.raises(AttributeError):
        conf.config_binariesdir = "/typed/in"
    assert "config_binariesdir" not in conf.to_dict()


def test_kepub_needs_kepubify_or_calibre(isolated):
    """A pip install has calibre but no kepubify: Kobo still gets KEPUB, made by calibre."""
    from cps import helper
    tmp = isolated
    conf, _ = _config(tmp)
    import cps
    real = cps.config
    try:
        helper.config = conf
        assert not helper.kepub_available()
        _exe(tmp / "cwa-calibre" / "calibredb")
        conv = tmp / "cwa-calibre" / "ebook-convert"
        conv.parent.mkdir(parents=True, exist_ok=True)
        # an old calibre (a distro package, say) cannot write KEPUB
        conv.write_text("#!/bin/sh\necho 'ebook-convert.py (calibre 6.13.0)'\n")
        conv.chmod(0o755)
        assert not helper.kepub_available()
        import os, time
        conv.write_text("#!/bin/sh\necho 'ebook-convert.py (calibre 9.21.0)'\n")
        os.utime(conv, (time.time() + 5, time.time() + 5))   # a new binary: cache refreshed
        assert helper.kepub_available()
    finally:
        helper.config = real


def test_a_deliberate_saved_calibre_is_named_once_in_the_log(isolated, caplog):
    tmp = isolated
    custom = tmp / "my-calibre"
    _exe(custom / "calibredb")
    _exe(tmp / "app-calibre" / "calibredb")
    config_sql._saved_calibre_warned.clear()
    caplog.set_level("WARNING")
    conf, _ = _config(tmp, config_binariesdir=str(custom))
    assert conf.config_binariesdir == str(tmp / "app-calibre")
    assert f"CWA_CALIBRE_DIR={custom}" in caplog.text
    caplog.clear()
    conf.load()
    assert "CWA_CALIBRE_DIR" not in caplog.text   # once per process
