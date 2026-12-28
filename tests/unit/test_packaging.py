# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The pip install: pyproject in step with requirements.txt, the ``cwa`` command's
environment and programs, the host supervisor plan and ``cwa_init.py --host``."""

import importlib.util
import os
import re
import sqlite3
import sys
import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_init  # noqa: E402
import cwa_supervisor as cs  # noqa: E402

pytestmark = pytest.mark.unit


def _load_cli():
    path = ROOT / "packaging" / "calibre_web_automated" / "__init__.py"
    spec = importlib.util.spec_from_file_location("calibre_web_automated", path,
                                                  submodule_search_locations=[str(path.parent)])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["calibre_web_automated"] = mod
    spec.loader.exec_module(mod)
    return mod


cli = _load_cli()


def _name(req):
    return re.split(r"[<>=!;\[ ]", req.strip(), maxsplit=1)[0].lower().replace("_", "-")


def test_core_dependencies_are_requirements_txt_minus_ldap():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    core = {_name(r) for r in project["dependencies"]}
    ldap = {_name(r) for r in project["optional-dependencies"]["ldap"]}
    wanted = {_name(line) for line in (ROOT / "requirements.txt").read_text().splitlines()
              if line.strip() and not line.startswith("#")}
    assert ldap == {"python-ldap", "flask-simpleldap"}
    assert core == wanted - ldap
    assert project["scripts"] == {"cwa": "calibre_web_automated:main"}


@pytest.mark.parametrize("python", ["3.10", "3.13", "3.14"])
def test_every_python_gets_one_gevent_and_greenlet_with_wheels(python):
    """The versions the image uses don't build on Python 3.14 (Ubuntu 26.04), so newer ones are
    asked for there. Both files must agree, and no Python may get two ranges or none."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    lists = (project["dependencies"], (ROOT / "requirements.txt").read_text().splitlines())
    for name in ("gevent", "greenlet"):
        ranges = []
        for lines in lists:
            reqs = [Requirement(r) for r in lines if _name(r) == name]
            ranges.append([r.specifier for r in reqs
                           if r.marker is None or r.marker.evaluate({"python_version": python})])
        assert len(ranges[0]) == 1 and ranges[0] == ranges[1], (name, python, ranges)
        old = {"gevent": "24.11.1", "greenlet": "3.1.1"}[name]
        assert ranges[0][0].contains(old) == (python != "3.14")


def test_setup_ships_the_trees_and_top_level_files():
    src = (ROOT / "setup.py").read_text()
    # every top-level file the wheel copies must exist, and kobo.py's import must be among them
    files = re.search(r"ROOT_FILES = \[(.*?)\]", src).group(1)
    names = re.findall(r'"([^"]+)"', files)
    assert "kobo_sync_utils.py" in names and "requirements.txt" not in names
    for name in names:
        assert (ROOT / name).is_file(), name
    for tree in ("cps", "scripts", "empty_library", "koreader"):
        assert f'("{tree}", "{tree}")' in src and (ROOT / tree).is_dir()


def test_prepare_env_defaults_under_the_data_dir(tmp_path):
    env = {"CWA_DATA_DIR": str(tmp_path), "PYTHONPATH": "/elsewhere"}
    cli.prepare_env(env)
    cfg = str(tmp_path / "config")
    assert env["CWA_CONFIG_DIR"] == env["CALIBRE_DBPATH"] == cfg
    assert env["CWA_LIBRARY_DIR"] == str(tmp_path / "library")
    assert env["CWA_INGEST_DIR"] == str(tmp_path / "ingest")
    assert "CWA_DIRS_JSON" not in env
    assert env["CWA_STATE_DIR"] == env["CWA_RELEASE_DIR"] == os.path.join(cfg, ".cwa")
    assert env["CACHE_DIR"] == os.path.join(cfg, "cache")
    assert env["CWA_INSTALLED_VERSION"] == "v" + cli.VERSION
    assert env["CWA_LIBRARY_WRITER"] == "native"
    assert env["PYTHONPATH"].split(os.pathsep) == [cli.APP_DIR, "/elsewhere"]
    cli.prepare_env(env)   # idempotent
    assert env["PYTHONPATH"].split(os.pathsep) == [cli.APP_DIR, "/elsewhere"]


