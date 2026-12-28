# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Encoding detection in the Kindle EPUB fixer.

A chapter with no BOM, XML declaration or meta charset is UTF-8 by XML's
default. chardet 5.2 (the version pinned in requirements.txt) reports such a
chapter as Windows-1252 at 0.73 when it has only one non-ASCII character,
which is above the 0.7 threshold, so the fixer re-encoded it as mojibake
("10–12" became "10â€“12").
"""

import atexit
import importlib.util
import sys
from pathlib import Path
from unittest import mock

import pytest

scripts_dir = Path(__file__).parent.parent.parent / "scripts"
sys.path.insert(0, str(scripts_dir))

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def kindle_epub_fixer(tmp_path_factory):
    # Importing the script takes a lock file in the temp dir and exits if one
    # already exists, so load it with its own temp dir and drop its exit hook.
    lock_dir = tmp_path_factory.mktemp("epub_fixer_lock")
    spec = importlib.util.spec_from_file_location(
        "kindle_epub_fixer_under_test", scripts_dir / "kindle_epub_fixer.py"
    )
    module = importlib.util.module_from_spec(spec)
    with mock.patch("tempfile.gettempdir", return_value=str(lock_dir)):
        spec.loader.exec_module(module)
    if hasattr(module, "removeLock"):
        atexit.unregister(module.removeLock)
    return module


PARA = "<p>It was a quiet evening and nobody had ordered yet. The rain kept on falling outside the window.</p>"


def chapter(last_paragraph: str) -> str:
    return (
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>One</title></head><body>'
        + PARA * 40
        + f"<p>{last_paragraph}</p></body></html>"
    )


def make_fixer(kindle_epub_fixer):
    # Only the state _detect_encoding and _decode_text_entry use; no database.
    fixer = object.__new__(kindle_epub_fixer.EPUBFixer)
    fixer.fixed_problems = []
    fixer.file_original_bytes = {}
    fixer.file_encodings = {}
    fixer.file_encoding_sources = {}
    fixer.file_target_encodings = {}
    fixer.file_decode_confidence = {}
    fixer.decode_warnings = []
    fixer.encoding_confidence_threshold = 0.7
    return fixer


def test_undeclared_utf8_with_one_non_ascii_character_is_utf8(kindle_epub_fixer):
    data = chapter("Pages 10–12").encode("utf-8")
    encoding, confidence, _source = make_fixer(kindle_epub_fixer)._detect_encoding(data, "c1.xhtml")
    assert kindle_epub_fixer.EPUBFixer._normalize_encoding_name(None, encoding) == "utf-8"
    assert confidence >= 0.7


def test_undeclared_utf8_text_is_not_changed(kindle_epub_fixer):
    text = chapter("Pages 10–12")
    fixer = make_fixer(kindle_epub_fixer)
    assert fixer._decode_text_entry("c1.xhtml", text.encode("utf-8")) == text
    assert not any("Converted" in p for p in fixer.fixed_problems)


def test_undeclared_windows_1252_is_still_converted(kindle_epub_fixer):
    text = chapter("“Café au lait” – naïve résumé for the élève. " * 3)
    fixer = make_fixer(kindle_epub_fixer)
    assert fixer._decode_text_entry("c1.xhtml", text.encode("cp1252")) == text
