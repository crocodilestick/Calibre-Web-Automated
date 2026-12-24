# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Edge cases for scripts/calibre_plugins.py not covered by test_calibre_plugin_ingest.py.

DRM naming for non-Adobe schemes, error explanations that must not guess,
report and sync corner cases, and the ``--sync`` command line the ingest
service runs at startup (with a fake calibre-customize on PATH).
"""

import json
import os
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "calibre_plugins.py"
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests" / "fixtures"))

import calibre_plugins  # noqa: E402
import calibre_test_plugins as kit  # noqa: E402

AES = "http://www.w3.org/2001/04/xmlenc#aes128-cbc"
IDPF_FONT = "http://www.idpf.org/2008/embedding"
ADOBE_FONT = "http://ns.adobe.com/pdf/enc#RC"


def _epub(tmp_path, entries, name="x.epub"):
    path = tmp_path / name
    kit.write_epub(str(path), "X")
    with zipfile.ZipFile(path, "a") as z:
        for n, data in entries.items():
            z.writestr(n, data)
    return str(path)


def _encryption(*algorithms, quote='"'):
    methods = "".join(f"<EncryptedData><EncryptionMethod Algorithm={quote}{a}{quote}/></EncryptedData>"
                      for a in algorithms)
    return f"<encryption>{methods}</encryption>"


# --- epub_drm_scheme ------------------------------------------------------------

@pytest.mark.parametrize("marker,scheme", [
    ("META-INF/license.lcpl", "Readium LCP"),
    ("META-INF/sinf.xml", "Apple FairPlay"),
    ("META-INF/rights.xml", "Adobe ADEPT"),
])
def test_drm_scheme_is_named_from_its_license_file(tmp_path, marker, scheme):
    path = _epub(tmp_path, {"META-INF/encryption.xml": _encryption(AES), marker: "<license/>"})
    assert calibre_plugins.epub_drm_scheme(path) == scheme


def test_single_quoted_algorithm_is_read(tmp_path):
    path = _epub(tmp_path, {"META-INF/encryption.xml": _encryption(AES, quote="'")})
    assert calibre_plugins.epub_drm_scheme(path) == "unknown"


def test_font_obfuscation_alongside_real_encryption_is_drm(tmp_path):
    path = _epub(tmp_path, {
        "META-INF/encryption.xml": _encryption(IDPF_FONT, ADOBE_FONT, AES),
        "META-INF/license.lcpl": "{}",
    })
    assert calibre_plugins.epub_drm_scheme(path) == "Readium LCP"


def test_adobe_font_obfuscation_only_is_not_drm(tmp_path):
    # Even with a license file present: the text itself is readable.
    path = _epub(tmp_path, {
        "META-INF/encryption.xml": _encryption(ADOBE_FONT, IDPF_FONT, quote="'"),
        "META-INF/rights.xml": "<rights/>",
    })
    assert calibre_plugins.epub_drm_scheme(path) is None


def test_missing_file_is_left_to_calibre(tmp_path):
    assert calibre_plugins.epub_drm_scheme(str(tmp_path / "gone.epub")) is None


# --- explain_conversion_failure ---------------------------------------------------

def test_missing_input_plugin_for_another_format_is_not_called_acsm():
    stderr = "ValueError: No plugin to handle input format: kfx"
    assert calibre_plugins.explain_conversion_failure("kfx", stderr) is None


def test_acsm_explanation_ignores_extension_case_and_names_the_config_dir(monkeypatch):
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", "/config/.config/calibre")
    msg = calibre_plugins.explain_conversion_failure("ACSM", "No plugin to handle input format: acsm")
    assert "Adobe loan tokens" in msg and "/config/.config/calibre" in msg


def _registry_with(tmp_path, monkeypatch, disabled=()):
    (tmp_path / "customize.py.json").write_text(json.dumps({
        "plugins": {"ACSM Input": str(tmp_path / "plugins" / "ACSM Input.zip")},
        "disabled_plugins": {"__class__": "set", "__value__": list(disabled)},
    }))
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", str(tmp_path))


def test_acsm_failure_with_a_loaded_acsm_plugin_does_not_claim_it_is_missing(tmp_path, monkeypatch):
    # Seen with ACSM Input 0.1.1 and no authorization: Calibre still says "No plugin".
    _registry_with(tmp_path, monkeypatch)
    msg = calibre_plugins.explain_conversion_failure("acsm", "No plugin to handle input format: acsm")
    assert "ACSM Input did not turn this one into a book" in msg
    assert "authorization" in msg and "no loaded plugin" not in msg


def test_acsm_failure_with_the_acsm_plugin_disabled_says_none_is_loaded(tmp_path, monkeypatch):
    _registry_with(tmp_path, monkeypatch, disabled=["ACSM Input"])
    msg = calibre_plugins.explain_conversion_failure("acsm", "No plugin to handle input format: acsm")
    assert "no loaded plugin" in msg


@pytest.mark.parametrize("stderr", [None, ""])
def test_no_stderr_gives_no_explanation(stderr):
    assert calibre_plugins.explain_conversion_failure("acsm", stderr) is None


# --- plugin_registration_report ---------------------------------------------------

def _cfg(tmp_path, zips=(), customize=None, plugins_dir=True):
    cfg = tmp_path / "calibre"
    cfg.mkdir()
    if plugins_dir:
        (cfg / "plugins").mkdir()
    for z in zips:
        kit.build_plugin_zip(cfg / "plugins" / f"{z}.zip", "# test\n")
    if customize is not None:
        (cfg / "customize.py.json").write_text(json.dumps(customize))
    return cfg


def test_report_with_customize_but_no_plugins_key_lists_every_zip_as_unregistered(tmp_path):
    cfg = _cfg(tmp_path, zips=("B Plugin", "A Plugin"),
               customize={"plugin_customization": {"A Plugin": "secret-value"}})
    report = calibre_plugins.plugin_registration_report(str(cfg))
    assert report[0] == f"[calibre-plugins] Calibre config dir: {cfg}"
    assert "not registered, Calibre will not load: A Plugin, B Plugin." in report[-1]
    assert len(report) == 2
    assert "secret-value" not in "\n".join(report)


def test_report_with_registrations_but_no_plugins_dir_flags_missing_zips(tmp_path):
    cfg = _cfg(tmp_path, plugins_dir=False, customize={"plugins": {"Gone": "/x/Gone.zip"}})
    assert calibre_plugins.plugin_registration_report(str(cfg))[1:] == ["[calibre-plugins]   Gone: MISSING zip"]


def test_report_ignores_non_zip_files_and_matches_extension_case(tmp_path):
    cfg = _cfg(tmp_path, customize={"plugins": {"Upper": "/x"}})
    (cfg / "plugins" / "Upper.ZIP").write_bytes(b"")
    (cfg / "plugins" / "notes.txt").write_text("x")
    assert calibre_plugins.plugin_registration_report(str(cfg))[1:] == ["[calibre-plugins]   Upper: enabled"]


# --- sync_dropped_plugins -----------------------------------------------------------

def test_sync_without_a_plugins_dir_does_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "true")
    calls = []
    monkeypatch.setattr(calibre_plugins.subprocess, "run", lambda *a, **k: calls.append(a))
    assert calibre_plugins.sync_dropped_plugins(str(tmp_path / "no-such-config")) == []
    assert calls == []


def test_sync_skips_already_registered_and_non_zip_files(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "true")
    cfg = _cfg(tmp_path, zips=("Known",), customize={"plugins": {"Known": "/x"}})
    (cfg / "plugins" / "readme.txt").write_text("x")
    calls = []
    monkeypatch.setattr(calibre_plugins.subprocess, "run", lambda *a, **k: calls.append(a))
    assert calibre_plugins.sync_dropped_plugins(str(cfg)) == []
    assert calls == []


# --- the command line the ingest service runs --------------------------------------

FAKE_CUSTOMIZE = textwrap.dedent('''\
    #!{python}
    """Fake calibre-customize -a: copy the zip to plugins/<name>.zip and register it.

    CWA also runs it against a throwaway config dir to learn the plugin's name.
    """
    import json, os, shutil, sys, zipfile
    cfg = os.environ["CALIBRE_CONFIG_DIRECTORY"]
    with open(os.environ["FAKE_CALIBRE_CALLS"], "a") as log:
        log.write(cfg + " " + " ".join(sys.argv[1:]) + "\\n")
    if sys.argv[1] != "-a":
        sys.exit(0)
    src = zipfile.ZipFile(sys.argv[2]).read("__init__.py").decode()
    name = src.split("name = ", 1)[1].split("\\n", 1)[0].strip("'\\"")
    os.makedirs(os.path.join(cfg, "plugins"), exist_ok=True)
    shutil.copyfile(sys.argv[2], os.path.join(cfg, "plugins", name + ".zip"))
    path = os.path.join(cfg, "customize.py.json")
    data = json.load(open(path)) if os.path.exists(path) else {{}}
    data.setdefault("plugins", {{}})[name] = os.path.join(cfg, "plugins", name + ".zip")
    json.dump(data, open(path, "w"))
    print("Plugin added: %s (1, 0, 0)" % name)
''')


@pytest.fixture
def cli(tmp_path):
    """Run `python3 scripts/calibre_plugins.py ...` with a fake calibre-customize on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "calibre-customize"
    fake.write_text(FAKE_CUSTOMIZE.format(python=sys.executable))
    fake.chmod(0o755)
    cfg = tmp_path / "calibre"
    (cfg / "plugins").mkdir(parents=True)
    calls_log = tmp_path / "calibre-customize-calls.log"

    def run(*args, opt_in=True, config_env=False):
        env = {k: v for k, v in os.environ.items()
               if k not in ("CWA_CALIBRE_PLUGINS", "CALIBRE_CONFIG_DIRECTORY")}
        env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
        env["FAKE_CALIBRE_CALLS"] = str(calls_log)
        if opt_in:
            env["CWA_CALIBRE_PLUGINS"] = "true"
        if config_env:
            env["CALIBRE_CONFIG_DIRECTORY"] = str(cfg)
        r = subprocess.run([sys.executable, str(SCRIPT), *args], env=env, capture_output=True,
                           text=True, timeout=60)
        assert r.returncode == 0, r.stderr
        return r.stdout.splitlines()

    run.cfg = cfg
    # Calls that changed the real config dir (not the throwaway ones used to learn a name).
    run.calls = lambda: [c for c in (calls_log.read_text().splitlines() if calls_log.exists() else [])
                         if c.startswith(f"{cfg} ")]
    return run