def test_prepare_env_keeps_what_is_set(tmp_path):
    env = {"HOME": str(tmp_path), "CALIBRE_DBPATH": "/srv/cfg", "CWA_LIBRARY_DIR": "/srv/books",
           "CWA_LIBRARY_WRITER": "cache"}
    cli.prepare_env(env)
    assert env["CWA_CONFIG_DIR"] == "/srv/cfg"
    assert env["CWA_LIBRARY_DIR"] == "/srv/books"
    assert env["CWA_LIBRARY_WRITER"] == "cache"
    assert env["CWA_INGEST_DIR"] == str(tmp_path / ".local/share/calibre-web-automated/ingest")


def test_worker_handlers_match_the_image():
    run = (ROOT / "root/etc/s6-overlay/s6-rc.d/cwa-ingest-service/run").read_text()
    image = re.search(r"--handlers (\S+)", run).group(1)
    assert cli.IMAGE_WORKER_HANDLERS == image
    assert cli.WORKER_HANDLERS == image + ",cwa_calibre_jobs"
    argv = cli.worker_argv()
    assert argv[1].endswith("scripts/cwa_worker.py") and argv[2:4] == ["--handlers", cli.WORKER_HANDLERS]
    assert cli.worker_argv(["--handlers=x"]).count("--handlers") == 0


def test_root_is_refused(monkeypatch):
    monkeypatch.setattr(cli, "_is_root", lambda: True)
    monkeypatch.delenv("CWA_ALLOW_ROOT", raising=False)
    with pytest.raises(SystemExit):
        cli._refuse_root("run")
    monkeypatch.setenv("CWA_ALLOW_ROOT", "1")
    cli._refuse_root("run")
    assert "--allow-root" in cli.worker_argv()


def test_unknown_command_and_version(capsys, monkeypatch):
    monkeypatch.setattr(os, "environ", os.environ.copy())   # main() fills in the pip install's folders
    assert cli.main(["version"]) == 0
    assert capsys.readouterr().out.strip() == cli.VERSION
    assert cli.main(["frobnicate"]) == 2


def test_host_plan_runs_everything_as_the_caller(monkeypatch):
    monkeypatch.setenv("CWA_PORT_OVERRIDE", "18123")
    sup = cs.host_plan(["init"], ["web"], ["worker"], app_dir="/a", scripts_dir="/a/scripts")
    assert [p.name for p in sup.oneshots] == ["cwa-init"]
    assert sup.web.argv == ["web"] and sup.web.cwd == "/a"
    assert [p.name for p in sup.others] == ["worker"] and sup.others[0].cwd == "/a/scripts"
    assert not any(p.as_app_user for p in sup.oneshots + [sup.web] + sup.others)
    assert sup.port == 18123


@pytest.fixture
def host(tmp_path, monkeypatch):
    base = tmp_path / "data"
    env = {"CWA_DATA_DIR": str(base)}
    cli.prepare_env(env)
    for k, v in env.items():
        if k != "PYTHONPATH":
            monkeypatch.setenv(k, v)
    app = tmp_path / "app"
    (app / "empty_library").mkdir(parents=True)
    con = sqlite3.connect(app / "empty_library" / "app.db")
    con.execute("CREATE TABLE settings (config_kepubifypath TEXT, config_converterpath TEXT, "
                "config_binariesdir TEXT, config_theme INTEGER, config_calibre_dir TEXT)")
    con.execute("INSERT INTO settings VALUES ('', '', '', 0, '')")
    con.commit()
    con.close()
    sqlite3.connect(app / "empty_library" / "metadata.db").close()
    monkeypatch.setattr(cwa_init.paths, "APP_DIR", str(app))
    calls = []
    monkeypatch.setattr(cwa_init, "auto_library", lambda ctx: calls.append("auto_library"))
    return base, app, calls


def test_host_init_makes_folders_files_and_app_db(host):
    base, app, calls = host
    ctx = cwa_init.host_ctx()
    ctx.app = str(app)
    assert ctx.uid == os.getuid() and ctx.chown("/nope", True)
    # no cps.py in a pip install: create_app_db falls back to `python -c` and then the shipped app.db
    assert cwa_init.run_host(ctx) == 0
    cfg = base / "config"
    for p in ("app.db", "client_secrets.json", "user_profiles.json",
              "processed_books/imported", ".cwa", "cache"):
        assert (cfg / p).exists(), p
    assert not (cfg / "dirs.json").exists()      # retired: env vars and app.db say where things are
    assert (base / "library").is_dir() and (base / "ingest").is_dir()
    assert calls == ["auto_library"]
    assert not (app / "cps" / "cache").exists()   # nothing written beside the code
    assert cwa_init.run_host(ctx) == 0            # second start


