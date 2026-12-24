# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""User Calibre plugins during ingest (ACSM / DRM, issues #243 and #1372).

Reproduced on the stock image with the harmless plugins in
tests/fixtures/calibre_test_plugins.py:

* an EPUB that is still DRM-protected was imported and reported as a success;
* an .acsm with no loaded ACSM plugin failed with only a Calibre traceback
  and "None" as the error;
* plugin zips dropped in the plugins folder without customize.py.json were
  silently not loaded.
"""

import importlib
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests" / "fixtures"))

import calibre_plugins  # noqa: E402
import calibre_test_plugins as kit  # noqa: E402


@pytest.fixture
def ingest_processor(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    return importlib.import_module("ingest_processor")


# --- discovery / registration -------------------------------------------------

def _calibre_dir(tmp_path, registered=(), disabled=(), zips=(), customization=None):
    cfg = tmp_path / "calibre"
    plugins = cfg / "plugins"
    plugins.mkdir(parents=True)
    for name in zips:
        kit.build_plugin_zip(plugins / f"{name}.zip", "# test\n")
    if registered or disabled or customization is not None:
        (cfg / "customize.py.json").write_text(json.dumps({
            # Desktop-style paths: Calibre falls back to plugins/<name>.zip.
            "plugins": {n: f"/Users/someone/Library/Preferences/calibre/plugins/{n}.zip" for n in registered},
            "disabled_plugins": {"__class__": "set", "__value__": list(disabled)},
            "plugin_customization": customization or {},
        }))
    return cfg


def test_report_is_silent_when_no_plugins_are_set_up(tmp_path):
    assert calibre_plugins.plugin_registration_report(str(_calibre_dir(tmp_path))) == []
    assert calibre_plugins.plugin_registration_report(str(tmp_path / "missing")) == []


def test_report_lists_enabled_disabled_missing_and_unregistered(tmp_path):
    cfg = _calibre_dir(
        tmp_path,
        registered=("ACSM Input", "DeDRM", "Gone"),
        disabled=("DeDRM",),
        zips=("ACSM Input", "DeDRM", "Dropped In"),
    )
    report = "\n".join(calibre_plugins.plugin_registration_report(str(cfg)))
    assert "ACSM Input: enabled" in report
    assert "DeDRM: disabled" in report
    assert "Gone: MISSING zip" in report
    assert "not registered, Calibre will not load: Dropped In" in report
    assert "calibre-customize -a" in report


def test_report_never_logs_plugin_settings_or_host_paths(tmp_path):
    cfg = _calibre_dir(tmp_path, registered=("DeDRM",), zips=("DeDRM",),
                       customization={"DeDRM": "secret-key-material"})
    report = "\n".join(calibre_plugins.plugin_registration_report(str(cfg)))
    assert "secret-key-material" not in report
    assert "/Users/someone" not in report


def test_report_flags_unreadable_customize_json(tmp_path):
    cfg = _calibre_dir(tmp_path, zips=("DeDRM",))
    (cfg / "customize.py.json").write_text("{not json")
    (line,) = calibre_plugins.plugin_registration_report(str(cfg))
    assert "could not be read" in line


def test_report_is_the_same_after_a_restart(tmp_path):
    # Registration lives in /config, so a restart re-reads the same state.
    cfg = _calibre_dir(tmp_path, registered=("ACSM Input",), zips=("ACSM Input",))
    first = calibre_plugins.plugin_registration_report(str(cfg))
    assert calibre_plugins.plugin_registration_report(str(cfg)) == first


def test_config_dir_honours_calibre_variable(monkeypatch):
    monkeypatch.delenv("CALIBRE_CONFIG_DIRECTORY", raising=False)
    assert calibre_plugins.calibre_config_dir() == "/config/.config/calibre"
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", "/elsewhere")
    assert calibre_plugins.calibre_config_dir() == "/elsewhere"


def test_test_plugins_are_well_formed(tmp_path):
    for build in (kit.build_probe_plugin, kit.build_fake_acsm_plugin):
        with zipfile.ZipFile(build(tmp_path)) as z:
            compile(z.read("__init__.py"), "__init__.py", "exec")


# --- DRM detection ------------------------------------------------------------

def test_clean_epub_has_no_drm(tmp_path):
    path = tmp_path / "clean.epub"
    kit.write_epub(str(path), "Clean")
    assert calibre_plugins.epub_drm_scheme(str(path)) is None


def test_locked_epub_is_detected(tmp_path):
    path = tmp_path / "locked.epub"
    kit.write_epub(str(path), "Locked", locked=True)
    assert calibre_plugins.epub_drm_scheme(str(path)) == "Adobe ADEPT"


def _epub_with(tmp_path, entries):
    path = tmp_path / "x.epub"
    kit.write_epub(str(path), "X")
    with zipfile.ZipFile(path, "a") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return str(path)


def _encryption(algorithm):
    return (f'<encryption><EncryptedData><EncryptionMethod Algorithm="{algorithm}"/>'
            '</EncryptedData></encryption>')


def test_font_obfuscation_only_is_not_drm(tmp_path):
    path = _epub_with(tmp_path, {
        "META-INF/encryption.xml": _encryption("http://www.idpf.org/2008/embedding"),
    })
    assert calibre_plugins.epub_drm_scheme(path) is None


def test_leftover_rights_xml_without_encryption_is_not_drm(tmp_path):
    path = _epub_with(tmp_path, {"META-INF/rights.xml": "<rights/>"})
    assert calibre_plugins.epub_drm_scheme(path) is None


def test_unknown_encryption_is_drm(tmp_path):
    path = _epub_with(tmp_path, {
        "META-INF/encryption.xml": _encryption("http://www.w3.org/2001/04/xmlenc#aes256-cbc"),
    })
    assert calibre_plugins.epub_drm_scheme(path) == "unknown"


def test_not_a_zip_is_left_to_calibre(tmp_path):
    path = tmp_path / "junk.epub"
    path.write_bytes(b"not a zip")
    assert calibre_plugins.epub_drm_scheme(str(path)) is None


@pytest.mark.parametrize("value,expected", [
    (None, False), ("", False), ("false", False), ("0", False),
    ("true", True), ("1", True), ("YES", True), ("on", True),
])
def test_reject_drm_is_opt_in(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("CWA_INGEST_REJECT_DRM", raising=False)
    else:
        monkeypatch.setenv("CWA_INGEST_REJECT_DRM", value)
    assert calibre_plugins.reject_drm_enabled() is expected


# --- error messages -----------------------------------------------------------

def test_acsm_without_plugin_is_explained():
    msg = calibre_plugins.explain_conversion_failure(
        "acsm", "ValueError: No plugin to handle input format: acsm")
    assert "Adobe loan tokens" in msg and "customize.py.json" in msg


def test_drm_error_is_explained():
    msg = calibre_plugins.explain_conversion_failure("acsm", "calibre.ebooks.DRMError: x.epub")
    assert "DRM-protected" in msg and "KOReader" in msg


def test_other_failures_are_not_guessed_at():
    assert calibre_plugins.explain_conversion_failure("pdf", "some other error") is None


# --- invocation: convert_book -------------------------------------------------

def _bare_processor(ingest_processor, tmp_path, filename):
    """A NewBookProcessor without __init__, wired to tmp_path."""
    nbp = object.__new__(ingest_processor.NewBookProcessor)
    nbp.filepath = str(tmp_path / "ingest" / filename)
    nbp.filename = filename
    nbp.input_format = Path(filename).suffix[1:].lower()
    nbp.target_format = "epub"
    nbp.tmp_conversion_dir = str(tmp_path / "tmp") + "/"
    nbp.calibre_env = {}
    nbp.cwa_settings = {"auto_backup_conversions": False}
    nbp.backups = []
    nbp.backup = lambda path, backup_type: nbp.backups.append((path, backup_type))
    nbp.last_added_book_id = None
    nbp.last_import_rejected = False
    return nbp


def test_convert_failure_without_acsm_plugin_is_explained_and_kept(ingest_processor, tmp_path, monkeypatch, capsys):
    nbp = _bare_processor(ingest_processor, tmp_path, "Loan.acsm")

    def fake_run(cmd, **kwargs):
        assert cmd[0] == "ebook-convert"
        assert kwargs["stderr"] == subprocess.PIPE
        return subprocess.CompletedProcess(cmd, 1, stderr="ValueError: No plugin to handle input format: acsm\n")

    monkeypatch.setattr(ingest_processor.subprocess, "run", fake_run)
    ok, out = nbp.convert_book()
    captured = capsys.readouterr()

    assert (ok, out) == (False, "")
    assert nbp.backups == [(nbp.filepath, "failed")]
    assert "No plugin to handle input format" in captured.err  # Calibre's own error still shown
    assert "Adobe loan tokens" in captured.out
    assert "kept the original" in captured.out.lower()
    assert "\nNone\n" not in captured.out


def test_convert_success_runs_plugins_through_ebook_convert(ingest_processor, tmp_path, monkeypatch):
    nbp = _bare_processor(ingest_processor, tmp_path, "Loan.acsm")
    entries = []
    nbp.db = type("DB", (), {"conversion_add_entry": lambda self, *a: entries.append(a)})()
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs["env"]))
        return subprocess.CompletedProcess(cmd, 0, stderr="")

    monkeypatch.setattr(ingest_processor.subprocess, "run", fake_run)
    ok, out = nbp.convert_book()
    assert ok and out.endswith("Loan.epub")
    assert calls[0][0][:2] == ["ebook-convert", nbp.filepath]
    assert calls[0][1] is nbp.calibre_env  # same env (HOME=/config) that loads user plugins
    assert nbp.backups == []


# --- success / failure after import -------------------------------------------

def _library_with_book(tmp_path, locked, fmt="EPUB", book_id=1):
    lib = tmp_path / "library"
    db = lib / "metadata.db"
    folder = lib / "Author" / f"Book ({book_id})"
    folder.mkdir(parents=True)
    kit.write_epub(str(folder / f"Book - Author.{fmt.lower()}"), "Book", locked=locked)
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE IF NOT EXISTS books (id INTEGER PRIMARY KEY, path TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS data (book INTEGER, format TEXT, name TEXT)")
        con.execute("INSERT INTO books VALUES (?, ?)", (book_id, f"Author/Book ({book_id})"))
        con.execute("INSERT INTO data VALUES (?, ?, 'Book - Author')", (book_id, fmt))
    return lib


def _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch):
    nbp = _bare_processor(ingest_processor, tmp_path, "Book.epub")
    Path(nbp.filepath).parent.mkdir(parents=True, exist_ok=True)
    Path(nbp.filepath).write_bytes(b"the user's original")
    failed = tmp_path / "failed"
    failed.mkdir()
    monkeypatch.setattr(ingest_processor, "backup_destinations", {"failed": str(failed)})
    nbp.failed_dir = failed
    nbp.library_dir = str(lib)
    nbp.metadata_db = str(lib / "metadata.db")
    nbp.last_added_book_id = 1
    nbp.pre_import_max_book_id = 0  # book 1 is a new record
    nbp.last_calibredb_stdout = "Added book ids: 1\n"
    calls = []
    monkeypatch.setattr(ingest_processor.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    return nbp, calls


def test_clean_import_is_not_touched(ingest_processor, tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    lib = _library_with_book(tmp_path, locked=False)
    nbp, calls = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)
    assert nbp._refuse_drm_locked_import() is False
    assert calls == [] and list(nbp.failed_dir.iterdir()) == [] and not nbp.last_import_rejected


def test_locked_import_only_warns_when_opt_in_is_off(ingest_processor, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("CWA_INGEST_REJECT_DRM", raising=False)
    lib = _library_with_book(tmp_path, locked=True)
    nbp, calls = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)
    assert nbp._refuse_drm_locked_import() is False
    assert calls == [] and list(nbp.failed_dir.iterdir()) == []
    out = capsys.readouterr().out
    assert "still DRM-protected: EPUB (Adobe ADEPT)" in out and "CWA_INGEST_REJECT_DRM=true" in out


@pytest.mark.parametrize("fmt", ["EPUB", "KEPUB"])
def test_locked_new_import_is_removed_and_original_kept(ingest_processor, tmp_path, monkeypatch, capsys, fmt):
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    lib = _library_with_book(tmp_path, locked=True, fmt=fmt)
    nbp, calls = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)
    assert nbp._refuse_drm_locked_import() is True
    assert calls == [["calibredb", "remove", "1", "--permanent", f"--library-path={lib}"]]
    assert (nbp.failed_dir / "Book.epub").read_bytes() == b"the user's original"
    assert nbp.last_import_rejected
    out = capsys.readouterr().out
    assert "removed it from the library" in out and "processed_books/failed/Book.epub" in out


def test_earlier_failed_copy_is_not_overwritten(ingest_processor, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    lib = _library_with_book(tmp_path, locked=True)
    nbp, _ = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)
    (nbp.failed_dir / "Book.epub").write_bytes(b"an earlier book")
    assert nbp._refuse_drm_locked_import() is True
    assert (nbp.failed_dir / "Book.epub").read_bytes() == b"an earlier book"
    assert (nbp.failed_dir / "Book (1).epub").read_bytes() == b"the user's original"


@pytest.mark.parametrize("failed_dest", ["missing", "unwritable"])
def test_nothing_is_removed_when_the_original_cannot_be_kept(ingest_processor, tmp_path, monkeypatch, capsys,
                                                             failed_dest):
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    lib = _library_with_book(tmp_path, locked=True)
    nbp, calls = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)
    if failed_dest == "missing":
        monkeypatch.setattr(ingest_processor, "backup_destinations", {})
    else:
        def no_space(*a, **kw):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(ingest_processor.shutil, "copy2", no_space)
    assert nbp._refuse_drm_locked_import() is False
    assert calls == [] and not nbp.last_import_rejected
    assert "could not keep a copy of the original" in capsys.readouterr().out


@pytest.mark.parametrize("stdout,pre_max", [
    ("Merged book ids: 1\n", 0),                       # calibredb says merged
    ("Added book ids: 1\n", 1),                        # id not above the pre-import maximum
    ("Added book ids: 1\n", None),                     # pre-import maximum unknown
    ("", 0),                                           # id was guessed (no parseable output)
    ("path: Added book id: 1.epub\nAdded book ids: 21\n", 0),  # "1" only inside other text
])
def test_only_an_explicit_new_record_is_ever_removed(ingest_processor, tmp_path, monkeypatch, capsys,
                                                     stdout, pre_max):
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    lib = _library_with_book(tmp_path, locked=True)
    nbp, calls = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)
    nbp.last_calibredb_stdout = stdout
    nbp.pre_import_max_book_id = pre_max
    assert nbp._refuse_drm_locked_import() is False
    assert calls == [] and list(nbp.failed_dir.iterdir()) == [] and not nbp.last_import_rejected
    assert "CWA left it in the library because" in capsys.readouterr().out


def test_locked_format_merged_into_another_book_is_reported(ingest_processor, tmp_path, monkeypatch, capsys):
    # new_record mode can add a new record (1) and also merge into an existing book (2).
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    lib = _library_with_book(tmp_path, locked=True, book_id=1)
    _library_with_book(tmp_path, locked=True, book_id=2)
    nbp, calls = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)
    nbp.last_calibredb_stdout = "Added book ids: 1\nMerged book ids: 2\n"
    assert nbp._refuse_drm_locked_import() is True
    assert calls == [["calibredb", "remove", "1", "--permanent", f"--library-path={lib}"]]  # never book 2
    assert "existing book id 2" in capsys.readouterr().out


def test_failed_remove_is_reported(ingest_processor, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    lib = _library_with_book(tmp_path, locked=True)
    nbp, _ = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)

    def failing(cmd, **kw):
        raise subprocess.CalledProcessError(3, cmd)

    monkeypatch.setattr(ingest_processor.subprocess, "run", failing)
    assert nbp._refuse_drm_locked_import() is True
    assert "could not remove book id 1" in capsys.readouterr().out


def test_unknown_book_id_is_skipped(ingest_processor, tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    lib = _library_with_book(tmp_path, locked=True)
    nbp, calls = _processor_for_library(ingest_processor, tmp_path, lib, monkeypatch)
    nbp.last_added_book_id = None
    assert nbp._refuse_drm_locked_import() is False
    assert calls == []


# --- main(): a refused import is not followed by retaining the original -------

def test_refused_import_does_not_retain_original_onto_a_guessed_book(ingest_processor, tmp_path, monkeypatch):
    ingest = tmp_path / "ingest"
    ingest.mkdir()
    source = kit.write_fake_acsm(ingest / "Loan.acsm", "Loan", locked=True)
    events = []

    class Stub:
        def __init__(self, filepath):
            self.filepath, self.filename = filepath, os.path.basename(filepath)
            self.ingest_ignored_formats = []
            self.is_target_format = False
            self.auto_convert_on = self.can_convert = True
            self.input_format, self.target_format = "acsm", "epub"
            self.convert_ignored_formats, self.convert_retained_formats = [], ["acsm"]
            self.tmp_conversion_dir = str(tmp_path / "tmp")
            self.cwa_settings = {}
            self.last_added_book_id = 7
            self.last_import_was_duplicate = self.last_import_rejected = False

        def is_file_in_use(self, timeout=None):
            return True

        def is_supported_audiobook(self):
            return False

        def convert_book(self, end_format=None):
            return True, str(tmp_path / "Loan.epub")

        def add_book_to_library(self, path, *a):
            events.append("add")
            self.last_import_rejected = True

        def add_format_to_book(self, book_id, path):
            events.append("retain")

        def set_library_permissions(self):
            pass

        def delete_current_file(self):
            events.append("delete")

    monkeypatch.setattr(ingest_processor, "initialize_runtime", lambda: True)
    monkeypatch.setattr(ingest_processor, "NewBookProcessor", Stub)
    assert ingest_processor.main(str(source)) == 1  # refused: the service must not log a success
    assert events == ["add", "delete"]


# --- management API and opt-in startup registration --------------------------

class _FakeCalibre:
    """Stands in for calibre-customize / calibre-debug.

    Works on whichever config dir the call pins (the real one, or the
    throwaway one plugin_name_of() uses), like Calibre does.
    """

    def __init__(self, cfg):
        self.cfg, self.calls = Path(cfg), []

    def _data(self, cfg=None):
        p = Path(cfg or self.cfg) / "customize.py.json"
        return json.loads(p.read_text()) if p.exists() else {"plugins": {}, "disabled_plugins": {"__value__": []}}

    def _save(self, d, cfg=None):
        (Path(cfg or self.cfg) / "customize.py.json").write_text(json.dumps(d))

    def real_calls(self):
        return [(a, e) for a, e in self.calls if e["CALIBRE_CONFIG_DIRECTORY"] == str(self.cfg)]

    def __call__(self, args, env=None, **kw):
        self.calls.append((args, env))
        assert env["CALIBRE_OVERRIDE_LANG"] == "en"
        cfg = Path(env["CALIBRE_CONFIG_DIRECTORY"])
        d = self._data(cfg)
        if args[:2] == ["calibre-customize", "-a"]:
            with zipfile.ZipFile(args[2]) as z:
                src = z.read("__init__.py").decode()
            name = src.split("name = ", 1)[1].split("\n", 1)[0].strip("'\"")
            (cfg / "plugins").mkdir(parents=True, exist_ok=True)
            (cfg / "plugins" / f"{name}.zip").write_bytes(Path(args[2]).read_bytes())
            d["plugins"][name] = str(cfg / "plugins" / f"{name}.zip")
            self._save(d, cfg)
            return subprocess.CompletedProcess(args, 0, f"Plugin added: {name} (1, 0, 0)\n", "")
        opt, _, value = args[1].partition("=")
        if opt == "--remove-plugin":
            d["plugins"].pop(value); self._save(d, cfg)
        elif opt in ("--enable-plugin", "--disable-plugin"):
            dis = set(d["disabled_plugins"]["__value__"])
            (dis.discard if opt == "--enable-plugin" else dis.add)(value)
            d["disabled_plugins"]["__value__"] = sorted(dis); self._save(d, cfg)
        elif args[0] == "calibre-debug":
            dis = set(d["disabled_plugins"]["__value__"])
            out = [dict(name=n, version="1.0.0", type="File type", description="", enabled=n not in dis,
                        file_types=[]) for n in sorted(d["plugins"])]
            return subprocess.CompletedProcess(args, 0, "noise\nCWA_PLUGINS_JSON" + json.dumps(out) + "\n", "")
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def fake_calibre(tmp_path, monkeypatch):
    cfg = tmp_path / "calibre"
    (cfg / "plugins").mkdir(parents=True)
    fake = _FakeCalibre(cfg)
    monkeypatch.setattr(calibre_plugins.subprocess, "run", fake)
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(cfg))
    return fake


def test_sync_is_off_without_opt_in(fake_calibre, monkeypatch):
    monkeypatch.delenv("CWA_CALIBRE_PLUGINS", raising=False)
    kit.build_probe_plugin(fake_calibre.cfg / "plugins")
    assert calibre_plugins.sync_dropped_plugins() == []
    assert fake_calibre.calls == []


def test_sync_registers_dropped_zip_once_and_survives_restart(fake_calibre, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "true")
    plugins = fake_calibre.cfg / "plugins"
    kit.build_plugin_zip(plugins / "probe_v1_download.zip", kit._PROBE_SOURCE)
    lines = calibre_plugins.sync_dropped_plugins()
    assert lines == ["[calibre-plugins] Registered CWA Test Probe from probe_v1_download.zip"]
    # Calibre keeps plugins/<name>.zip; the identical renamed original is gone.
    assert sorted(os.listdir(plugins)) == ["CWA Test Probe.zip"]
    assert calibre_plugins.registered_plugin_names() == ["CWA Test Probe"]
    # Next start ("restart"): nothing new to register.
    assert calibre_plugins.sync_dropped_plugins() == []


def test_sync_keeps_a_bad_zip_and_reports_it(fake_calibre, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "1")
    bad = fake_calibre.cfg / "plugins" / "broken.zip"
    bad.write_bytes(b"not a zip")
    (line,) = calibre_plugins.sync_dropped_plugins()
    assert "Could not register broken.zip" in line and bad.exists()


def test_list_enable_disable_remove(fake_calibre, tmp_path):
    name = calibre_plugins.install_plugin_zip(str(kit.build_probe_plugin(tmp_path)))
    assert name == "CWA Test Probe"
    assert [p["enabled"] for p in calibre_plugins.list_user_plugins()] == [True]
    calibre_plugins.set_plugin_enabled(name, False)
    assert [p["enabled"] for p in calibre_plugins.list_user_plugins()] == [False]
    calibre_plugins.set_plugin_enabled(name, True)
    calibre_plugins.remove_plugin(name)
    assert calibre_plugins.list_user_plugins() == []


def test_actions_only_accept_registered_names(fake_calibre):
    for action in (lambda: calibre_plugins.set_plugin_enabled("--help", True),
                   lambda: calibre_plugins.remove_plugin("../../etc")):
        with pytest.raises(calibre_plugins.PluginError):
            action()
    assert fake_calibre.calls == []


def test_list_falls_back_when_calibre_cannot_load(fake_calibre, monkeypatch):
    fake_calibre._save({"plugins": {"Broken": "/x"}, "disabled_plugins": {"__value__": []}})
    monkeypatch.setattr(calibre_plugins.subprocess, "run",
                        lambda args, **kw: subprocess.CompletedProcess(args, 1, "", "Traceback"))
    (p,) = calibre_plugins.list_user_plugins()
    assert p["name"] == "Broken" and p["load_error"]


@pytest.mark.parametrize("entries,message", [
    ({"readme.txt": "x"}, "no __init__.py"),
    ({"__init__.py": "x", "../evil.py": "x"}, "unsafe paths"),
])
def test_zip_validation(tmp_path, entries, message):
    path = tmp_path / "p.zip"
    with zipfile.ZipFile(path, "w") as z:
        for n, d in entries.items():
            z.writestr(n, d)
    with pytest.raises(calibre_plugins.PluginError, match=message):
        calibre_plugins.validate_plugin_zip(str(path))


def test_oversized_zip_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(calibre_plugins, "MAX_PLUGIN_ZIP_BYTES", 10)
    with pytest.raises(calibre_plugins.PluginError, match="too large"):
        calibre_plugins.validate_plugin_zip(str(kit.build_probe_plugin(tmp_path)))


# --- review follow-ups ---------------------------------------------------------

def test_management_calls_force_english_calibre_output(fake_calibre, tmp_path):
    # A copied desktop config may set another language; "Plugin added:" must stay parseable.
    calibre_plugins.install_plugin_zip(str(kit.build_probe_plugin(tmp_path)))
    assert all(env["CALIBRE_OVERRIDE_LANG"] == "en" for _, env in fake_calibre.calls)


def test_name_with_parentheses_is_taken_whole(fake_calibre, tmp_path):
    zip_path = kit.build_plugin_zip(tmp_path / "x.zip", kit._PROBE_SOURCE.replace("CWA Test Probe", "My Plugin (2nd ed)"))
    assert calibre_plugins.install_plugin_zip(str(zip_path)) == "My Plugin (2nd ed)"


def test_reinstall_of_a_known_plugin_succeeds(fake_calibre, tmp_path):
    zip_path = str(kit.build_probe_plugin(tmp_path))
    assert calibre_plugins.install_plugin_zip(zip_path) == "CWA Test Probe"
    assert calibre_plugins.install_plugin_zip(zip_path) == "CWA Test Probe"  # upgrade / reinstall


def test_name_probe_never_touches_the_real_config(fake_calibre, tmp_path):
    calibre_plugins.plugin_name_of(str(kit.build_probe_plugin(tmp_path)))
    assert fake_calibre.real_calls() == []
    assert calibre_plugins.registered_plugin_names() == []


def test_sync_skips_two_drops_declaring_the_same_plugin(fake_calibre, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "true")
    plugins = fake_calibre.cfg / "plugins"
    kit.build_plugin_zip(plugins / "probe-a.zip", kit._PROBE_SOURCE)
    kit.build_plugin_zip(plugins / "probe-b.zip", kit._PROBE_SOURCE + "\n# a different build\n")
    lines = calibre_plugins.sync_dropped_plugins()
    assert any("Registered CWA Test Probe from probe-a.zip" in l for l in lines)
    assert any("Not registering probe-b.zip" in l for l in lines)
    assert (plugins / "probe-b.zip").exists()  # never overwritten or removed


def test_sync_never_replaces_a_different_canonical_zip(fake_calibre, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "true")
    plugins = fake_calibre.cfg / "plugins"
    kit.build_plugin_zip(plugins / "CWA Test Probe.zip", kit._PROBE_SOURCE)  # unregistered canonical copy
    original = (plugins / "CWA Test Probe.zip").read_bytes()
    kit.build_plugin_zip(plugins / "a-newer-probe.zip", kit._PROBE_SOURCE + "\n# newer\n")
    lines = calibre_plugins.sync_dropped_plugins()
    assert any("Not registering a-newer-probe.zip" in l for l in lines)
    assert (plugins / "CWA Test Probe.zip").read_bytes() == original


def test_remove_refuses_a_zip_outside_the_plugins_folder(fake_calibre, tmp_path):
    outside = kit.build_probe_plugin(tmp_path / "desktop")
    fake_calibre._save({"plugins": {"CWA Test Probe": str(outside)}, "disabled_plugins": {"__value__": []}})
    with pytest.raises(calibre_plugins.PluginError, match="outside the plugins folder"):
        calibre_plugins.remove_plugin("CWA Test Probe")
    assert outside.exists() and fake_calibre.calls == []


@pytest.mark.parametrize("registry", [{"plugins": ["a", "b"]}, {"plugins": None},
                                      {"plugins": {"A": "/x"}, "disabled_plugins": ["A"]}])
def test_malformed_registry_values_do_not_crash(fake_calibre, registry):
    (fake_calibre.cfg / "customize.py.json").write_text(json.dumps(registry))
    calibre_plugins.registered_plugin_names()
    calibre_plugins.plugin_registration_report()


def test_drm_check_never_raises_on_a_broken_deflate_stream(tmp_path):
    path = tmp_path / "broken.epub"
    kit.write_epub(str(path), "Broken")
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/encryption.xml", "<encryption>" + "x" * 5000 + "</encryption>")
    data = bytearray(path.read_bytes())
    i = data.rfind(b"META-INF/encryption.xml", 0, data.find(b"PK\x01\x02"))
    data[i + 40:i + 60] = b"\xff" * 20  # corrupt the compressed bytes
    path.write_bytes(bytes(data))
    assert calibre_plugins.epub_drm_scheme(str(path)) is None


def test_commented_out_algorithm_is_not_drm(tmp_path):
    path = _epub_with(tmp_path, {"META-INF/encryption.xml":
        '<encryption><!-- <EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/> -->'
        '<EncryptionMethod Algorithm="http://www.idpf.org/2008/embedding"/></encryption>'})
    assert calibre_plugins.epub_drm_scheme(path) is None


def test_utf16_manifest_is_read(tmp_path):
    xml = _encryption("http://www.w3.org/2001/04/xmlenc#aes128-cbc")
    path = _epub_with(tmp_path, {"META-INF/encryption.xml": xml.encode("utf-16")})
    assert calibre_plugins.epub_drm_scheme(path) == "unknown"


def test_names_are_passed_as_option_values(fake_calibre, tmp_path):
    fake_calibre._save({"plugins": {"-weird": "/x"}, "disabled_plugins": {"__value__": []}})
    calibre_plugins.set_plugin_enabled("-weird", False)
    calibre_plugins.remove_plugin("-weird")
    assert [args[1] for args, _ in fake_calibre.calls] == ["--disable-plugin=-weird", "--remove-plugin=-weird"]


def test_registered_plugin_calibre_skipped_is_listed_as_not_loaded(fake_calibre, monkeypatch):
    fake_calibre._save({"plugins": {"Loaded": "/a", "Broken": "/b"},
                        "disabled_plugins": {"__value__": ["Broken"]}})
    monkeypatch.setattr(calibre_plugins.subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(
        args, 0, 'CWA_PLUGINS_JSON[{"name": "Loaded", "version": "1", "type": "File type", '
                 '"description": "", "enabled": true, "file_types": []}]\n', ""))
    listed = {p["name"]: p for p in calibre_plugins.list_user_plugins()}
    assert listed["Broken"]["load_error"] and not listed["Broken"]["enabled"]
    assert not listed["Loaded"].get("load_error")


def test_list_does_not_start_calibre_when_nothing_is_registered(fake_calibre):
    assert calibre_plugins.list_user_plugins() == []
    assert fake_calibre.calls == []


def test_encrypted_or_unsupported_zip_is_a_plugin_error(tmp_path, monkeypatch):
    path = kit.build_probe_plugin(tmp_path)
    for exc in (RuntimeError("encrypted"), NotImplementedError("deflate64"), zlib.error("bad")):
        def boom(self, exc=exc):
            raise exc
        monkeypatch.setattr(zipfile.ZipFile, "testzip", boom)
        with pytest.raises(calibre_plugins.PluginError):
            calibre_plugins.validate_plugin_zip(str(path))


def test_zip_bomb_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(calibre_plugins, "MAX_PLUGIN_ZIP_BYTES", 1000)
    path = tmp_path / "bomb.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("__init__.py", "#" * 10000)
    with pytest.raises(calibre_plugins.PluginError, match="too large"):
        calibre_plugins.validate_plugin_zip(str(path))


def test_backslash_paths_are_unsafe(tmp_path):
    path = tmp_path / "p.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("__init__.py", "x")
        z.writestr("..\\evil.py", "x")
    with pytest.raises(calibre_plugins.PluginError, match="unsafe"):
        calibre_plugins.validate_plugin_zip(str(path))


def test_sync_never_removes_a_symlinked_drop_in(fake_calibre, monkeypatch, tmp_path):
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "true")
    real = kit.build_plugin_zip(tmp_path / "elsewhere" / "probe.zip", kit._PROBE_SOURCE)
    link = fake_calibre.cfg / "plugins" / "probe-link.zip"
    link.symlink_to(real)
    calibre_plugins.sync_dropped_plugins()
    assert link.is_symlink() and real.exists()


def test_sync_checks_size_before_copying(fake_calibre, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "true")
    monkeypatch.setattr(calibre_plugins, "MAX_PLUGIN_ZIP_BYTES", 10)
    kit.build_probe_plugin(fake_calibre.cfg / "plugins")
    copies = []
    monkeypatch.setattr(calibre_plugins.shutil, "copyfile", lambda *a: copies.append(a))
    (line,) = calibre_plugins.sync_dropped_plugins()
    assert "too large" in line and copies == []


def test_kindle_fixer_skips_encrypted_epub(ingest_processor, tmp_path, monkeypatch):
    """The fixer must not rewrite an encrypted EPUB before Calibre's DRM plugins see it."""
    nbp = _bare_processor(ingest_processor, tmp_path, "Locked.epub")
    (tmp_path / "ingest").mkdir()
    (tmp_path / "tmp").mkdir()
    kit.write_epub(nbp.filepath, "Locked", locked=True)
    nbp.is_kindle_epub_fixer = True
    nbp.metadata_db = str(tmp_path / "missing.db")
    nbp.staging_dir = str(tmp_path / "tmp")
    nbp.cwa_settings = {"auto_ingest_automerge": "new_record"}
    fixed = []
    nbp.run_kindle_epub_fixer = lambda path, dest=None: fixed.append(path)

    def stop(cmd, **kw):
        raise subprocess.CalledProcessError(1, cmd, stderr="stop here")

    monkeypatch.setattr(ingest_processor.subprocess, "run", stop)
    nbp.add_book_to_library(nbp.filepath)
    assert fixed == []
    kit.write_epub(nbp.filepath, "Clean")
    nbp.add_book_to_library(nbp.filepath)
    assert fixed == [nbp.filepath]


