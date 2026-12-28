# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The test server itself."""

import socket
import urllib.request
from urllib.parse import urlsplit

import pytest

pytestmark = pytest.mark.webapp


def test_idle_connection_does_not_block(live_server):
    url = urlsplit(live_server)
    with socket.create_connection((url.hostname, url.port)):
        with urllib.request.urlopen(live_server + "/i18n.js", timeout=5) as answer:
            assert answer.status == 200