def test_host_init_stops_on_unwritable_config(host, monkeypatch):
    base, app, _ = host
    ctx = cwa_init.host_ctx()
    monkeypatch.setattr(cwa_init.os, "access", lambda p, mode: False)
    assert cwa_init.run_host(ctx) == 1


# ── cwa install-calibre ───────────────────────────────────────────────────
import io  # noqa: E402

import cwa_calibre_install as cci  # noqa: E402


def test_pinned_calibre_matches_the_image():
    docker = (ROOT / "Dockerfile").read_text()
    assert f"ARG CALIBRE_RELEASE={cci.CALIBRE_VERSION}\n" in docker
    assert f"ARG KEPUBIFY_RELEASE={cci.KEPUBIFY_VERSION}\n" in docker
    assert set(cci.KEPUBIFY_ASSETS) == set(cci.KEPUBIFY_SHA256) == {"x86_64", "arm64"}
    assert cci.kepubify_url("arm64").endswith(f"/{cci.KEPUBIFY_VERSION}/kepubify-linux-arm64")
    assert cci.download_url("arm64").endswith(f"/{cci.CALIBRE_VERSION}/calibre-{cci.CALIBRE_VERSION}-arm64.txz")


def _check(**kw):
    args = dict(machine="x86_64", glibc="2.41", kernel="6.12.0", system="Linux",
                free_bytes=10 * 2**30, which=lambda t: f"/usr/bin/{t}", libraries=set(cci.SYSTEM_LIBS))
    args.update(kw)
    return cci.check_machine(**args)


@pytest.mark.parametrize("kw, needle", [
    ({}, None),
    ({"machine": "aarch64"}, None),
    ({"machine": "armv7l"}, "x86_64 and arm64 only"),
    ({"glibc": None}, "musl"),
    ({"glibc": "2.36"}, "glibc 2.36 is too old"),
    ({"system": "Darwin"}, "for Linux"),
    ({"free_bytes": 100 * 2**20}, "free space"),
    ({"which": lambda t: None if t == "xz" else f"/usr/bin/{t}"}, "xz-utils"),
    ({"kernel": "5.15.0", "which": lambda t: None if t == "strip" else f"/usr/bin/{t}"}, "binutils"),
    ({"libraries": set(cci.SYSTEM_LIBS) - {"libEGL.so.1", "libOpenGL.so.0"}}, "sudo apt install libegl1 libopengl0"),
])
def test_machine_check(kw, needle):
    res = _check(**kw)
    if needle is None:
        assert res["ok"] and res["arch"] in ("x86_64", "arm64") and not res["problems"]
    else:
        assert not res["ok"]
        assert any(needle in p for p in res["problems"]), res["problems"]


def test_old_kernel_with_binutils_is_only_a_note():
    res = _check(kernel="5.15.0-91-generic")
    assert res["ok"] and "older than 6.0" in res["notes"][0]


class _Resp(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _fake_run(version="9.21", slim_ok=True):   # calibre prints 9.21 for 9.21.0
    calls = []

    def run(argv, **kw):
        calls.append(argv[0])
        if argv[0] == "tar":
            dest = Path(argv[argv.index("-C") + 1])
            tool = dest / "calibredb"
            tool.write_text(f"#!/bin/sh\necho 'calibredb (calibre {version})'\n")
            tool.chmod(0o755)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=0 if slim_ok else 1, stdout="", stderr="slim broke")
    run.calls = calls
    return run


from types import SimpleNamespace  # noqa: E402


KEPUBIFY_BYTES = b"#!/bin/sh\necho kepubify v4.0.4\n"


@pytest.fixture
def target(tmp_path, monkeypatch):
    import hashlib
    d = tmp_path / "state" / "calibre"
    monkeypatch.setenv("CWA_CALIBRE_INSTALL_DIR", str(d))
    sha = hashlib.sha256(KEPUBIFY_BYTES).hexdigest()
    monkeypatch.setattr(cci, "KEPUBIFY_SHA256", {"x86_64": sha, "arm64": sha})
    return d


def _opener(calibre=b"x", kepubify=KEPUBIFY_BYTES):
    def opener(req, timeout):
        if "kepubify" in req.full_url:
            if kepubify is None:
                raise OSError("network down")
            return _Resp(kepubify)
        return _Resp(calibre)
    return opener


