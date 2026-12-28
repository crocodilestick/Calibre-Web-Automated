# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's translations: the files themselves, and how they reach the browser."""

import json
import re
from pathlib import Path

import pytest
from babel.messages.pofile import read_po

pytestmark = pytest.mark.unit

FOLDER = Path(__file__).resolve().parents[2] / "cps" / "translations"
FILES = sorted(FOLDER.glob("*/LC_MESSAGES/webapp.po"))


def _catalog(locale):
    """What the browser gets for a language. Straight from the .po files, so a checkout
    without compiled translations is tested too."""
    from cps import web_messages
    return json.loads(web_messages.payload(locale))


def test_every_language_of_the_classic_interface_has_the_app(api_app):
    classic = {p.parents[1].name for p in FOLDER.glob("*/LC_MESSAGES/messages.po")}
    assert {p.parents[1].name for p in FILES} == classic


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.parents[1].name)
def test_placeholders_and_tags_survive(path):
    """A translation that drops {0} or a link would show a broken sentence."""
    with path.open("rb") as f:
        po = read_po(f, locale=path.parents[1].name)
    marks = lambda text: set(re.findall(r"\{\d+\}|</?\d+/?>", text))
    broken = []
    for m in po:
        if not m.id:
            continue
        if isinstance(m.id, str):
            if m.string and marks(m.string) != marks(m.id):
                broken.append(m.id)
        # "1 book" may be spelled out in the singular, but nothing may be made up.
        elif any(form and marks(form) - marks(" ".join(m.id)) for form in m.string):
            broken.append(m.id)
    assert broken == []


def test_the_browser_gets_its_language(api_app):
    catalog = _catalog("de")
    assert catalog["locale"] == "de" and catalog["messages"]["Cancel"] == "Abbruch"
    assert catalog["plurals"][:3] == "101" and len(catalog["plurals"]) == 200


def test_plural_rules_come_as_a_table(api_app):
    """No expression for the browser to evaluate: the page's policy forbids eval."""
    plurals = _catalog("pl")["plurals"]
    assert "".join(plurals[n] for n in (1, 2, 5, 12, 22, 101)) == "012212"


def test_no_text_can_end_the_script(api_app):
    from cps import web_messages
    assert "<" not in web_messages.payload("fr")


def test_english_needs_no_messages(client):
    script = client.get("/i18n.js").get_data(as_text=True)
    assert '"messages":{}' in script and script.endswith('documentElement.lang="en";')


def test_a_path_prefix_reaches_the_shell(client, tmp_path, monkeypatch):
    from cps import spa
    (tmp_path / "index.html").write_text('<script src="/i18n.js"></script><script>x={base: ""}</script>')
    monkeypatch.setattr(spa, "FRONTEND_DIR", str(tmp_path))
    plain = client.get("/").get_data(as_text=True)
    assert 'src="/i18n.js"' in plain and 'base: ""' in plain
    prefixed = client.get("/cwa/book/1", headers={"X-Script-Name": "/cwa"}).get_data(as_text=True)
    assert 'src="/cwa/i18n.js"' in prefixed and 'base: "/cwa"' in prefixed


def test_translation_help_notices_can_be_turned_off(admin_client, monkeypatch):
    from cwa_db import CWA_DB
    shown = lambda: admin_client.get("/api/v1/auth/me").get_json()["features"]["translation_notices"]
    assert shown() is True
    saved = CWA_DB.__init__

    def off(self, *args, **kwargs):
        saved(self, *args, **kwargs)
        self.cwa_settings = {**self.cwa_settings, "contribute_translations_notifications": False}
    monkeypatch.setattr(CWA_DB, "__init__", off)
    assert shown() is False


def test_only_admins_hear_about_new_versions(api_app):
    from cps.api.serializers import serialize_features
    from cps import ub
    people = {u.name: serialize_features(u)["update_notices"] for u in ub.session.query(ub.User).all() if not u.role_anonymous()}
    assert any(people.values()) and not all(people.values())


def test_choices_named_by_the_server_reach_the_translators():
    import sys
    sys.path.insert(0, str(FOLDER.parents[1] / "scripts"))
    try:
        from update_webapp_translations import server_texts
    finally:
        sys.path.pop(0)
    texts = server_texts()
    assert {"First unread in series", "Alphabetical Books", "Reading CBR comics"} <= set(texts)
    assert any(text.startswith("\u26d4 The job worker is not running") for text in texts)
