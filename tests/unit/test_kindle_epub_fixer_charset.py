# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""kindle_epub_fixer charset meta rewriting stays well-formed XHTML."""

import sys
import types
from pathlib import Path
from xml.etree import ElementTree

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

_MODULE = None


def _fixer_cls():
    global _MODULE
    if _MODULE is None:
        real = sys.modules.get("cwa_db")
        stub = types.ModuleType("cwa_db")
        stub.CWA_DB = object
        sys.modules["cwa_db"] = stub
        sys.modules.pop("kindle_epub_fixer", None)
        try:
            import kindle_epub_fixer
            _MODULE = kindle_epub_fixer
        finally:
            sys.modules.pop("kindle_epub_fixer", None)
            if real is not None:
                sys.modules["cwa_db"] = real
            else:
                sys.modules.pop("cwa_db", None)
    return _MODULE.EPUBFixer


def _update_html_charset(content: str, target_encoding: str = "utf-8") -> str:
    fixer = _fixer_cls().__new__(_fixer_cls())
    return fixer._update_html_charset(content, target_encoding)


def _fix_html_entry(content: str) -> tuple[str, list[str]]:
    fixer = _fixer_cls().__new__(_fixer_cls())
    filename = "OPS/chapter.html"
    fixer.files = {filename: content}
    fixer.file_target_encodings = {filename: "utf-8"}
    fixer.fixed_problems = []

    fixer.fix_encoding()

    return fixer.files[filename], fixer.fixed_problems


def _assert_well_formed_xml(content: str) -> None:
    ElementTree.fromstring(content)


def test_updates_http_equiv_charset_when_content_attribute_comes_first():
    content = (
        '<html><head><meta content="text/html; charset=WINDOWS-1252" '
        'http-equiv="Content-Type"/></head><body></body></html>'
    )

    updated = _update_html_charset(content)

    assert 'content="text/html; charset=utf-8"' in updated
    assert 'http-equiv="Content-Type"' in updated
    _assert_well_formed_xml(updated)


def test_replaces_html5_meta_charset_with_xhtml_compatible_meta():
    content = '<html><head><meta charset="windows-1252"></head><body></body></html>'

    updated = _update_html_charset(content)

    assert '<meta charset="utf-8">' not in updated
    assert '<meta http-equiv="Content-Type" content="text/html; charset=utf-8" />' in updated
    _assert_well_formed_xml(updated)


def test_inserts_xhtml_compatible_meta_inside_head():
    content = '<html><head></head><body></body></html>'

    updated = _update_html_charset(content)

    assert '<head>\n    <meta http-equiv="Content-Type" content="text/html; charset=utf-8" />' in updated
    _assert_well_formed_xml(updated)


def test_leaves_html_without_head_unchanged():
    content = '<html><body><p>No head element</p></body></html>'

    assert _update_html_charset(content) == content


def test_fix_encoding_keeps_html_named_epub_content_well_formed():
    content = (
        '<html><head><meta content="text/html; charset=WINDOWS-1252" '
        'http-equiv="Content-Type"/></head><body><p>Chapter</p></body></html>'
    )

    updated, fixed_problems = _fix_html_entry(content)

    assert fixed_problems == ["Updated HTML charset in OPS/chapter.html to utf-8"]
    assert 'content="text/html; charset=utf-8"' in updated
    _assert_well_formed_xml(updated)
