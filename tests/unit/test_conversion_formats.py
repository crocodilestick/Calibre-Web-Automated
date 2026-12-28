# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The format lists CWA offers match what the bundled calibre can really do.

CALIBRE_INPUTS / CALIBRE_OUTPUTS were read from calibre 9.21.0 (the Dockerfile's
CALIBRE_RELEASE) with calibre-debug:
    from calibre.customize.ui import available_input_formats, available_output_formats
Every output was then written from an EPUB, and every new input converted to EPUB, with the
bundle after scripts/slim-calibre.sh. Re-check both when CALIBRE_RELEASE changes.
"""

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]

CALIBRE_INPUTS = {
    'azw', 'azw3', 'azw4', 'cb7', 'cbc', 'cbr', 'cbz', 'chm', 'djv', 'djvu', 'docm', 'docx',
    'downloaded_recipe', 'epub', 'fb2', 'fbz', 'htm', 'html', 'htmlz', 'kepub', 'lit', 'lrf',
    'markdown', 'md', 'mobi', 'odt', 'opf', 'pdb', 'pdf', 'pml', 'pmlz', 'pobi', 'prc', 'rar',
    'rb', 'recipe', 'rtf', 'shtm', 'shtml', 'snb', 'tcr', 'text', 'textile', 'txt', 'txtz',
    'updb', 'xhtm', 'xhtml', 'zip',
}
CALIBRE_OUTPUTS = {
    'azw3', 'docx', 'epub', 'fb2', 'htmlz', 'kepub', 'lit', 'lrf', 'mobi', 'oeb', 'pdb', 'pdf',
    'pmlz', 'rb', 'rtf', 'snb', 'tcr', 'txt', 'txtz', 'zip',
}
# Ingested although calibre needs a plugin for them (DeACSM, KFX Input).
PLUGIN_FORMATS = {'acsm', 'kfx', 'kfx-zip'}
# calibre reads these but they are not books to keep: archives of anything, a bare OPF,
# news recipes (Python code calibre runs), and two Palm variants nobody uses.
NOT_INGESTED = {'zip', 'rar', 'opf', 'recipe', 'downloaded_recipe', 'pobi', 'updb'}


def _module_list(path, name):
    tree = ast.parse((ROOT / path).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} not found in {path}")


def _attr_literal(path, attr):
    src = (ROOT / path).read_text()
    body = re.search(r"self\.%s = ([\[{].*?[\]}])\n" % attr, src, re.S).group(1)
    return ast.literal_eval(body)


def _svelte_array(path, name):
    src = (ROOT / path).read_text()
    body = re.search(r"const %s = (?:new Set\()?\[(.*?)\]" % name, src, re.S).group(1)
    return re.findall(r"'([\w-]+)'", body)


CONVERT_FROM = _module_list('cps/constants.py', 'EXTENSIONS_CONVERT_FROM')
CONVERT_TO = _module_list('cps/constants.py', 'EXTENSIONS_CONVERT_TO')
UPLOAD = _module_list('cps/constants.py', 'EXTENSIONS_UPLOAD')
INGEST = _attr_literal('scripts/ingest_processor.py', 'supported_book_formats')


def test_convert_targets_are_calibre_outputs():
    assert len(CONVERT_TO) == len(set(CONVERT_TO))
    assert set(CONVERT_TO) <= CALIBRE_OUTPUTS
    # OEB writes a folder; ZIP is HTMLZ under another name; the rest work but serve no device
    # anyone still uses.
    assert set(CONVERT_TO) == CALIBRE_OUTPUTS - {'oeb', 'zip', 'pdb', 'pmlz', 'rb', 'snb', 'tcr', 'txtz'}
    assert len(CONVERT_TO) == 12


def test_odt_is_not_a_target():
    # calibre reads ODT but has no ODT output: the old list offered a conversion that always failed.
    assert 'odt' not in CONVERT_TO
    assert 'odt' in CONVERT_FROM


def test_convert_sources_are_calibre_inputs():
    assert len(CONVERT_FROM) == len(set(CONVERT_FROM))
    assert set(CONVERT_FROM) <= CALIBRE_INPUTS
    assert not set(CONVERT_FROM) & PLUGIN_FORMATS
    # Everything ingest stores without a plugin can be converted again later.
    assert INGEST - PLUGIN_FORMATS <= set(CONVERT_FROM)


def test_ingest_takes_every_calibre_input_worth_keeping():
    assert INGEST - PLUGIN_FORMATS == CALIBRE_INPUTS - NOT_INGESTED
    assert not INGEST & NOT_INGESTED


def test_every_ingest_list_agrees():
    ignorable = set(_module_list('cps/cwa_functions.py', 'CWA_IGNORABLE_FORMATS'))
    assert ignorable == INGEST
    library = _attr_literal('scripts/convert_library.py', 'supported_book_formats')
    assert library == INGEST
    hierarchy = _attr_literal('scripts/ingest_processor.py', 'hierarchy_of_success')
    assert set(hierarchy) == INGEST - PLUGIN_FORMATS
    library_order = _attr_literal('scripts/convert_library.py', 'hierarchy_of_success')
    assert len(library_order) == len(set(library_order))
    assert set(library_order) == INGEST - {'acsm'}


def test_upload_defaults_cover_ingest():
    assert INGEST <= UPLOAD
    accept = set(_svelte_array('frontend/src/routes/(app)/upload/+page.svelte', 'ACCEPT'))
    assert INGEST <= accept


def test_frontend_convert_lists_match_backend():
    path = 'frontend/src/lib/components/book/BookActions.svelte'
    assert _svelte_array(path, 'CONVERT_TO') == CONVERT_TO
    assert set(_svelte_array(path, 'CONVERT_FROM')) == set(CONVERT_FROM)


def test_legacy_watcher_regex_needs_the_dot():
    run = (ROOT / "root/etc/s6-overlay/s6-rc.d/cwa-ingest-service/run").read_text()
    pattern = re.search(r"SUPPORTED_EXT_REGEX='(.*?)'", run).group(1)
    for name in ("book.md", "Book.MARKDOWN".lower(), "a.kfx-zip", "x.xhtml", "y.epub"):
        assert re.search(pattern, name), name
    for name in ("run.cmd", "notes.herb", "context", "archive.zip"):
        assert not re.search(pattern, name), name


@pytest.mark.parametrize("name,title", [
    ("My_Notes.md", "My Notes"), ("Field Guide.markdown", "Field Guide"), ("a.TEXT", "a"),
    ("Scan.djvu", "Scan"), ("Scan.djv", "Scan"), ("Story.textile", "Story"),
])
def test_untitled_formats_get_their_file_name_as_title(name, title):
    # calibre converts these without a title, so every such book was called "index".
    import importlib
    ip = importlib.import_module("ingest_processor")
    nbp = object.__new__(ip.NewBookProcessor)
    nbp.filepath = f"/ingest/{name}"
    assert nbp.untitled_format_args() == ["--title", title]


@pytest.mark.parametrize("name", ["book.epub", "book.txt", "book.pdf", "book.mobi"])
def test_formats_with_metadata_keep_calibres_title(name):
    import importlib
    ip = importlib.import_module("ingest_processor")
    nbp = object.__new__(ip.NewBookProcessor)
    nbp.filepath = f"/ingest/{name}"
    assert nbp.untitled_format_args() == []
