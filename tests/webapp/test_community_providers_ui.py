# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Metadata > Community providers: install and remove from the page."""

import hashlib
import json
import os

import pytest

pytestmark = pytest.mark.webapp

REPO = "https://raw.githubusercontent.com/crocodilestick/cwa-metadata-providers"
INDEX = f"{REPO}/main/index.json"
BODY = b'''from cps.services.Metadata import Metadata


class Fjord(Metadata):
    __name__ = "Fjord Books"
    __id__ = "fjord"

    def search(self, query, generic_cover="", locale="en"):
        return []
'''


@pytest.fixture
def community(api_app, tmp_path, monkeypatch):
    from cps import search_metadata
    from cps.services import community_providers as cp
    entry = {"id": "fjord", "name": "Fjord Books", "description": "Books from Norwegian shops",
             "languages": ["nb"], "regions": ["NO"], "author": "someone", "version": "1.0.0",
             "api_version": 1, "min_cwa": "5.0.0", "url": f"{REPO}/abc/providers/fjord/provider.py",
             "sha256": hashlib.sha256(BODY).hexdigest()}
    broken = dict(entry, id="oldshop", name="Old Shop", broken=True, broken_reason="site redesigned",
                  url=f"{REPO}/abc/providers/oldshop/provider.py")
    files = {INDEX: json.dumps({"schema": 1, "providers": [entry, broken]}).encode(), entry["url"]: BODY}
    monkeypatch.setenv("CWA_METADATA_PROVIDERS_DIR", str(tmp_path / "providers"))
    monkeypatch.setenv("CWA_PROVIDER_INDEX_URL", INDEX)
    monkeypatch.setattr(cp, "_fetch", lambda url, limit: files[url])
    cp.forget_index()
    yield tmp_path / "providers"
    for f in (tmp_path / "providers").glob("*.py"):
        f.unlink()
    search_metadata.reload_providers()


def test_install_and_remove_a_community_provider(page, live_server, community):
    page.goto(live_server + "/admin/metadata")
    section = page.locator("section", has=page.get_by_role("heading", name="Community providers"))
    row = section.locator("li", has_text="Fjord Books")
    row.wait_for()
    assert section.locator("li", has_text="Old Shop").get_by_role("button", name="Install").is_disabled()
    if os.environ.get("CWA_SHOT_DIR"):
        page.screenshot(path=os.path.join(os.environ["CWA_SHOT_DIR"], "community-providers.png"), full_page=True)

    row.get_by_role("button", name="Install").click()
    page.get_by_role("dialog").get_by_role("button", name="Install").click()
    section.get_by_text("Fjord Books is installed").wait_for()
    assert (community / "fjord.py").exists()
    page.get_by_role("list", name="provider ranking").get_by_text("Fjord Books (community)").wait_for()
    if os.environ.get("CWA_SHOT_DIR"):
        section.screenshot(path=os.path.join(os.environ["CWA_SHOT_DIR"], "community-providers-installed.png"))

    row.get_by_role("button", name="Remove").click()
    section.get_by_text("Fjord Books is removed").wait_for()
    assert not (community / "fjord.py").exists()


def test_the_card_fits_a_phone(make_page, live_server, community):
    from webapp_helpers import PHONE
    page = make_page(PHONE)
    page.goto(live_server + "/admin/metadata")
    page.locator("section", has=page.get_by_role("heading", name="Community providers")).locator("li", has_text="Fjord Books").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
