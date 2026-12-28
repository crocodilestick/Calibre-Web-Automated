# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Gives the scripts ``cps/paths.py`` without importing the ``cps`` package.

``import cps.paths`` would run ``cps/__init__.py``, which builds the Flask
app. This loads the one file by path instead. When the web process has
already imported ``cps.paths``, that same module is reused.

    from cwa_paths import paths
    paths.config_dir()
"""

import importlib.util
import os
import sys

_existing = sys.modules.get("cps.paths")
if _existing is not None:
    paths = _existing
else:
    _file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cps", "paths.py")
    _spec = importlib.util.spec_from_file_location("cwa_paths_impl", _file)
    paths = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(paths)
    sys.modules.setdefault("cwa_paths_impl", paths)