def test_install_name_comes_from_registry_even_for_string_versions(fake_calibre, monkeypatch, tmp_path):
    real = fake_calibre

    def run(args, **kw):
        result = real(args, **kw)
        if args[:2] == ["calibre-customize", "-a"]:
            result.stdout = "Plugin added: CWA Test Probe 0.0.16\n"  # string version, no tuple
        return result

    monkeypatch.setattr(calibre_plugins.subprocess, "run", run)
    assert calibre_plugins.install_plugin_zip(str(kit.build_probe_plugin(tmp_path))) == "CWA Test Probe"


def test_remove_that_changed_nothing_is_an_error(fake_calibre, monkeypatch):
    fake_calibre._save({"plugins": {"Stuck": "/x"}, "disabled_plugins": {"__value__": []}})
    monkeypatch.setattr(calibre_plugins.subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(
        args, 0, "No custom plugin named Stuck\n", ""))
    with pytest.raises(calibre_plugins.PluginError):
        calibre_plugins.remove_plugin("Stuck")


@pytest.mark.parametrize("content", ["[]", "42", '"text"'])
def test_non_object_customize_json_is_handled(tmp_path, content, fake_calibre):
    (fake_calibre.cfg / "customize.py.json").write_text(content)
    assert calibre_plugins.registered_plugin_names() == []
    assert calibre_plugins.list_user_plugins() == []
    (line,) = calibre_plugins.plugin_registration_report()
    assert "could not be read" in line


