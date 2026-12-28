# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cwa init: the container's one-time start-up steps, in Python.

Ports four s6 oneshots that the supervisor ran as bash: cwa-init,
calibre-binaries-setup, cwa-auto-library and the root part of
cwa-process-recovery. Behaviour is the same unless a comment says otherwise;
the bash scripts stay for CWA_INIT=s6 until s6 is removed.

Runs as root (cwa-supervisor calls ``run_all``). Without root it still does
what a normal user can (files, settings) and skips ownership changes.
Stdlib only.
"""

import json
import logging
import os
import pwd
import re
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from cwa_paths import paths

log = logging.getLogger("cwa-init")

LOCK_FILES = ("ingest_processor.lock", "convert_library.lock", "cover_enforcer.lock",
              "kindle_epub_fixer.lock", "restore_calibre_db.lock")
PROCESSED_DIRS = ("converted", "imported", "failed", "fixed_originals", "duplicate_resolutions", "duplicates")
INGEST_STATE_FILES = ("cwa_ingest_status", "cwa_ingest_retry_queue", "cwa_ingest_batch_dirty")
MIN_QT_KERNEL = (6, 0)


def _truthy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Ctx:
    """Where things are and who owns them. Tests point every path at a temp tree."""
    config: str = field(default_factory=paths.config_dir)
    app: str = field(default_factory=lambda: paths.APP_DIR)
    library: str = field(default_factory=lambda: os.environ.get("CWA_LIBRARY_DIR") or paths.DEFAULT_LIBRARY_DIR)
    calibre_dir: str = field(default_factory=lambda: os.environ.get("CWA_CALIBRE_DIR") or "/app/calibre")
    usr_bin: str = "/usr/bin"
    release_dir: str = field(default_factory=lambda: os.path.dirname(paths.release_file("x")))
    tmp: str = "/tmp"
    user: str = field(default_factory=lambda: os.environ.get("CWA_APP_USER", "abc"))
    uid: Optional[int] = None
    gid: Optional[int] = None
    network_share: bool = field(default_factory=lambda: _truthy(os.environ.get("NETWORK_SHARE_MODE")))
    fix_mode: str = field(default_factory=lambda: (os.environ.get("CWA_FIX_OWNERSHIP") or "auto").strip().lower())
    chown: Optional[Callable[[str, bool], bool]] = None   # (path, recursive) -> ok
    fix_volume_ownership: bool = False
    ingest: Optional[str] = None   # the ingest folder; resolved in __post_init__

    def __post_init__(self):
        if self.ingest is None:
            # dirs.json only as the deprecated fallback (see dirs_json_notice)
            self.ingest = ((os.environ.get("CWA_INGEST_DIR") or os.environ.get("WATCH_FOLDER") or "").strip()
                           or (self.dirs_json().get("ingest_folder") or "").strip()
                           or paths.DEFAULT_INGEST_DIR)
        if self.uid is None:
            try:
                pw = pwd.getpwnam(self.user)
                self.uid, self.gid = pw.pw_uid, pw.pw_gid
            except KeyError:
                self.uid, self.gid = os.getuid(), os.getgid()
        if self.chown is None:
            self.chown = self._chown

    def _chown(self, path: str, recursive: bool) -> bool:
        if os.geteuid() != 0:
            return True
        ok = True

        def one(p):
            nonlocal ok
            try:
                os.lchown(p, self.uid, self.gid)
            except OSError as e:
                ok = False
                log.warning("could not chown %s: %s", p, e)
        one(path)
        if recursive and os.path.isdir(path) and not os.path.islink(path):
            for dirpath, dirs, files in os.walk(path):
                for name in dirs + files:
                    one(os.path.join(dirpath, name))
        return ok

    @property
    def owner(self) -> str:
        return f"{self.uid}:{self.gid}"

    def cfg(self, *parts) -> str:
        return os.path.join(self.config, *parts)

    @property
    def app_db(self) -> str:
        return self.cfg("app.db")

    def dirs_json(self) -> dict:
        """The old dirs.json beside the code, if one is still there (deprecated)."""
        try:
            with open(os.path.join(self.app, "dirs.json"), encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}


# ── cwa-init ──────────────────────────────────────────────────────────────
def verify_environment(ctx: Ctx) -> bool:
    import platform
    arch = platform.machine()
    if arch not in ("x86_64", "aarch64"):
        log.warning("unsupported architecture %s; CWA is built for x86_64 and aarch64", arch)
    for d in (ctx.app, ctx.config, ctx.library, ctx.calibre_dir):
        if not os.path.isdir(d):
            log.error("essential directory %s does not exist", d)
            return False
        if not os.access(d, os.R_OK):
            log.error("essential directory %s is not readable", d)
            return False
    for name in ("CWA_RELEASE",):
        if not os.path.isfile(os.path.join(ctx.release_dir, name)):
            log.warning("expected file %s does not exist", os.path.join(ctx.release_dir, name))
    return True


def setup_imagemagick(ctx: Ctx) -> None:
    for im in ("/etc/ImageMagick-6", "/etc/ImageMagick-7"):
        if os.path.isdir(im) and os.geteuid() == 0:
            target = os.path.join(im, "policy.xml")
            try:
                if os.path.lexists(target):
                    if os.path.isdir(target) and not os.path.islink(target):
                        shutil.rmtree(target)
                    else:
                        os.remove(target)
                os.symlink("/defaults/policy.xml", target)
            except OSError as e:
                log.warning("could not link %s: %s", target, e)


def small_files(ctx: Ctx) -> None:
    secrets = ctx.cfg("client_secrets.json")
    if not os.path.exists(secrets):
        with open(secrets, "w") as f:
            f.write("{}\n")
        ctx.chown(secrets, False)
    profiles = ctx.cfg("user_profiles.json")
    if not os.path.exists(profiles):
        with open(profiles, "w") as f:
            f.write("{\n}\n")
        ctx.chown(profiles, False)
    kepubify = os.path.join(ctx.usr_bin, "kepubify")
    if os.path.isfile(kepubify) and not os.access(kepubify, os.X_OK):
        try:
            os.chmod(kepubify, os.stat(kepubify).st_mode | 0o111)
        except OSError:
            pass
    os.makedirs(os.path.join(ctx.app, "cps", "cache"), exist_ok=True)


def decide_ownership_pass(ctx: Ctx) -> bool:
    """Walking a large library every boot is slow (very slow on NFS/SMB), so the
    recursive pass only runs when the app user's UID:GID differs from the last
    recorded pass. CWA_FIX_OWNERSHIP=always|never overrides."""
    marker = ctx.cfg(".cwa_ownership")
    try:
        with open(marker) as f:
            recorded = f.read().strip()
    except OSError:
        recorded = ""
    if ctx.fix_mode == "always":
        run = True
    elif ctx.fix_mode == "never":
        run = False
    else:
        run = recorded != ctx.owner
    if run:
        log.info("ownership pass over volumes will run (recorded: %r, now: %r, CWA_FIX_OWNERSHIP=%s)",
                 recorded or "none", ctx.owner, ctx.fix_mode)
    else:
        log.info("volume ownership unchanged (%s); skipping recursive chown. "
                 "Set CWA_FIX_OWNERSHIP=always to force it.", ctx.owner)
    ctx.fix_volume_ownership = run
    return run


def first_ownership(ctx: Ctx) -> None:
    cache = os.path.join(ctx.app, "cps", "cache")
    if ctx.network_share:
        log.info("NETWORK_SHARE_MODE=true; skipping chown of %s", ctx.config)
    elif ctx.fix_volume_ownership:
        ctx.chown(ctx.config, True)
    else:
        ctx.chown(ctx.config, False)   # /config itself must stay writable
    ctx.chown(cache, True)


def _drop_to_app_user(ctx: Ctx):
    if os.geteuid() != 0:
        return None
    uid, gid, name = ctx.uid, ctx.gid, ctx.user

    def drop():
        try:
            os.initgroups(name, gid)
        except OSError:
            pass
        os.setgid(gid)
        os.setuid(uid)
    return drop


def create_app_db(ctx: Ctx, python: Optional[str] = None) -> None:
    """First boot: let the web app create app.db (as the app user), then fall
    back to the shipped empty one."""
    if os.path.exists(ctx.app_db):
        return
    log.info("first run, creating app.db")
    env = dict(os.environ, CALIBRE_DBPATH=ctx.config)
    cps_py = os.path.join(ctx.app, "cps.py")
    if os.path.isfile(cps_py):
        argv = [python or sys.executable, cps_py, "-d"]
    else:  # a pip install ships the cps package without the cps.py launcher
        argv = [python or sys.executable, "-c", "from cps.main import main; main()", "-d"]
        env["PYTHONPATH"] = os.pathsep.join(p for p in (ctx.app, env.get("PYTHONPATH", "")) if p)
    try:
        subprocess.run(argv, cwd=ctx.app, env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300,
                       preexec_fn=_drop_to_app_user(ctx))
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("cps.py -d failed: %s", e)
    if not os.path.exists(ctx.app_db):
        shipped = os.path.join(ctx.app, "empty_library", "app.db")
        if os.path.exists(shipped):
            log.info("no app.db created; copying the shipped empty one")
            shutil.copy2(shipped, ctx.app_db)
            ctx.chown(ctx.app_db, False)


def ensure_dir(ctx: Ctx, path: str) -> None:
    """Create and own a folder. With NETWORK_SHARE_MODE an existing folder keeps
    its owner; only a missing one is created (#1531). Parents made on the way are
    handed over too."""
    made, parent = [], path
    while parent and not os.path.isdir(parent):
        made.append(parent)
        parent = os.path.dirname(parent)
    os.makedirs(path, exist_ok=True)
    for d in made or ([] if ctx.network_share else [path]):
        ctx.chown(d, False)


def required_dirs(ctx: Ctx) -> None:
    for name in PROCESSED_DIRS:
        ensure_dir(ctx, ctx.cfg("processed_books", name))
    ensure_dir(ctx, ctx.cfg("log_archive"))
    ensure_dir(ctx, ctx.cfg(".cwa_conversion_tmp"))
    ingest = ctx.ingest
    if ingest:
        try:
            os.makedirs(ingest, exist_ok=True)
        except OSError:
            pass
        if ctx.network_share:
            # any ingest folder, not just the default path: it is usually the share (#1531)
            log.info("NETWORK_SHARE_MODE=true; skipping chown of %s", ingest)
        elif ctx.fix_volume_ownership:
            ctx.chown(ingest, True)
        else:
            ctx.chown(ingest, False)   # the watcher needs the folder; contents left alone
    hand_over_new_originals(ctx)
    ensure_dir(ctx, ctx.cfg(".config", "calibre", "plugins"))


def hand_over_new_originals(ctx: Ctx) -> None:
    """Docker creates a mounted folder that is missing on the host as root, and then nobody can
    put books in it. Only that case: a folder with anything in it, or another owner, is left alone."""
    root = os.environ.get("CWA_ORIGINALS_DIR", "").strip() or paths.DEFAULT_ORIGINALS_DIR
    try:
        if not ctx.network_share and os.stat(root).st_uid == 0 and not os.listdir(root):
            ctx.chown(root, False)
    except OSError:
        pass   # not mounted, or not readable


def remove_stale_locks(ctx: Ctx) -> int:
    removed = 0
    for name in LOCK_FILES:
        p = os.path.join(ctx.tmp, name)
        if os.path.isfile(p):
            try:
                os.remove(p)
                removed += 1
                log.info("removed leftover %s", name)
            except OSError:
                pass
    return removed


def force_dark_theme(ctx: Ctx) -> None:
    """Deliberate until the 5.0 UI ships (commit 1a5a8bb): the old UI's light
    theme is unmaintained."""
    try:
        con = sqlite3.connect(ctx.app_db, timeout=30)
    except sqlite3.Error:
        return
    try:
        try:
            con.execute("UPDATE settings SET config_theme = 1")
        except sqlite3.Error:
            pass
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(user)")}
            if "theme" in cols:
                con.execute("UPDATE user SET theme = 1 WHERE theme IS NULL OR theme != 1")
        except sqlite3.Error:
            pass
        con.commit()
    finally:
        con.close()


def final_ownership(ctx: Ctx) -> None:
    """The app dir always (an image update resets it); the volumes only when the
    pass is due. Recorded only when every chown worked, so a failure is retried
    next boot."""
    ingest = ctx.ingest
    targets = [ctx.config, ctx.app, ctx.library, ingest]
    for value in ctx.dirs_json().values():   # folders an old dirs.json still names
        if isinstance(value, str) and value.strip() and value.strip() not in targets:
            targets.append(value.strip())
    volumes = (ctx.config, ctx.library, ingest)
    failed = False
    for d in targets:
        if ctx.network_share and any(d == v or d.startswith(v.rstrip("/") + "/") for v in volumes):
            log.info("NETWORK_SHARE_MODE=true; skipping chown of %s", d)
            continue
        if d != ctx.app and not ctx.fix_volume_ownership:
            continue
        if not ctx.chown(d, True):
            failed = True
            log.warning("could not set ownership of %s", d)
    if ctx.fix_volume_ownership and not failed:
        marker = ctx.cfg(".cwa_ownership")
        try:
            with open(marker, "w") as f:
                f.write(ctx.owner + "\n")
            ctx.chown(marker, False)
        except OSError:
            pass


def _kernel_version() -> tuple:
    rel = os.uname().release.split("-", 1)[0]
    parts = []
    for p in rel.split("."):
        m = re.match(r"\d+", p)
        parts.append(int(m.group()) if m else 0)
    return tuple(parts)


def qt6_compat(ctx: Ctx) -> None:
    """Hosts with a kernel older than 6.0 can't load calibre's Qt6 libraries
    unless their .note.ABI-tag is stripped (once; a sentinel remembers)."""
    sentinel = os.path.join(ctx.calibre_dir, ".qt6_processed")
    if os.path.exists(sentinel) or not os.path.isdir(ctx.calibre_dir):
        return
    if _kernel_version() >= MIN_QT_KERNEL:
        log.info("[qt6] kernel %s >= 6.0: Qt6 libs left intact", os.uname().release)
    elif shutil.which("strip") and shutil.which("readelf"):
        log.info("[qt6] kernel %s < 6.0: stripping .note.ABI-tag from Qt6 libs (features may be limited)",
                 os.uname().release)
        import glob
        for lib in sorted(glob.glob(os.path.join(ctx.calibre_dir, "lib", "libQt6*.so*"))):
            try:
                sections = subprocess.run(["readelf", "-S", lib], capture_output=True, text=True, timeout=10).stdout
                if ".note.ABI-tag" in sections:
                    subprocess.run(["strip", "--remove-section=.note.ABI-tag", lib], timeout=10, check=False)
            except (OSError, subprocess.SubprocessError) as e:
                log.warning("[qt6] %s: %s", os.path.basename(lib), e)
    else:
        log.warning("[qt6] 'strip' not available; cannot strip ABI tags")
    try:
        open(sentinel, "a").close()
    except OSError:
        log.warning("[qt6] could not write %s; the check will repeat next start", sentinel)


# ── calibre-binaries-setup ────────────────────────────────────────────────
def _calibredb_version() -> str:
    try:
        out = subprocess.run(["calibredb", "--version"], capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def calibre_binaries(ctx: Ctx) -> bool:
    """Run calibre's postinstall once (it puts calibredb & co. on PATH)."""
    if not os.path.isfile(os.path.join(ctx.usr_bin, "apt")):
        log.info("not a Debian/Ubuntu base; skipping calibre postinstall")
        return True
    version = _calibredb_version()
    if re.search(r"calibredb.*calibre \d+\.\d+", version):
        log.info("calibre already installed: %s", version)
        return True
    post = os.path.join(ctx.calibre_dir, "calibre_postinstall")
    if not os.path.isfile(post):
        log.error("calibre_postinstall not found at %s", post)
        return False
    if not os.access(post, os.X_OK):
        try:
            os.chmod(post, os.stat(post).st_mode | 0o111)
        except OSError:
            log.error("cannot make %s executable", post)
            return False
    log.info("installing calibre (calibre_postinstall), this can take a few minutes")
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    try:
        ok = subprocess.run([post], env=env, timeout=300).returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("calibre_postinstall: %s", e)
        ok = False
    version = _calibredb_version()
    if version:
        if not ok:
            # desktop menu / shell completion fail on a headless host; the tools work (#1224)
            log.warning("calibre_postinstall reported an error, but the calibre tools work: %s", version)
        return True
    log.error("calibre setup failed")
    return False


def calibre_settings_ownership(ctx: Ctx) -> None:
    """calibre run as root (postinstall) leaves files such as global.py.json in
    the config's calibre folder owned by root; calibre running as the app user
    then can't rewrite them. With NETWORK_SHARE_MODE too: only what root made here
    changes hands, and calibredb imports nothing while it can't write to this folder."""
    if os.geteuid() != 0:
        return
    base = ctx.cfg(".config", "calibre")
    for dirpath, dirs, files in os.walk(base):
        for name in [dirpath] + [os.path.join(dirpath, f) for f in files]:
            try:
                if os.lstat(name).st_uid == 0:
                    ctx.chown(name, False)
            except OSError:
                pass


# ── cwa-auto-library ──────────────────────────────────────────────────────
def auto_library(ctx: Ctx) -> None:
    if _truthy(os.environ.get("DISABLE_LIBRARY_AUTOMOUNT")):
        log.info("DISABLE_LIBRARY_AUTOMOUNT set; skipping auto-library")
        return
    code = subprocess.run([sys.executable, os.path.join(paths.scripts_dir(), "auto_library.py")],
                          cwd=ctx.app).returncode
    if code != 0:
        log.warning("auto_library.py exited with %s", code)


DIRS_JSON_ENV = {"ingest_folder": "CWA_INGEST_DIR", "calibre_library_dir": "CWA_LIBRARY_DIR",
                 "tmp_conversion_dir": "CWA_TMP_DIR"}


def dirs_json_notice(ctx: Ctx) -> None:
    """dirs.json is gone: the library comes from Settings (app.db), the ingest and
    conversion folders from env vars or their defaults. An old file that still
    names other folders is honoured this release, with a warning."""
    data = ctx.dirs_json()
    defaults = {"ingest_folder": paths.DEFAULT_INGEST_DIR, "calibre_library_dir": paths.DEFAULT_LIBRARY_DIR,
                "tmp_conversion_dir": ctx.cfg(".cwa_conversion_tmp")}
    changed = {k: v.strip() for k, v in data.items()
               if k in DIRS_JSON_ENV and isinstance(v, str) and v.strip()
               and v.strip().rstrip("/") != defaults[k].rstrip("/")}
    if changed:
        hint = ", ".join(f"{DIRS_JSON_ENV[k]}={v}" for k, v in sorted(changed.items()))
        log.warning("dirs.json is deprecated and will be ignored from CWA 5.1. Set these environment "
                    "variables instead: %s", hint)


# ── cwa-process-recovery (root part) ──────────────────────────────────────
def ingest_state_ownership(ctx: Ctx) -> None:
    """Older versions left these root-owned; the worker (app user) must write them."""
    for name in INGEST_STATE_FILES:
        p = ctx.cfg(name)
        try:
            st = os.stat(p)
        except OSError:
            continue
        if st.st_uid != ctx.uid:
            if ctx.chown(p, False):
                log.info("handed %s to the app user", p)


# ── all of it ─────────────────────────────────────────────────────────────
def run_all(ctx: Optional[Ctx] = None) -> int:
    """The order s6 used. Returns 1 only when the environment is unusable."""
    ctx = ctx or Ctx()
    if not verify_environment(ctx):
        return 1
    steps = [
        ("imagemagick", setup_imagemagick), ("files", small_files),
        ("ownership", lambda c: (decide_ownership_pass(c), first_ownership(c))),
        ("app.db", create_app_db), ("folders", required_dirs), ("locks", remove_stale_locks),
        # No "binary paths" step any more: the web app finds calibre, kepubify and unrar
        # itself on every use (cps/paths.py), so nothing is written into app.db at boot.
        ("qt6", qt6_compat), ("calibre", calibre_binaries), ("calibre settings", calibre_settings_ownership),
        ("theme", force_dark_theme),
        ("final ownership", final_ownership), ("auto-library", auto_library), ("ingest state", ingest_state_ownership),
        ("dirs.json", dirs_json_notice),
    ]
    for name, step in steps:
        try:
            step(ctx)
        except Exception:
            log.exception("step %s failed; carrying on", name)
    return 0


# ── a pip install (cwa init / cwa run) ───────────────────────────────────
def host_ctx() -> Ctx:
    """No users to switch, no image to repair: everything belongs to whoever runs it."""
    import getpass
    calibre = shutil.which("calibredb") or shutil.which("ebook-convert")
    return Ctx(library=paths.library_mount_dir(), calibre_dir="",
               usr_bin=os.path.dirname(calibre) if calibre else "/usr/bin",
               tmp=paths.runtime_dir(), user=getpass.getuser(), uid=os.getuid(), gid=os.getgid(),
               network_share=False, fix_mode="never", chown=lambda _path, _recursive: True)


def host_folders(ctx: Ctx) -> bool:
    """The folders and small files the image ships or s6 created."""
    for d in (ctx.config, ctx.library, paths.ingest_dir(), paths.state_dir(), ctx.release_dir,
              os.environ.get("CACHE_DIR") or ctx.cfg("cache")):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError as e:
            log.error("cannot create %s: %s", d, e)
            return False
    if not os.access(ctx.config, os.W_OK):
        log.error("config folder %s is not writable", ctx.config)
        return False
    for name, text in (("client_secrets.json", "{}\n"), ("user_profiles.json", "{\n}\n")):
        if not os.path.exists(ctx.cfg(name)):
            with open(ctx.cfg(name), "w") as f:
                f.write(text)
    return True


def run_host(ctx: Optional[Ctx] = None) -> int:
    ctx = ctx or host_ctx()
    if not host_folders(ctx):
        return 1
    steps = [
        ("app.db", create_app_db), ("folders", required_dirs), ("locks", remove_stale_locks),
        ("theme", force_dark_theme),
        ("auto-library", auto_library),
        ("dirs.json", dirs_json_notice),
    ]
    for name, step in steps:
        try:
            step(ctx)
        except Exception:
            log.exception("step %s failed; carrying on", name)
    if not shutil.which("calibredb"):
        log.warning("calibre is not installed: EPUBs still import, other formats and conversions "
                    "need calibre's tools on PATH")
    return 0


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="[cwa-init] %(message)s")
    argv = sys.argv[1:] if argv is None else argv
    if "--host" in argv:
        return run_host()
    return run_all()


if __name__ == "__main__":
    sys.exit(main())
