# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The ``cwa`` command of a pip install (no Docker).

    cwa init       create the folders, app.db and the library (safe to repeat)
    cwa run        init, then the web app and the job worker, restarted if they die
    cwa web        only the web app (gunicorn); extra arguments go to it
    cwa worker     only the job worker (ingest, conversions, e-mail, automation)
    cwa password USER:PASS   set a user's password
    cwa install-calibre [--check]   download calibre, slimmed, for other formats and conversions
    cwa paths      print where everything is
    cwa version

This directory holds cps/, scripts/, empty_library/ and frontend/build/ side by
side, as /app/calibre-web-automated does in the image. Locations come from the
environment (see packaging/cwa.env.example); without it, everything goes under
``$XDG_DATA_HOME/calibre-web-automated`` (``~/.local/share/...``).

Docker users never run this: the image starts scripts/cwa_supervisor.py.
"""

import os
import shutil
import sys

from ._version import VERSION

APP_DIR = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.join(APP_DIR, "scripts")
# the image's list, plus the job behind Settings > Server > "Install calibre"
IMAGE_WORKER_HANDLERS = "cwa_ingest_jobs,cwa_tasks,cwa_page_count_jobs,cwa_automation_jobs,cwa_metadata_jobs,cwa_story_jobs,cwa_merge_jobs"
WORKER_HANDLERS = IMAGE_WORKER_HANDLERS + ",cwa_calibre_jobs"


def data_dir(env=None) -> str:
    env = os.environ if env is None else env
    if env.get("CWA_DATA_DIR"):
        return env["CWA_DATA_DIR"]
    home = env.get("HOME") or os.path.expanduser("~")
    xdg = env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    return os.path.join(xdg, "calibre-web-automated")


def prepare_env(env=None) -> dict:
    """Fill in every location the code reads, so the web app, the worker and the
    scripts they start agree. Values already set win. Returns the env (mutated)."""
    env = os.environ if env is None else env
    base = data_dir(env)

    def default(name, value):
        if not (env.get(name) or "").strip():
            env[name] = value
        return env[name]

    config = env.get("CWA_CONFIG_DIR") or env.get("CALIBRE_DBPATH") or os.path.join(base, "config")
    env["CWA_CONFIG_DIR"] = env["CALIBRE_DBPATH"] = config
    default("CWA_LIBRARY_DIR", os.path.join(base, "library"))
    default("CWA_INGEST_DIR", os.path.join(base, "ingest"))
    # the release files normally sit beside the code; site-packages is not ours to write
    default("CWA_STATE_DIR", os.path.join(config, ".cwa"))
    default("CWA_RELEASE_DIR", env["CWA_STATE_DIR"])
    default("CACHE_DIR", os.path.join(config, "cache"))
    default("CWA_INSTALLED_VERSION", "v" + VERSION)
    # EPUBs go in with plain SQL, so ingest works before calibre is installed;
    # other formats and conversions still need calibre's tools on PATH
    default("CWA_LIBRARY_WRITER", "native")
    # the web app shows Settings > Server > Calibre only on a pip install
    env["CWA_INSTALL_KIND"] = "pip"
    # calibre installed by `cwa install-calibre` (or the Settings button) goes here; on
    # PATH from the start, so a running web app and worker find it without a restart
    calibre = default("CWA_CALIBRE_INSTALL_DIR", os.path.join(env["CWA_STATE_DIR"], "calibre"))
    path_parts = [p for p in (env.get("PATH") or os.defpath).split(os.pathsep) if p]
    if calibre not in path_parts:
        env["PATH"] = os.pathsep.join([calibre] + path_parts)
    # children (worker jobs, task runners, cps -d) import cps by name
    parts = [p for p in (env.get("PYTHONPATH") or "").split(os.pathsep) if p]
    if APP_DIR not in parts:
        env["PYTHONPATH"] = os.pathsep.join([APP_DIR] + parts)
    return env


def _put_on_path():
    for p in (SCRIPTS_DIR, APP_DIR):
        if p in sys.path:
            sys.path.remove(p)
    sys.path.insert(0, APP_DIR)
    sys.path.insert(1, SCRIPTS_DIR)


def _python() -> str:
    return sys.executable or shutil.which("python3") or "python3"


def web_argv(args=()) -> list:
    code = "import sys; sys.argv[0] = 'cwa-web'; from cps.main import main; main()"
    return [_python(), "-c", code, *args]


def worker_argv(args=()) -> list:
    argv = [_python(), os.path.join(SCRIPTS_DIR, "cwa_worker.py")]
    if not any(a == "--handlers" or a.startswith("--handlers=") for a in args):
        argv += ["--handlers", os.environ.get("CWA_WORKER_HANDLERS") or WORKER_HANDLERS]
    if _is_root() and os.environ.get("CWA_ALLOW_ROOT") == "1" and "--allow-root" not in args:
        argv.append("--allow-root")
    return argv + list(args)


def init_argv() -> list:
    return [_python(), os.path.join(SCRIPTS_DIR, "cwa_init.py"), "--host"]


def _exec(argv, cwd=None):
    if cwd:
        os.chdir(cwd)
    os.execv(argv[0], argv)


def _is_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


def _refuse_root(what: str) -> None:
    if _is_root() and os.environ.get("CWA_ALLOW_ROOT") != "1":
        sys.exit(f"cwa {what}: refusing to run as root. Run it as the user that owns the library "
                 "(the systemd unit uses User=cwa), or set CWA_ALLOW_ROOT=1.")


def print_paths() -> None:
    _put_on_path()
    from cwa_paths import paths
    rows = [("code", APP_DIR), ("config", paths.config_dir()), ("library", paths.library_dir()),
            ("ingest", paths.ingest_dir()), ("state", paths.state_dir()), ("cache", os.environ["CACHE_DIR"]),
            ("writer", os.environ.get("CWA_LIBRARY_WRITER", "")),
            ("calibre", shutil.which("calibredb") or "not found (only EPUB ingest works without it)")]
    for name, value in rows:
        print(f"{name:8} {value}")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv else "help"
    if cmd in ("help", "-h", "--help"):
        print(__doc__.strip())
        return 0
    if cmd in ("version", "--version"):
        print(VERSION)
        return 0
    prepare_env()
    if cmd == "paths":
        print_paths()
        return 0
    if cmd == "init":
        _refuse_root("init")
        _exec(init_argv(), cwd=APP_DIR)
    if cmd == "web":
        _refuse_root("web")
        _exec(web_argv(argv), cwd=APP_DIR)
    if cmd == "worker":
        _refuse_root("worker")
        _exec(worker_argv(argv), cwd=SCRIPTS_DIR)
    if cmd == "install-calibre":
        _refuse_root("install-calibre")
        _exec([_python(), os.path.join(SCRIPTS_DIR, "cwa_calibre_install.py"), *argv], cwd=SCRIPTS_DIR)
    if cmd == "password":
        if len(argv) != 1 or ":" not in argv[0]:
            sys.exit("usage: cwa password USER:PASSWORD")
        _exec(web_argv(["-s", argv[0]]), cwd=APP_DIR)
    if cmd == "run":
        _refuse_root("run")
        _put_on_path()
        import cwa_supervisor
        return cwa_supervisor.serve(cwa_supervisor.host_plan(
            init_argv(), web_argv(argv), worker_argv(), app_dir=APP_DIR, scripts_dir=SCRIPTS_DIR))
    print(f"cwa: unknown command {cmd!r}\n", file=sys.stderr)
    print(__doc__.strip(), file=sys.stderr)
    return 2
