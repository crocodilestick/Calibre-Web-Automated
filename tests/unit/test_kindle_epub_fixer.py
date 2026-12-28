# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""kindle_epub_fixer against the Send to Kindle E999 study files
(tests/fixtures/kindle_e999_study, CC0): a spine item missing from the ZIP
(refused with E999) and a UTF-8-labelled chapter in Windows-1252 (accents
shown as U+FFFD)."""

import shutil
import sys
import types
import zipfile
from pathlib import Path
from xml.dom import minidom

import pytest

ROOT = Path(__file__).resolve().parents[2]
STUDY = ROOT / "tests" / "fixtures" / "kindle_e999_study"
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

pytestmark = pytest.mark.unit

CONTAINER = (
    '<?xml version="1.0"?>\n'
    '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
    "</rootfiles></container>"
)


class _FakeDB:
    settings = {"auto_backup_epub_fixes": 0}

    def __init__(self):
        self.cwa_settings = dict(self.settings)

    def epub_fixer_add_entry(self, *args, **kwargs):
        pass


@pytest.fixture(scope="module")
def fixer_module():
    real = sys.modules.get("cwa_db")
    stub = types.ModuleType("cwa_db")
    stub.CWA_DB = _FakeDB
    sys.modules["cwa_db"] = stub
    sys.modules.pop("kindle_epub_fixer", None)
    try:
        import kindle_epub_fixer
        yield kindle_epub_fixer
    finally:
        sys.modules.pop("kindle_epub_fixer", None)
        if real is not None:
            sys.modules["cwa_db"] = real
        else:
            sys.modules.pop("cwa_db", None)


@pytest.fixture
def run_fixer(fixer_module, tmp_path, monkeypatch):
    def run(src):
        dst = tmp_path / Path(src).name
        shutil.copy(src, dst)
        fixer = fixer_module.EPUBFixer()
        fixer.process(str(dst), str(dst))
        return fixer, zipfile.ZipFile(dst)
    return run


def make_epub(path, manifest, spine, files, chapter_bytes=None):
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        '    <dc:identifier id="id">x</dc:identifier><dc:title>T</dc:title><dc:language>en</dc:language>\n'
        "  </metadata>\n  <manifest>\n"
        + "".join(f'    <item id="{i}" href="{h}" media-type="application/xhtml+xml"/>\n' for i, h in manifest)
        + "  </manifest>\n  <spine>\n"
        + "".join(f'    <itemref idref="{i}"/>\n' for i in spine)
        + "  </spine>\n</package>\n"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        for name in files:
            z.writestr(name, chapter_bytes or chapter("Hello"))
    return path


def chapter(body, encoding="utf-8"):
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>c</title></head>'
        f"<body><p>{body}</p></body></html>\n"
    ).encode(encoding)


def spine_files(z):
    opf = minidom.parseString(z.read("OEBPS/content.opf"))
    hrefs = {i.getAttribute("id"): i.getAttribute("href") for i in opf.getElementsByTagName("item")}
    return ["OEBPS/" + hrefs[r.getAttribute("idref")] for r in opf.getElementsByTagName("itemref")]


def test_control_file_is_left_alone(run_fixer):
    fixer, z = run_fixer(STUDY / "01-control-valid.epub")
    assert fixer.fixed_problems == []
    assert spine_files(z) == ["OEBPS/chapter-1.xhtml"]


def test_study_file_12_missing_spine_item_is_removed(run_fixer):
    fixer, z = run_fixer(STUDY / "12-missing-spine-file.epub")
    names = set(z.namelist())
    assert spine_files(z) == ["OEBPS/chapter-1.xhtml"]
    assert all(f in names for f in spine_files(z))
    assert b"chapter-2.xhtml" not in z.read("OEBPS/content.opf")
    assert any("chapter-2.xhtml" in p and "E999" in p for p in fixer.fixed_problems)


def test_study_file_06_windows_1252_chapter_is_repaired(run_fixer):
    fixer, z = run_fixer(STUDY / "06-windows-1252-bytes.epub")
    text = z.read("OEBPS/chapter-1.xhtml").decode("utf-8")  # strict: must be valid UTF-8 now
    assert "A caf\u00e9 in Malm\u00f6" in text
    assert "\u2014 note \u201cArrived\u201d" in text
    assert "\ufffd" not in text
    assert any("Windows-1252" in p for p in fixer.fixed_problems)


def test_utf8_chapter_with_pasted_windows_1252_keeps_both(run_fixer, tmp_path):
    body = "Smörgåsbord ".encode("utf-8") + "\u201cquoted\u201d".encode("cp1252")
    (tmp_path / "src").mkdir()
    src = make_epub(tmp_path / "src" / "mixed.epub",
                    [("c1", "c1.xhtml")], ["c1"], ["OEBPS/c1.xhtml"],
                    chapter_bytes=chapter("").replace(b"<p></p>", b"<p>" + body + b"</p>"))
    fixer, z = run_fixer(src)
    text = z.read("OEBPS/c1.xhtml").decode("utf-8")
    assert "Smörgåsbord \u201cquoted\u201d" in text


def test_cyrillic_legacy_bytes_are_not_misread_as_windows_1252(run_fixer, tmp_path):
    (tmp_path / "src").mkdir()
    original = chapter("Привет, как дела", encoding="cp1251")
    src = make_epub(tmp_path / "src" / "ru.epub", [("c1", "c1.xhtml")], ["c1"], ["OEBPS/c1.xhtml"],
                    chapter_bytes=original)
    fixer, z = run_fixer(src)
    assert z.read("OEBPS/c1.xhtml") == original
    assert not any("Windows-1252" in p for p in fixer.fixed_problems)


def test_href_differing_only_in_case_is_pointed_at_the_real_file(run_fixer, tmp_path):
    (tmp_path / "src").mkdir()
    src = make_epub(tmp_path / "src" / "case.epub", [("c1", "c1.xhtml"), ("c2", "Chapter2.xhtml")],
                    ["c1", "c2"], ["OEBPS/c1.xhtml", "OEBPS/chapter2.xhtml"])
    fixer, z = run_fixer(src)
    assert spine_files(z) == ["OEBPS/c1.xhtml", "OEBPS/chapter2.xhtml"]


def test_book_with_no_spine_file_present_is_not_emptied(run_fixer, tmp_path):
    (tmp_path / "src").mkdir()
    src = make_epub(tmp_path / "src" / "empty.epub", [("c1", "gone.xhtml")], ["c1"], [])
    before = zipfile.ZipFile(src).read("OEBPS/content.opf")
    fixer, z = run_fixer(src)
    assert z.read("OEBPS/content.opf") == before


# ── ingest speed: no rewrite for books that need nothing ─────────────────
def _fixer(**kw):
    import kindle_epub_fixer as kef
    db = type("DB", (), {"cwa_settings": {"auto_backup_epub_fixes": 1},
                         "rows": [], "epub_fixer_add_entry": lambda self, *a, **k: self.rows.append(a)})()
    return kef.EPUBFixer(db=db, **kw), db


@pytest.mark.parametrize("meta", ['<meta charset="utf-8"/>', '<meta charset="UTF8"/>',
                                  '<meta http-equiv="Content-Type" content="text/html; charset=UTF-8"/>'])
def test_matching_meta_charset_is_left_alone(meta):
    fixer, _ = _fixer()
    page = f'<?xml version="1.0" encoding="utf-8"?><html><head>{meta}<title>t</title></head><body/></html>'
    assert fixer._update_html_charset(page, "utf-8") == page


def test_keep_unchanged_writes_nothing_for_a_clean_book(tmp_path, monkeypatch):
    import kindle_epub_fixer as kef
    fixer, db = _fixer(quiet=True, keep_unchanged=True)
    for step in ("fix_body_id_link", "fix_container_xml", "fix_missing_spine_items", "fix_encoding",
                 "fix_book_language", "fix_stray_img"):
        monkeypatch.setattr(fixer, step, lambda *a, **k: None)
    monkeypatch.setattr(fixer, "read_epub", lambda p: None)
    backups = []
    monkeypatch.setattr(fixer, "backup_original_file", lambda p: backups.append(p))
    out = tmp_path / "fixed"
    out.mkdir()
    assert fixer.process(input_path=str(tmp_path / "b.epub"), output_path=str(out) + "/") == []
    assert list(out.iterdir()) == [] and backups == [] and len(db.rows) == 1


def test_quiet_prints_only_the_summary(tmp_path, monkeypatch, capsys):
    fixer, _ = _fixer(quiet=True, keep_unchanged=True)
    for step in ("read_epub", "fix_body_id_link", "fix_container_xml", "fix_missing_spine_items",
                 "fix_encoding", "fix_book_language", "fix_stray_img"):
        monkeypatch.setattr(fixer, step, lambda *a, **k: None)
    fixer.process(input_path=str(tmp_path / "b.epub"), output_path=str(tmp_path) + "/")
    lines = [l for l in capsys.readouterr().out.splitlines() if l.strip()]
    assert len(lines) == 1 and "No issues found" in lines[0]


# ── what the retired aggressive mode did, now handled (or refused) by default ──
CYRILLIC = "Привет мир, это тестовая глава книги. " * 10
CJK = "這是一本書的第一章。我們今天去看電影吧。" * 10


def _xhtml(body, decl=""):
    return (decl + '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>c</title></head>'
            f"<body><p>{body}</p></body></html>\n")


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
@pytest.mark.parametrize("text", [CYRILLIC, CJK, "plain ASCII"])
def test_utf16_chapter_without_bom_becomes_utf8(run_fixer, tmp_path, codec, text):
    (tmp_path / "src").mkdir()
    src = make_epub(tmp_path / "src" / "u16.epub", [("c1", "c1.xhtml")], ["c1"], ["OEBPS/c1.xhtml"],
                    chapter_bytes=("\n" + _xhtml(text)).encode(codec))
    fixer, z = run_fixer(src)
    out = z.read("OEBPS/c1.xhtml").decode("utf-8")  # strict
    assert text in out and "\x00" not in out
    assert any("utf-8" in p and "utf-16" in p for p in fixer.fixed_problems)


def test_undecodable_chapter_is_left_as_is_never_replacement_characters(run_fixer, tmp_path):
    # Labelled UTF-8 but KOI8-R: no safe repair exists, so the original bytes stay.
    raw = _xhtml(CYRILLIC, '<?xml version="1.0" encoding="utf-8"?>').encode("koi8-r")
    (tmp_path / "src").mkdir()
    src = make_epub(tmp_path / "src" / "koi8.epub", [("c1", "c1.xhtml")], ["c1"], ["OEBPS/c1.xhtml"],
                    chapter_bytes=raw)
    _, z = run_fixer(src)
    assert z.read("OEBPS/c1.xhtml") == raw


def test_opf_without_dc_prefix_gets_no_unbound_language_tag(run_fixer, tmp_path):
    dc = "http://purl.org/dc/elements/1.1/"
    opf = ('<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
           f'unique-identifier="id"><metadata><title xmlns="{dc}">T</title><identifier xmlns="{dc}" id="id">x'
           '</identifier></metadata><manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>'
           '</manifest><spine><itemref idref="c1"/></spine></package>')
    src = tmp_path / "nodc.epub"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/c1.xhtml", chapter("Hello"))
    (tmp_path / "src").mkdir()
    shutil.move(src, tmp_path / "src" / "nodc.epub")
    _, z = run_fixer(tmp_path / "src" / "nodc.epub")
    minidom.parseString(z.read("OEBPS/content.opf"))  # still namespace-well-formed


@pytest.mark.parametrize("tag", [
    "<dc:language/>",
    "<dc:language />",
    "<dc:language></dc:language>",
    '<dc:language xsi:type="dcterms:RFC4646"/>',
    '<dc:language xsi:type="dcterms:RFC4646">Unknown</dc:language>',
])
def test_empty_or_odd_language_tag_gets_a_language_written(run_fixer, tmp_path, tag):
    # A 2009 ManyBooks EPUB had <dc:language/>: the fixer logged "Setting to: en" but
    # wrote nothing, and Amazon delivered the book as fixed layout.
    src = make_epub(tmp_path / "lang.epub", [("c1", "c1.xhtml")], ["c1"], ["OEBPS/c1.xhtml"])
    with zipfile.ZipFile(src) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    opf = entries["OEBPS/content.opf"].decode().replace("<dc:language>en</dc:language>", tag)
    opf = opf.replace('<metadata xmlns:dc=', '<metadata xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:dc=')
    entries["OEBPS/content.opf"] = opf.encode()
    (tmp_path / "src").mkdir()
    out = tmp_path / "src" / "lang.epub"
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        for n, b in entries.items():
            if n != "mimetype":
                z.writestr(n, b)
    _, z = run_fixer(out)
    langs = minidom.parseString(z.read("OEBPS/content.opf")).getElementsByTagName("dc:language")
    assert len(langs) == 1
    assert langs[0].firstChild is not None and langs[0].firstChild.nodeValue == "en"


def test_stray_img_removed_from_markup_that_is_not_well_formed(run_fixer, tmp_path):
    (tmp_path / "src").mkdir()
    page = _xhtml('a<img alt="x">b<br>', '<?xml version="1.0" encoding="utf-8"?>').encode()
    src = make_epub(tmp_path / "src" / "img.epub", [("c1", "c1.xhtml")], ["c1"], ["OEBPS/c1.xhtml"],
                    chapter_bytes=page)
    _, z = run_fixer(src)
    out = z.read("OEBPS/c1.xhtml").decode()
    assert "<img" not in out and out.startswith('<?xml version="1.0" encoding="utf-8"?>')
