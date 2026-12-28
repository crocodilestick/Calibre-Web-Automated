# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Gives the scripts ``cps/library/plugin_store.py`` without importing the ``cps`` package.

    from cwa_plugin_store import plugin_store
    plugin_store.runs_on_import("epub")
"""

import importlib.util
import os
import sys

import cwa_paths  # noqa: F401 - registers cps/paths.py, which plugin_store looks up

_NAME = "cwa_plugin_store_impl"

plugin_store = sys.modules.get("cps.library.plugin_store") or sys.modules.get(_NAME)
if plugin_store is None:
    _file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "cps", "library", "plugin_store.py")
    _spec = importlib.util.spec_from_file_location(_NAME, _file)
    plugin_store = importlib.util.module_from_spec(_spec)
    sys.modules[_NAME] = plugin_store
    _spec.loader.exec_module(plugin_store)