def test_report_honours_enabled_plugins_over_disabled(tmp_path):
    cfg = _calibre_dir(tmp_path, registered=("DeDRM",), disabled=("DeDRM",), zips=("DeDRM",))
    data = json.loads((cfg / "customize.py.json").read_text())
    data["enabled_plugins"] = {"__class__": "set", "__value__": ["DeDRM"]}
    (cfg / "customize.py.json").write_text(json.dumps(data))
    assert "DeDRM: enabled" in "\n".join(calibre_plugins.plugin_registration_report(str(cfg)))


# --- kepub target: encrypted EPUBs go through Calibre's import plugins first ----

def _kepub_processor(ingest_processor, tmp_path, locked):
    nbp = _bare_processor(ingest_processor, tmp_path, "Book.epub")
    nbp.target_format = "kepub"
    Path(nbp.filepath).parent.mkdir(parents=True)
    Path(nbp.tmp_conversion_dir).mkdir()
    kit.write_epub(nbp.filepath, "Book", locked=locked)
    nbp.db = type("DB", (), {"conversion_add_entry": lambda self, *a: None})()
    return nbp


def _fake_calibre_and_kepubify(monkeypatch, ingest_processor, plugin_decrypts):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0] == "calibre-debug":
            env = kwargs["env"]
            if plugin_decrypts:
                kit.write_epub(env["CWA_IMPORT_DST"], "Book")
                return subprocess.CompletedProcess(cmd, 0, stdout="DeDRM: Decrypted\nCWA_IMPORT_CHANGED\n", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="DeDRM: failed\nCWA_IMPORT_UNCHANGED\n", stderr="")
        assert cmd[0] == "kepubify"
        return subprocess.CompletedProcess(cmd, 0, stderr="")

    monkeypatch.setattr(ingest_processor.subprocess, "run", fake_run)
    return calls


