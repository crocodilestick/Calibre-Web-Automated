# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Gives the scripts ``cps/library/kepub_names.py`` without importing the ``cps`` package."""

import importlib.util
import os

_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "cps", "library", "kepub_names.py")
_spec = importlib.util.spec_from_file_location("cwa_kepub_names_module", _file)
kepub_names = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kepub_names)
