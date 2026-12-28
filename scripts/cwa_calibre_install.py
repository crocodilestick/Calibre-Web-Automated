#!/usr/bin/env python3
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Install calibre for a pip install of CWA (``cwa install-calibre`` and the Settings
button). The Docker image has calibre already and never runs this.

One calibre version, the one the image pins, so it is tested once. The official
bundle is downloaded from calibre-ebook.com, slimmed with slim-calibre.sh (the same
cut as the image; PDF output kept) and unpacked into ``<state dir>/calibre``, which
``cwa`` puts on PATH. A machine that can't run that bundle is told why, and nothing
is downloaded: no older calibre as a fallback.

Standard library only: the web app imports it for the status, the worker runs it.
"""

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from types import SimpleNamespace
from typing import Callable, List, Optional

from cwa_paths import paths

# Keep in step with ARG CALIBRE_RELEASE in the Dockerfile (a unit test checks).
CALIBRE_VERSION = "9.21.0"
# calibre 9.20 moved to Qt 6.12, whose bundle needs glibc 2.38 (Debian 13, Ubuntu 24.04).
MIN_GLIBC = (2, 38)
MIN_KERNEL = (6, 0)          # older kernels need Qt's ABI tag stripped (binutils)
MIN_FREE_BYTES = 1200 * 1024 * 1024   # download + unpacked bundle before slimming
DOWNLOAD_BASE = os.environ.get("CWA_CALIBRE_DOWNLOAD_BASE", "https://download.calibre-ebook.com")
# calibre's own GitHub releases carry the same files: tried when the main host fails
MIRROR_BASE = "https://github.com/kovidgoyal/calibre/releases/download"
VERSION_FILE = ".cwa-calibre-version"
# kepubify goes beside calibre: 30-40x faster KEPUBs that keep the chapter files as they
# are (Kobo position sync needs that); calibre makes KEPUBs when it is missing. Keep in
# step with ARG KEPUBIFY_RELEASE in the Dockerfile (a unit test checks). The image builds
# it from source; here the release binary is checked against these hashes.
KEPUBIFY_VERSION = "v4.0.4"
KEPUBIFY_BASE = os.environ.get("CWA_KEPUBIFY_DOWNLOAD_BASE",
                               "https://github.com/pgaskin/kepubify/releases/download")
KEPUBIFY_ASSETS = {"x86_64": "kepubify-linux-64bit", "arm64": "kepubify-linux-arm64"}
KEPUBIFY_SHA256 = {
    "x86_64": "37d7628d26c5c906f607f24b36f781f306075e7073a6fe7820a751bb60431fc5",
    "arm64": "5a15b8f6f6a96216c69330601bca29638cfee50f7bf48712795cff88ae2d03a3",
}
ARCHES = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "arm64", "arm64": "arm64"}
# System libraries calibre's bundle loads but does not ship (the Docker image installs the
# same set), with their Debian 13 / Ubuntu 24.04 packages. Without libEGL and libOpenGL,
# for one, every conversion that touches Qt (MOBI, AZW3, covers) fails.
SYSTEM_LIBS = {
    "libEGL.so.1": "libegl1", "libOpenGL.so.0": "libopengl0", "libGLX.so.0": "libglx0",
    "libgbm.so.1": "libgbm1", "libdrm.so.2": "libdrm2", "libxcb-dri3.so.0": "libxcb-dri3-0",
    "libnss3.so": "libnss3", "libxkbcommon.so.0": "libxkbcommon0", "libasound.so.2": "libasound2t64",
    "libXi.so.6": "libxi6", "libXtst.so.6": "libxtst6", "libXrandr.so.2": "libxrandr2",
    "libxkbfile.so.1": "libxkbfile1", "libXcomposite.so.1": "libxcomposite1",
    "libXcursor.so.1": "libxcursor1", "libXfixes.so.3": "libxfixes3", "libXrender.so.1": "libxrender1",
    "libXdamage.so.1": "libxdamage1", "libfontconfig.so.1": "libfontconfig1",
}


class InstallError(Exception):
    pass


def install_dir() -> str:
    return os.environ.get("CWA_CALIBRE_INSTALL_DIR") or os.path.join(paths.state_dir(), "calibre")


def download_url(arch: str, version: str = CALIBRE_VERSION) -> str:
    return f"{DOWNLOAD_BASE}/{version}/calibre-{version}-{arch}.txz"


def download_urls(arch: str, version: str = CALIBRE_VERSION) -> List[str]:
    return [download_url(arch, version), f"{MIRROR_BASE}/v{version}/calibre-{version}-{arch}.txz"]


def kepubify_url(arch: str) -> str:
    return f"{KEPUBIFY_BASE}/{KEPUBIFY_VERSION}/{KEPUBIFY_ASSETS[arch]}"


def install_kepubify(folder: str, arch: str, opener=None, cancelled: Optional[Callable] = None) -> str:
    """Put kepubify into `folder` (calibre's, which `cwa` keeps on PATH). Returns its path."""
    import hashlib
    opener = opener or urllib.request.urlopen
    cancelled = cancelled or (lambda: False)
    if arch not in KEPUBIFY_ASSETS:
        raise InstallError(f"no kepubify build for {arch}")
    dest = os.path.join(folder, "kepubify")
    part = dest + ".part"
    req = urllib.request.Request(kepubify_url(arch), headers={"User-Agent": "calibre-web-automated"})
    digest = hashlib.sha256()
    try:
        with opener(req, timeout=60) as resp, open(part, "wb") as out:
            while True:
                if cancelled():
                    raise InstallError("cancelled")
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != KEPUBIFY_SHA256[arch]:
            raise InstallError("kepubify download does not match its checksum")
        os.chmod(part, 0o755)
        os.replace(part, dest)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return dest


def _add_kepubify(folder: str, arch: str, progress: Callable, cancelled: Callable, opener=None) -> None:
    """kepubify is a nice-to-have: a failed download is reported, never fatal."""
    if os.access(os.path.join(folder, "kepubify"), os.X_OK):
        return
    progress(None, f"Downloading kepubify {KEPUBIFY_VERSION}")
    try:
        install_kepubify(folder, arch, opener, cancelled)
    except (OSError, InstallError) as e:   # URLError and HTTPError are OSErrors
        if str(e) == "cancelled":
            raise
        progress(None, f"kepubify could not be installed ({e}); calibre makes KEPUBs instead")


def _version_tuple(text: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", text)[:2])


def same_version(a: Optional[str], b: Optional[str]) -> bool:
    """calibre prints 9.21 for 9.21.0."""
    def norm(v):
        parts = [int(x) for x in re.findall(r"\d+", v or "")]
        while parts and parts[-1] == 0:
            parts.pop()
        return parts
    return bool(a and b) and norm(a) == norm(b)


def glibc_version() -> Optional[str]:
    """'2.41', or None on musl (Alpine) and other C libraries."""
    try:
        value = os.confstr("CS_GNU_LIBC_VERSION") or ""
    except (ValueError, OSError, AttributeError):
        return None
    m = re.match(r"glibc (\d+\.\d+)", value)
    return m.group(1) if m else None


def known_libraries() -> Optional[set]:
    """Shared libraries the dynamic linker knows (``ldconfig -p``), None when unknown."""
    tool = shutil.which("ldconfig") or next((p for p in ("/sbin/ldconfig", "/usr/sbin/ldconfig")
                                             if os.access(p, os.X_OK)), None)
    if not tool:
        return None
    try:
        out = subprocess.run([tool, "-p"], capture_output=True, text=True, timeout=20, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    names = {line.split()[0] for line in out.splitlines()[1:] if line.strip()}
    return names or None


def missing_system_packages(libraries: Optional[set]) -> List[str]:
    if libraries is None:
        return []
    return sorted({pkg for lib, pkg in SYSTEM_LIBS.items() if lib not in libraries})


def check_machine(machine: Optional[str] = None, glibc: Optional[str] = "detect",
                  kernel: Optional[str] = None, system: Optional[str] = None,
                  free_bytes: Optional[int] = None, which: Callable = shutil.which,
                  libraries="detect") -> dict:
    """Can this machine run the pinned calibre bundle? Arguments are for tests."""
    system = system or platform.system()
    machine = (machine or platform.machine()).lower()
    glibc = glibc_version() if glibc == "detect" else glibc
    kernel = kernel or platform.release()
    problems: List[str] = []
    notes: List[str] = []
    arch = ARCHES.get(machine)
    if system != "Linux":
        problems.append(f"calibre's bundle is for Linux; this is {system}. Install calibre from "
                        "calibre-ebook.com yourself, or use Docker.")
    elif arch is None:
        problems.append(f"calibre publishes Linux builds for x86_64 and arm64 only; this machine is {machine}. "
                        "On a 32-bit system use Docker, or your distribution's calibre package.")
    if system == "Linux":
        if glibc is None:
            problems.append("this system's C library is not glibc (Alpine uses musl); calibre's bundle "
                            "needs glibc. Use Docker, or your distribution's calibre package.")
        elif _version_tuple(glibc) < MIN_GLIBC:
            need = ".".join(map(str, MIN_GLIBC))
            problems.append(f"glibc {glibc} is too old for calibre {CALIBRE_VERSION}, which needs {need} "
                            "(Debian 13, Ubuntu 24.04 or newer). Use Docker on this machine.")
        if _version_tuple(kernel) < MIN_KERNEL:
            if which("strip") and which("readelf"):
                notes.append(f"kernel {kernel} is older than 6.0: calibre's Qt libraries are adapted "
                             "after unpacking, and some features may be limited")
            else:
                problems.append(f"kernel {kernel} is older than 6.0: calibre's Qt libraries need adapting "
                                "with binutils (apt install binutils), then try again")
        libraries = known_libraries() if libraries == "detect" else libraries
        missing = missing_system_packages(libraries)
        if missing:
            problems.append("calibre needs system libraries this machine lacks. Install them first: "
                            f"sudo apt install {' '.join(missing)}")
        elif libraries is None:
            notes.append("could not list the system libraries (no ldconfig); if conversions fail, "
                         "install calibre's runtime libraries (see packaging/README.md)")
        for tool in ("tar", "xz", "bash"):
            if not which(tool):
                problems.append(f"'{tool}' is needed to unpack calibre (apt install {'xz-utils' if tool == 'xz' else tool})")
    if free_bytes is None:
        target = install_dir()
        probe = target
        while probe and not os.path.isdir(probe):
            probe = os.path.dirname(probe)
        try:
            free_bytes = shutil.disk_usage(probe or "/").free
        except OSError:
            free_bytes = None
    if free_bytes is not None and free_bytes < MIN_FREE_BYTES:
        problems.append(f"about 1.2 GB of free space is needed while installing; "
                        f"{free_bytes // (1024 * 1024)} MB is free")
    return {"ok": not problems, "arch": arch, "machine": machine, "glibc": glibc, "kernel": kernel,
            "problems": problems, "notes": notes, "version": CALIBRE_VERSION}


def calibre_version(calibredb: str) -> Optional[str]:
    try:
        out = subprocess.run([calibredb, "--version"], capture_output=True, text=True, timeout=60,
                             env=paths.calibre_env(), check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"calibre ([\d.]+)", out.stdout or "")
    return m.group(1) if (out.returncode == 0 and m) else None


def status(run_version: bool = True) -> dict:
    """What the web app shows: is calibre there, where, which version, ours or not."""
    ours = install_dir()
    found = shutil.which("calibredb")
    if not found and os.access(os.path.join(ours, "calibredb"), os.X_OK):
        found = os.path.join(ours, "calibredb")
    installed_by_cwa = bool(found) and os.path.realpath(os.path.dirname(found)) == os.path.realpath(ours)
    version = None
    if installed_by_cwa:
        try:
            with open(os.path.join(ours, VERSION_FILE)) as f:
                version = f.read().strip() or None
        except OSError:
            pass
    if found and not version and run_version:
        version = calibre_version(found)
    return {"found": bool(found), "path": os.path.dirname(found) if found else None, "version": version,
            "installed_by_cwa": installed_by_cwa, "install_dir": ours, "pinned_version": CALIBRE_VERSION}


def _download(url: str, dest: str, progress: Callable, cancelled: Callable, opener=None) -> None:
    opener = opener or urllib.request.urlopen
    req = urllib.request.Request(url, headers={"User-Agent": "calibre-web-automated"})
    with opener(req, timeout=60) as resp, open(dest, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            if cancelled():
                raise InstallError("cancelled")
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                progress(0.65 * done / total, f"Downloading calibre {CALIBRE_VERSION}: "
                                              f"{done // 2**20} of {total // 2**20} MB")
            else:
                progress(None, f"Downloading calibre {CALIBRE_VERSION}: {done // 2**20} MB")
    if total and done != total:
        raise InstallError(f"download stopped after {done} of {total} bytes; try again")


def install(progress: Optional[Callable] = None, cancelled: Optional[Callable] = None,
            force: bool = False, check: Optional[dict] = None, opener=None,
            run: Callable = subprocess.run) -> str:
    """Download, unpack, slim and verify calibre into install_dir(). Returns its version."""
    progress = progress or (lambda fraction, message: None)
    cancelled = cancelled or (lambda: False)
    check = check or check_machine()
    if not check["ok"]:
        raise InstallError("; ".join(check["problems"]))
    target = install_dir()
    if not force and os.path.isfile(os.path.join(target, VERSION_FILE)):
        with open(os.path.join(target, VERSION_FILE)) as f:
            if f.read().strip() == CALIBRE_VERSION:
                # installs from before kepubify came along get it now
                _add_kepubify(target, check["arch"], progress, cancelled, opener)
                progress(1.0, f"calibre {CALIBRE_VERSION} is already installed")
                return CALIBRE_VERSION
    work = target + ".partial"
    shutil.rmtree(work, ignore_errors=True)
    unpacked = os.path.join(work, "calibre")
    os.makedirs(unpacked)
    try:
        archive = os.path.join(work, "calibre.txz")
        urls = download_urls(check["arch"])
        for n, url in enumerate(urls):
            try:
                _download(url, archive, progress, cancelled, opener)
                break
            except (OSError, InstallError) as e:   # URLError and HTTPError are OSErrors
                if str(e) == "cancelled" or n == len(urls) - 1:
                    raise
                progress(None, f"{url.split('/')[2]} failed ({e}); trying calibre's GitHub releases")
        progress(0.7, "Unpacking calibre")
        proc = run(["tar", "-xJf", archive, "-C", unpacked], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise InstallError(f"unpacking failed: {(proc.stderr or '').strip()[-300:]}")
        os.remove(archive)
        if cancelled():
            raise InstallError("cancelled")
        progress(0.85, "Removing the parts of calibre CWA never uses")
        proc = run(["bash", os.path.join(paths.scripts_dir(), "slim-calibre.sh"), unpacked],
                   capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise InstallError(f"slimming failed: {(proc.stderr or proc.stdout or '').strip()[-300:]}")
        if _version_tuple(check["kernel"]) < MIN_KERNEL:
            import cwa_init
            cwa_init.qt6_compat(SimpleNamespace(calibre_dir=unpacked))
        progress(0.95, "Checking calibre")
        got = calibre_version(os.path.join(unpacked, "calibredb"))
        if not same_version(got, CALIBRE_VERSION):
            raise InstallError(f"the unpacked calibre does not run (calibredb --version gave {got!r})")
        _add_kepubify(unpacked, check["arch"], progress, cancelled, opener)
        with open(os.path.join(unpacked, VERSION_FILE), "w") as f:
            f.write(CALIBRE_VERSION + "\n")
        old = target + ".old"
        shutil.rmtree(old, ignore_errors=True)
        if os.path.exists(target):
            os.rename(target, old)
        os.rename(unpacked, target)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    progress(1.0, f"calibre {CALIBRE_VERSION} installed")
    return CALIBRE_VERSION


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="cwa install-calibre",
                                     description=f"Download calibre {CALIBRE_VERSION} (slimmed) and kepubify {KEPUBIFY_VERSION} for CWA.")
    parser.add_argument("--check", action="store_true", help="only check whether this machine can run it")
    parser.add_argument("--force", action="store_true", help="reinstall even if this version is installed")
    args = parser.parse_args(argv)
    check = check_machine()
    print(f"calibre {CALIBRE_VERSION} for {check['machine']}, glibc {check['glibc'] or 'none'}, "
          f"kernel {check['kernel']}")
    for note in check["notes"]:
        print(f"  note: {note}")
    if not check["ok"]:
        for problem in check["problems"]:
            print(f"  cannot install: {problem}")
        print("EPUB import works without calibre; other formats and conversions need it.")
        return 1
    if args.check:
        print(f"OK: this machine can run calibre {CALIBRE_VERSION}; it would go to {install_dir()}")
        return 0
    last = {"message": "", "step": -1}

    def show(fraction, message):
        if not message or message == last["message"]:
            return
        if message.startswith("Downloading") and fraction is not None:
            step = int(fraction / 0.65 * 10)   # every 10 % of the download
            if step == last["step"]:
                return
            last["step"] = step
        last["message"] = message
        print(f"  {message}", flush=True)

    try:
        version = install(progress=show, force=args.force, check=check)
    except InstallError as e:
        print(f"failed: {e}", file=sys.stderr)
        return 1
    kepubify = "and kepubify are" if os.access(os.path.join(install_dir(), "kepubify"), os.X_OK) else "is"
    print(f"calibre {version} {kepubify} in {install_dir()}. CWA finds them by itself; no restart needed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
