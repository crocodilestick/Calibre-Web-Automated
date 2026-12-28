# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Metadata provider used only by the soak harness (tests/soak).

It exists only when CWA_SOAK_PROVIDER_URL is set; otherwise importing it raises
ImportError, which the provider loader skips. It calls tests/soak/fault_server.py, which
answers fast, slowly, with 429 or not at all, so the harness can measure what a bad
provider does to everyone else.
"""

import os

if not os.environ.get("CWA_SOAK_PROVIDER_URL"):
    raise ImportError("soak provider disabled")

from typing import List, Optional

import requests

from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata

_URL = os.environ["CWA_SOAK_PROVIDER_URL"].rstrip("/")
# Unset on purpose by default: some real providers have no timeout, and that is a case
# the harness has to cover.
_TIMEOUT = float(os.environ["CWA_SOAK_PROVIDER_TIMEOUT"]) if os.environ.get("CWA_SOAK_PROVIDER_TIMEOUT") else None


class SoakFake(Metadata):
    __name__ = "Soak fake"
    __id__ = "soakfake"

    def search(self, query: str, generic_cover: str = "", locale: str = "en") -> Optional[List[MetaRecord]]:
        response = requests.get(f"{_URL}/search", params={"q": query}, timeout=_TIMEOUT)
        response.raise_for_status()
        source = MetaSourceInfo(id=self.__id__, description=self.__name__, link=_URL)
        return [MetaRecord(id=item["id"], title=item["title"], authors=item["authors"], url=_URL,
                           source=source, cover=generic_cover, description=item.get("description", ""))
                for item in response.json()]