def test_cli_sync_registers_renamed_drop_in_once(cli):
    probe = kit.build_probe_plugin(cli.cfg / "plugins")
    probe.rename(cli.cfg / "plugins" / "probe-v1.zip")

    out = cli("--sync", str(cli.cfg))
    assert out == [
        "[calibre-plugins] Registered CWA Test Probe from probe-v1.zip",
        f"[calibre-plugins] Calibre config dir: {cli.cfg}",
        "[calibre-plugins]   CWA Test Probe: enabled",
    ]
    assert sorted(p.name for p in (cli.cfg / "plugins").iterdir()) == ["CWA Test Probe.zip"]

    # Next start: nothing new to register, same report.
    assert cli("--sync", str(cli.cfg)) == out[1:]
    assert len([c for c in cli.calls() if " -a " in c]) == 1


def test_cli_sync_uses_calibre_config_directory_without_an_argument(cli):
    kit.build_probe_plugin(cli.cfg / "plugins")
    out = cli("--sync", config_env=True)
    assert out[0] == "[calibre-plugins] Registered CWA Test Probe from CWA Test Probe.zip"
    assert json.loads((cli.cfg / "customize.py.json").read_text())["plugins"].keys() == {"CWA Test Probe"}


def test_cli_sync_without_opt_in_only_reports(cli):
    kit.build_probe_plugin(cli.cfg / "plugins")
    out = cli("--sync", str(cli.cfg), opt_in=False)
    assert out[0] == f"[calibre-plugins] Calibre config dir: {cli.cfg}"
    assert "not registered, Calibre will not load: CWA Test Probe" in out[1]
    assert cli.calls() == []
    assert not (cli.cfg / "customize.py.json").exists()


def test_cli_without_sync_never_installs(cli):
    kit.build_probe_plugin(cli.cfg / "plugins")
    out = cli(str(cli.cfg))
    assert "not registered" in out[-1]
    assert cli.calls() == []


def test_cli_sync_reports_a_missing_calibre_and_keeps_the_zip(cli, tmp_path):
    (tmp_path / "bin" / "calibre-customize").unlink()
    kit.build_probe_plugin(cli.cfg / "plugins")
    out = cli("--sync", str(cli.cfg))
    assert out[0] == ("[calibre-plugins] WARN: Could not register CWA Test Probe.zip: "
                      "calibre-customize could not run: FileNotFoundError")
    assert "not registered" in out[-1]
    assert (cli.cfg / "plugins" / "CWA Test Probe.zip").exists()


def test_cli_is_silent_when_nothing_is_set_up(cli):
    assert cli("--sync", str(cli.cfg)) == []
