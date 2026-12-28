# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The web app's translations (translations/<locale>/LC_MESSAGES/webapp.mo) as JSON for the browser.

The msgids are the app's own English texts, collected from frontend/src by
scripts/update_webapp_translations.py. The app looks them up in frontend/src/lib/i18n.
"""

import gettext
import io
import json
import os
import re

from . import logger
from .constants import TRANSLATIONS_DIR

log = logger.create()

DOMAIN = "webapp"
_cache = {}


def _plural_forms(info):
    """The Plural-Forms rule as a table for n = 0..199: the browser then needs no expression
    parser (or eval, which the page's policy forbids). Every gettext rule repeats after 100."""
    rule = re.search(r"plural\s*=\s*([^;]+)", info.get("plural-forms", ""))
    plural = gettext.c2py(rule.group(1).strip()) if rule else (lambda n: int(n != 1))
    return "".join(str(int(plural(n))) for n in range(200))


def _load(path):
    if path.endswith(".po"):
        # A source checkout without compiled files.
        from babel.messages.mofile import write_mo
        from babel.messages.pofile import read_po
        with open(path, "rb") as f:
            po = read_po(f)
        compiled = io.BytesIO()
        write_mo(compiled, po)
        compiled.seek(0)
        catalog = gettext.GNUTranslations(compiled)
    else:
        with open(path, "rb") as f:
            catalog = gettext.GNUTranslations(f)
    messages = {}
    for key, text in catalog._catalog.items():
        if not key or not text:
            continue
        if isinstance(key, tuple):
            messages.setdefault(key[0], []).append((key[1], text))
        else:
            messages[key] = text
    for key, value in messages.items():
        if isinstance(value, list):
            messages[key] = [text for __, text in sorted(value)]
    return messages, _plural_forms(catalog.info())


def _source(locale):
    """(path, mtime) of the newer of webapp.mo and webapp.po, or (None, None)."""
    found = []
    for ext in (".mo", ".po"):
        path = os.path.join(TRANSLATIONS_DIR, locale, "LC_MESSAGES", DOMAIN + ext)
        try:
            found.append((os.path.getmtime(path), ext == ".mo", path))
        except OSError:
            pass
    if not found:
        return None, None
    mtime, __, path = max(found)
    return path, mtime


def payload(locale):
    """The JSON for window.__cwa_i18n: {"locale", "plurals", "messages"}, empty for English.

    `locale` must be one Babel parsed (cw_babel.get_locale), so it is safe in a path."""
    path, mtime = _source(locale)
    cached = _cache.get(locale)
    if cached and cached[0] == mtime:
        return cached[1]
    messages, plurals = {}, ""
    if mtime is not None:
        try:
            messages, plurals = _load(path)
        except (OSError, ValueError, UnicodeDecodeError) as e:
            log.error("Could not read the web app translation %s: %s", path, e)
    # "<" escaped so no text can end the script it is served in.
    body = json.dumps({"locale": locale, "plurals": plurals, "messages": messages},
                      ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    _cache[locale] = (mtime, body)
    return body