def test_encrypted_epub_for_kepub_is_decrypted_by_a_plugin_before_kepubify(ingest_processor, tmp_path, monkeypatch, capsys):
    nbp = _kepub_processor(ingest_processor, tmp_path, locked=True)
    calls = _fake_calibre_and_kepubify(monkeypatch, ingest_processor, plugin_decrypts=True)

    ok, out = nbp.convert_to_kepub()
    captured = capsys.readouterr()

    assert ok and out.endswith("Book.kepub")
    assert [c[0] for c in calls] == ["calibre-debug", "kepubify"]
    assert str(calls[1][-1]) == nbp.tmp_conversion_dir + "Book.epub"  # the decrypted copy
    assert "A Calibre plugin removed the DRM" in captured.out
    assert "DeDRM: Decrypted" in captured.err  # the plugin's own message reaches the log
    assert calibre_plugins.epub_drm_scheme(nbp.filepath) == "Adobe ADEPT"  # original untouched


def test_encrypted_epub_left_locked_by_plugins_still_goes_to_kepubify(ingest_processor, tmp_path, monkeypatch, capsys):
    nbp = _kepub_processor(ingest_processor, tmp_path, locked=True)
    calls = _fake_calibre_and_kepubify(monkeypatch, ingest_processor, plugin_decrypts=False)

    ok, _ = nbp.convert_to_kepub()

    assert ok and [c[0] for c in calls] == ["calibre-debug", "kepubify"]
    assert str(calls[1][-1]) == nbp.filepath  # the post-import DRM check then warns or refuses
    assert "No Calibre plugin removed the DRM" in capsys.readouterr().out


def test_unencrypted_epub_for_kepub_skips_calibre(ingest_processor, tmp_path, monkeypatch):
    nbp = _kepub_processor(ingest_processor, tmp_path, locked=False)
    calls = _fake_calibre_and_kepubify(monkeypatch, ingest_processor, plugin_decrypts=True)

    assert nbp.convert_to_kepub()[0]
    assert [c[0] for c in calls] == ["kepubify"]


def test_import_plugins_failing_to_start_is_not_treated_as_success(tmp_path, monkeypatch, capsys):
    def boom(cmd, **kwargs):
        raise FileNotFoundError("calibre-debug")
    monkeypatch.setattr(calibre_plugins.subprocess, "run", boom)
    assert calibre_plugins.run_import_plugins(str(tmp_path / "a.epub"), str(tmp_path / "b.epub")) is False
    assert "could not run: FileNotFoundError" in capsys.readouterr().err