def test_install_downloads_unpacks_slims_and_swaps(target):
    seen = []
    run = _fake_run()
    v = cci.install(progress=lambda f, m: seen.append((f, m)), check=_check(),
                    opener=_opener(calibre=b"x" * 3_000_000), run=run)
    assert v == "9.21.0"
    assert (target / "calibredb").exists() and (target / cci.VERSION_FILE).read_text().strip() == "9.21.0"
    assert run.calls == ["tar", "bash"]
    assert not (target.parent / "calibre.partial").exists()
    assert seen[-1] == (1.0, "calibre 9.21.0 installed")
    assert any(m and m.startswith("Downloading") for _, m in seen)
    assert os.access(target / "kepubify", os.X_OK)
    # same version again: nothing downloaded
    again = _fake_run()
    cci.install(check=_check(), opener=lambda *a, **k: pytest.fail("downloaded again"), run=again)
    assert again.calls == []
    st = cci.status(run_version=False)
    assert st["installed_by_cwa"] and st["version"] == "9.21.0" and st["path"] == str(target)


def test_kepubify_is_optional_and_checked(target, monkeypatch):
    seen = []
    # a failed kepubify download never fails the calibre install
    cci.install(progress=lambda f, m: seen.append(m), check=_check(), opener=_opener(kepubify=None),
                run=_fake_run())
    assert (target / cci.VERSION_FILE).exists() and not (target / "kepubify").exists()
    assert any(m and "calibre makes KEPUBs instead" in m for m in seen)
    # a tampered binary is refused
    seen.clear()
    cci.install(progress=lambda f, m: seen.append(m), check=_check(), opener=_opener(kepubify=b"evil"),
                run=_fake_run())
    assert not (target / "kepubify").exists() and not (target / "kepubify.part").exists()
    assert any(m and "checksum" in m for m in seen)
    # an existing install from before kepubify gets it without reinstalling calibre
    again = _fake_run()
    cci.install(check=_check(), opener=_opener(calibre=None), run=again)
    assert again.calls == [] and os.access(target / "kepubify", os.X_OK)
    # and CWA finds it there even without PATH (a systemd unit, say)
    from cps import paths as cwa_paths
    monkeypatch.delenv("CWA_KEPUBIFY_PATH", raising=False)
    monkeypatch.setenv("PATH", "/nonexistent")
    assert cwa_paths.kepubify_path() == str(target / "kepubify")


def test_failed_install_leaves_the_old_one_and_no_partial(target):
    cci.install(check=_check(), opener=_opener(), run=_fake_run())
    with pytest.raises(cci.InstallError, match="slimming failed"):
        cci.install(force=True, check=_check(), opener=_opener(),
                    run=_fake_run(slim_ok=False))
    assert (target / cci.VERSION_FILE).exists()
    assert not (target.parent / "calibre.partial").exists()
    with pytest.raises(cci.InstallError, match="does not run"):
        cci.install(force=True, check=_check(), opener=_opener(),
                    run=_fake_run(version="9.1.0"))


def test_unsupported_machine_downloads_nothing(target):
    with pytest.raises(cci.InstallError, match="arm64 only"):
        cci.install(check=_check(machine="armv7l"), opener=lambda *a, **k: pytest.fail("downloaded"))


def test_prepare_env_puts_the_calibre_folder_on_path(tmp_path):
    env = {"CWA_DATA_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"}
    cli.prepare_env(env)
    calibre = os.path.join(str(tmp_path), "config", ".cwa", "calibre")
    assert env["CWA_CALIBRE_INSTALL_DIR"] == calibre
    assert env["PATH"].split(os.pathsep) == [calibre, "/usr/bin", "/bin"]
    assert env["CWA_INSTALL_KIND"] == "pip"
    cli.prepare_env(env)
    assert env["PATH"].split(os.pathsep).count(calibre) == 1


def test_download_falls_back_to_calibres_github_releases(target):
    tried = []

    def opener(req, timeout):
        tried.append(req.full_url)
        if "download.calibre-ebook.com" in req.full_url:
            raise OSError("403 Forbidden")
        return _Resp(b"x" * 10)
    cci.install(check=_check(machine="aarch64"), opener=opener, run=_fake_run())
    assert tried[0].startswith("https://download.calibre-ebook.com/9.21.0/")
    assert tried[1] == "https://github.com/kovidgoyal/calibre/releases/download/v9.21.0/calibre-9.21.0-arm64.txz"


def test_same_version():
    assert cci.same_version("9.21", "9.21.0") and cci.same_version("9.21.0", "9.21.0")
    assert not cci.same_version("9.2", "9.21.0") and not cci.same_version(None, "9.21.0")


def test_unknown_libraries_are_a_note_not_a_block():
    res = _check(libraries=None)
    assert res["ok"] and any("ldconfig" in n for n in res["notes"])
