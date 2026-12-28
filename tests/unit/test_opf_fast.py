# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cps.library.opf_fast: the fast EPUB metadata reader used by batched imports."""

import importlib.util
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "cps" / "library" / "opf_fast.py"


def _load():
    # Load by path, the way the job worker does, so the test proves it needs no cps import.
    spec = importlib.util.spec_from_file_location("opf_fast_under_test", MODULE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


opf = _load()

CONTAINER = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="{opf}" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""

EPUB2_OPF = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:identifier id="uid">urn:uuid:1234</dc:identifier>
    <dc:identifier opf:scheme="ISBN">978-0-306-40615-7</dc:identifier>
    <dc:identifier opf:scheme="GOODREADS">42</dc:identifier>
    <dc:title>The Left Hand of Darkness</dc:title>
    <dc:creator opf:role="aut" opf:file-as="Le Guin, Ursula K.">Ursula K. Le Guin</dc:creator>
    <dc:creator opf:role="ill">Some Illustrator</dc:creator>
    <dc:date opf:event="modification">2020-01-01</dc:date>
    <dc:date opf:event="publication">1969-03-01</dc:date>
    <dc:language>en</dc:language>
    <dc:subject>Science Fiction</dc:subject>
    <dc:subject>Classic</dc:subject>
    <dc:subject>Genly, Ai</dc:subject>
    <dc:publisher>Ace Books</dc:publisher>
    <dc:description>&lt;p&gt;Genly Ai is sent to Gethen.&lt;/p&gt;</dc:description>
    <meta name="calibre:series" content="Hainish Cycle"/>
    <meta name="calibre:series_index" content="4"/>
    <meta name="cover" content="cover-img"/>
  </metadata>
  <manifest>
    <item id="cover-img" href="images/My%20Cover.jpg" media-type="image/jpeg"/>
    <item id="text" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="text"/></spine>
</package>"""

EPUB3_OPF = """<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="pub-id">urn:isbn:9780547928227</dc:identifier>
    <dc:title id="t1">The Hobbit</dc:title>
    <dc:creator id="c1">J. R. R. Tolkien</dc:creator>
    <meta refines="#c1" property="role" scheme="marc:relators">aut</meta>
    <dc:creator id="c2">Christopher Tolkien</dc:creator>
    <meta refines="#c2" property="role" scheme="marc:relators">edt</meta>
    <dc:language>en-GB</dc:language>
    <dc:date>1937-09-21</dc:date>
    <meta property="belongs-to-collection" id="coll">Middle-earth</meta>
    <meta refines="#coll" property="collection-type">series</meta>
    <meta refines="#coll" property="group-position">1</meta>
  </metadata>
  <manifest>
    <item id="c" href="cover.png" media-type="image/png" properties="cover-image"/>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
  </manifest>
  <spine><itemref idref="nav"/></spine>
</package>"""


def make_epub(path, opf_xml, opf_name="OEBPS/content.opf", files=None, container=True):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        if container:
            archive.writestr("META-INF/container.xml", CONTAINER.format(opf=opf_name))
        archive.writestr(opf_name, opf_xml)
        for name, data in (files or {}).items():
            archive.writestr(name, data)
    return path


def test_epub2_calibre_style(tmp_path):
    book = make_epub(tmp_path / "b.epub", EPUB2_OPF, files={"OEBPS/images/My Cover.jpg": b"\xff\xd8jpeg"})
    item = opf.parse_epub(book, cover_dir=tmp_path / "covers")

    assert item["title"] == "The Left Hand of Darkness"
    assert item["authors"] == ["Ursula K. Le Guin"]  # the illustrator is not an author
    assert item["tags"] == ["Science Fiction", "Classic", "Genly", "Ai"]  # split on commas like calibre
    assert item["series"] == "Hainish Cycle" and item["series_index"] == 4.0
    assert item["publisher"] == "Ace Books"
    assert item["pubdate"] == "1969-03-01"  # the publication event, not the modification
    assert item["languages"] == ["en"]
    assert item["identifiers"] == {"isbn": "9780306406157", "goodreads": "42"}
    assert item["comments"] == "<p>Genly Ai is sent to Gethen.</p>"
    assert item["fmt"] == "EPUB" and item["path"] == str(book)
    assert Path(item["cover_path"]).read_bytes() == b"\xff\xd8jpeg"
    assert Path(item["cover_path"]).parent == tmp_path / "covers"
    json.dumps(item)  # crosses a process boundary as JSON


def test_epub3_refines_and_collection(tmp_path):
    book = make_epub(tmp_path / "h.epub", EPUB3_OPF, opf_name="package.opf", files={"cover.png": b"\x89PNG"})
    item = opf.parse_epub(book, cover_dir=tmp_path / "covers")

    assert item["title"] == "The Hobbit"
    assert item["authors"] == ["J. R. R. Tolkien"]
    assert item["series"] == "Middle-earth" and item["series_index"] == 1.0
    assert item["identifiers"] == {"isbn": "9780547928227"}
    assert item["languages"] == ["en-GB"]
    assert item["pubdate"] == "1937-09-21"
    assert item["cover_path"].endswith(".png")


def test_no_cover_means_none_and_nothing_written(tmp_path):
    xml = EPUB2_OPF.replace('<meta name="cover" content="cover-img"/>', "")
    book = make_epub(tmp_path / "b.epub", xml)
    item = opf.parse_epub(book, cover_dir=tmp_path / "covers")
    assert item["cover_path"] is None
    assert not (tmp_path / "covers").exists()


def test_cover_skipped_without_cover_dir(tmp_path):
    book = make_epub(tmp_path / "b.epub", EPUB2_OPF, files={"OEBPS/images/My Cover.jpg": b"x"})
    assert opf.parse_epub(book)["cover_path"] is None


def test_creators_without_roles_are_authors(tmp_path):
    xml = EPUB2_OPF.replace(' opf:role="aut"', "").replace('<dc:creator opf:role="ill">Some Illustrator</dc:creator>', "")
    book = make_epub(tmp_path / "b.epub", xml)
    assert opf.parse_epub(book)["authors"] == ["Ursula K. Le Guin"]


def test_epub2_keeps_authors_without_a_role_beside_marked_ones(tmp_path):
    xml = EPUB2_OPF.replace("<dc:creator opf:role=\"aut\"", "<dc:creator>Ann Plain</dc:creator><dc:creator opf:role=\"aut\"")
    book = make_epub(tmp_path / "b.epub", xml)
    assert opf.parse_epub(book)["authors"] == ["Ann Plain", "Ursula K. Le Guin"]


def test_epub3_takes_only_the_marked_authors(tmp_path):
    xml = EPUB3_OPF.replace('<dc:creator id="c1">', '<dc:creator>Ann Plain</dc:creator><dc:creator id="c1">')
    book = make_epub(tmp_path / "b.epub", xml)
    assert opf.parse_epub(book)["authors"] == ["J. R. R. Tolkien"]


def test_missing_title_is_none_not_an_error(tmp_path):
    xml = EPUB2_OPF.replace("<dc:title>The Left Hand of Darkness</dc:title>", "")
    assert opf.parse_epub(make_epub(tmp_path / "b.epub", xml))["title"] is None


@pytest.mark.parametrize("before", ["\n ", '<?xml version="1.0" encoding="utf-8"?>\n'])
def test_a_blank_line_or_a_second_declaration_before_the_xml_is_forgiven(tmp_path, before):
    assert EPUB2_OPF.lstrip().startswith("<?xml ")
    assert opf.parse_epub(make_epub(tmp_path / "b.epub", before + EPUB2_OPF))["title"] == "The Left Hand of Darkness"


@pytest.mark.parametrize("case", ["not_zip", "no_container", "bad_xml", "entities", "no_metadata", "escaping_href"])
def test_unreadable_books_raise_opf_error(tmp_path, case):
    book = tmp_path / "b.epub"
    if case == "not_zip":
        book.write_bytes(b"not a zip")
    elif case == "no_container":
        make_epub(book, EPUB2_OPF, container=False)
    elif case == "bad_xml":
        make_epub(book, "<package><metadata>")
    elif case == "entities":
        make_epub(book, '<?xml version="1.0"?><!DOCTYPE p [<!ENTITY a "aaaa">]><package/>')
    elif case == "no_metadata":
        make_epub(book, '<package xmlns="http://www.idpf.org/2007/opf"><manifest/></package>')
    elif case == "escaping_href":
        make_epub(book, EPUB2_OPF.replace("images/My%20Cover.jpg", "../../../etc/passwd"))
    with pytest.raises(opf.OpfError):
        opf.parse_epub(book, cover_dir=tmp_path / "covers")


def test_oversized_cover_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(opf, "MAX_COVER_BYTES", 10)
    book = make_epub(tmp_path / "b.epub", EPUB2_OPF, files={"OEBPS/images/My Cover.jpg": b"x" * 11})
    with pytest.raises(opf.OpfError):
        opf.parse_epub(book, cover_dir=tmp_path / "covers")


def test_module_does_not_import_cps():
    # The job worker must never load the Flask app.
    code = (
        "import importlib.util, sys;"
        f"s = importlib.util.spec_from_file_location('m', {str(MODULE)!r});"
        "m = importlib.util.module_from_spec(s); s.loader.exec_module(m);"
        "print(any(k == 'cps' or k.startswith('cps.') for k in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"
