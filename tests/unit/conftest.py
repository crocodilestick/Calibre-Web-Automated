# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import sys

import pytest


@pytest.fixture
def restore_modules():
    """For tests that load one module against stand-ins: puts the real modules back afterwards."""
    before = dict(sys.modules)
    yield
    sys.modules.clear()
    sys.modules.update(before)
