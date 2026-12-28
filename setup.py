# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Wheel layout. Static metadata lives in pyproject.toml; this file maps folders and
prepares the README for PyPI.

The code expects cps/, scripts/, empty_library/, koreader/ and frontend/build/ to
sit side by side (cps/paths.py: APP_DIR). The wheel keeps that: everything goes
under one directory, ``calibre_web_automated/``, and the ``cwa`` command puts
that directory on sys.path, the way the image runs from /app/calibre-web-automated.

Build with packaging/build-wheel.sh: it builds the web app and the translations
first, which the git checkout does not contain.
"""

import os
import re

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = os.path.dirname(os.path.abspath(__file__))
PKG = "calibre_web_automated"

# (folder in the checkout, its name in the wheel)
TREES = [
    ("cps", "cps"),
    ("scripts", "scripts"),
    ("empty_library", "empty_library"),
    ("koreader", "koreader"),
    (os.path.join("frontend", "build"), "frontend.build"),
]
SKIP_DIRS = {"__pycache__", "node_modules"}
# files at the top of the checkout the code needs in APP_DIR: kobo.py imports
# kobo_sync_utils; cps.py is the launcher. requirements.txt stays out: the start-up
# dependency check would then demand every Docker extra (python-ldap and all).
ROOT_FILES = ["cps.py", "kobo_sync_utils.py"]


def _packages():
    """One package per tree; BuildPy copies each tree whole, so folder names
    that are not Python identifiers (cwasync.koplugin, _app) need no care."""
    packages = [PKG]
    package_dir = {PKG: os.path.join("packaging", PKG)}
    for src, dotted in TREES:
        if not os.path.isdir(os.path.join(ROOT, src)):
            if src.startswith("frontend"):
                print(f"warning: {src} is missing; run packaging/build-wheel.sh (the web app will not load)")
            continue
        name = f"{PKG}.{dotted}"
        packages.append(name)
        package_dir[name] = src
    return packages, package_dir


class BuildPy(build_py):
    """Copy the ROOT_FILES next to the trees, and every file of each tree (templates, static, .mo, .sql, .sh, the empty
    databases, the built web app, the KOReader plugin, sub-packages)."""

    def find_data_files(self, package, src_dir):
        files = super().find_data_files(package, src_dir)
        if package == PKG:
            return files
        out = set(files)
        top = os.path.normpath(src_dir)
        for dirpath, dirs, names in os.walk(top):
            rel = os.path.relpath(dirpath, top)
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS
                       and not (package.endswith(".cps") and rel == "." and d == "cache")]
            for n in names:
                if n.endswith((".pyc", ".pyo")):
                    continue
                if rel == "." and n.endswith(".py"):
                    continue  # the package's own modules: build_py copies those
                out.add(os.path.join(dirpath, n))
        return sorted(out)

    def run(self):
        super().run()
        target = os.path.join(self.build_lib, PKG)
        for name in ROOT_FILES:
            self.copy_file(os.path.join(ROOT, name), os.path.join(target, name))


def _long_description():
    """README.md for the PyPI page, which can't follow links into the repository:
    point them at this version's tag on GitHub."""
    with open(os.path.join(ROOT, "packaging", PKG, "_version.py"), encoding="utf-8") as f:
        tag = "v" + re.search(r'^VERSION = "(.+)"', f.read(), re.M).group(1)
    repo = "crocodilestick/Calibre-Web-Automated"

    def absolute(match):
        before, path = match.groups()
        if path.startswith("README_images/"):
            return f"{before}https://raw.githubusercontent.com/{repo}/{tag}/{path}"
        return f"{before}https://github.com/{repo}/blob/{tag}/{path}"

    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        return re.sub(r'(\]\(|(?:src|href)=")(?![a-z]+:|#)([^)"\s]+)', absolute, f.read())


packages, package_dir = _packages()
setup(
    long_description=_long_description(),
    long_description_content_type="text/markdown",
    packages=packages,
    package_dir=package_dir,
    cmdclass={"build_py": BuildPy},
)
