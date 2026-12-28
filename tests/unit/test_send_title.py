# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Title template for books sent by e-mail (main-repo issues #285, #1556)."""

import os
import stat
import sys
from types import SimpleNamespace

import pytest

from cps import send_title
from cps.send_title import TemplateError, apply_title, format_series_index, render, validate

pytestmark = pytest.mark.unit

SERIES = "{series} - {series_index:02} - {title}"


class TestRender:
    def test_issue_example(self):
        assert render(SERIES, "Assassin's Fate", "Fitz & The Fool", "3.0") == "Fitz & The Fool - 03 - Assassin's Fate"

    def test_no_template_keeps_title(self):
        assert render("", "Dune", "Dune", 1) == "Dune"
        assert render(None, "Dune") == "Dune"

    def test_book_without_series_gets_plain_title(self):
        assert render(SERIES, "Piranesi", None, "1.0") == "Piranesi"

    def test_template_without_series_fields_still_applies(self):
        assert render("{title} ({author})", "Piranesi", None, 1, ["Susanna Clarke"]) == "Piranesi (Susanna Clarke)"

    def test_authors(self):
        assert render("{title} - {authors}", "Good Omens", None, 1,
                      ["Terry Pratchett", "Neil Gaiman"]) == "Good Omens - Terry Pratchett & Neil Gaiman"

    def test_calibre_style_padding(self):
        assert render("{series} {series_index:0>2s} {title}", "B", "S", "7.0") == "S 07 B"

    def test_unpadded_index(self):
        assert render("{title} ({series} #{series_index})", "B", "S", 2.0) == "B (S #2)"

    def test_invalid_template_falls_back_to_title(self):
        assert render("{nope} {title}", "Dune", "Dune", 1) == "Dune"

    def test_whitespace_collapsed(self):
        assert render("  {series}   -  {title} ", "B", "S", 1) == "S - B"


class TestSeriesIndex:
    @pytest.mark.parametrize("value,spec,expected", [
        ("3.0", "", "3"), (3, "02", "03"), ("3.5", "02", "03.5"), (12, "02", "12"),
        ("1.25", "", "1.25"), (5, "03", "005"), ("bad", "02", "bad"), (None, "", ""),
    ])
    def test_format(self, value, spec, expected):
        assert format_series_index(value, spec) == expected


class TestValidate:
    def test_empty_is_off(self):
        assert validate("   ") == ""

    @pytest.mark.parametrize("template,message", [
        ("{series} - {sereis}", "Unknown field"),
        ("{series}", "must contain {title}"),
        ("{title", "Unbalanced"),
        ("{title!r}", "Conversions"),
        ("{title:>10}", "Unsupported format"),
        ("{title}" + "x" * 400, "under"),
    ])
    def test_rejects(self, template, message):
        with pytest.raises(TemplateError, match=message):
            validate(template)

    def test_strips(self):
        assert validate("  " + SERIES + " ") == SERIES


def _fake_ebook_meta(directory, exit_code=0):
    """An ebook-meta stand-in that appends the --title it was given to the file."""
    path = os.path.join(directory, "ebook-meta")
    with open(path, "w") as f:
        f.write("#!{}\nimport sys\n".format(sys.executable))
        f.write("open(sys.argv[1], 'a').write('|TITLE=' + sys.argv[sys.argv.index('--title') + 1])\n")
        f.write("sys.exit({})\n".format(exit_code))
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


class TestApplyTitle:
    def test_writes_title_into_copy_only(self, tmp_path):
        bins, tmp = tmp_path / "bin", tmp_path / "tmp"
        bins.mkdir(), tmp.mkdir()
        _fake_ebook_meta(str(bins))
        source = tmp_path / "book.epub"
        source.write_text("EPUB")
        out = apply_title(str(bins), str(source), "S - 01 - B", str(tmp))
        assert out and out.endswith(".epub") and os.path.dirname(out) == str(tmp)
        assert open(out).read() == "EPUB|TITLE=S - 01 - B"
        assert source.read_text() == "EPUB"

    def test_kepub_copy_gets_epub_extension(self, tmp_path):
        _fake_ebook_meta(str(tmp_path))
        source = tmp_path / "book.kepub"
        source.write_text("K")
        assert apply_title(str(tmp_path), str(source), "T", str(tmp_path)).endswith(".epub")

    def test_failure_returns_none_and_cleans_up(self, tmp_path):
        bins, tmp = tmp_path / "bin", tmp_path / "tmp"
        bins.mkdir(), tmp.mkdir()
        _fake_ebook_meta(str(bins), exit_code=1)
        source = tmp_path / "book.epub"
        source.write_text("EPUB")
        assert apply_title(str(bins), str(source), "T", str(tmp)) is None
        assert os.listdir(tmp) == []

    def test_missing_binary(self, tmp_path):
        source = tmp_path / "book.epub"
        source.write_text("EPUB")
        assert apply_title(str(tmp_path), str(source), "T", str(tmp_path)) is None
        assert apply_title("", str(source), "T", str(tmp_path)) is None


class TestRenderForBook:
    def test_db_row_shape(self):
        book = SimpleNamespace(title="B", series=[SimpleNamespace(name="S")], series_index="2.0",
                               authors=[SimpleNamespace(name="Doe| Jane")])
        assert send_title.render_for_book("{series} {series_index:02} {title} {author}", book) == "S 02 B Doe, Jane"

    def test_title_for_book_id_off(self):
        assert send_title.title_for_book_id("", 5) is None
        assert send_title.title_for_book_id(SERIES, 0) is None


class TestEmailAttachment:
    """TaskEmail applies the title to a temp copy and uses it for the attachment name."""

    def _task(self, sent_title):
        from cps.tasks.mail import TaskEmail
        task = TaskEmail("subject", "Author/Book (1)", "Book - Author.epub", {}, "r@kindle.com", "msg", "text", id=1)
        task.sent_title = sent_title
        return task

    def test_attachment_name(self, monkeypatch):
        from cps import config
        monkeypatch.setattr(config, "config_unicode_filename", False, raising=False)
        assert self._task(None)._attachment_name() == "Book - Author.epub"
        assert self._task("Fitz & The Fool - 03 - Assassin's Fate")._attachment_name() == \
            "Fitz & The Fool - 03 - Assassin's Fate.epub"
        assert self._task("A/B: C")._attachment_name().endswith(".epub")
        assert "/" not in self._task("A/B: C")._attachment_name()

    def test_get_attachment_titles_temp_copy(self, tmp_path, monkeypatch):
        from cps import config
        from cps.tasks import mail
        library, bins, tmp = tmp_path / "lib", tmp_path / "bin", tmp_path / "tmp"
        (library / "Author" / "Book (1)").mkdir(parents=True)
        bins.mkdir(), tmp.mkdir()
        _fake_ebook_meta(str(bins))
        book = library / "Author" / "Book (1)" / "Book - Author.epub"
        book.write_text("EPUB")
        monkeypatch.setattr(config, "get_book_path", lambda: str(library))
        monkeypatch.setattr(config, "config_use_google_drive", False, raising=False)
        monkeypatch.setenv("CWA_CALIBRE_DIR", str(bins))
        monkeypatch.setattr(config, "config_embed_metadata", False, raising=False)
        monkeypatch.setattr(mail, "get_temp_dir", lambda: str(tmp))

        data = self._task("S - 01 - Book")._get_attachment("Author/Book (1)", "Book - Author.epub")
        assert data == b"EPUB|TITLE=S - 01 - Book"
        assert book.read_text() == "EPUB"
        assert os.listdir(tmp) == []  # temp copy removed

        assert self._task(None)._get_attachment("Author/Book (1)", "Book - Author.epub") == b"EPUB"


class TestDrawnCover:
    """A book without a cover gets the drawn one, in the sent copy only."""

    def _epub(self, path, cover=False):
        import zipfile
        item = '<item id="c" href="c.jpg" media-type="image/jpeg" properties="cover-image"/>' if cover else ""
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("META-INF/container.xml", '<container version="1.0" '
                       'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                       '<rootfile full-path="c.opf" media-type="application/oebps-package+xml"/>'
                       '</rootfiles></container>')
            z.writestr("c.opf", '<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata/>'
                       '<manifest>' + item + '<item id="t" href="t.xhtml" media-type="application/xhtml+xml"/>'
                       '</manifest><spine><itemref idref="t"/></spine></package>')
            z.writestr("t.xhtml", "<html><body><p>Text</p></body></html>")
            z.writestr("c.jpg", b"x")
        return str(path)

    @pytest.fixture
    def book(self, monkeypatch):
        from cps import db, helper  # noqa: F401
        row = SimpleNamespace(id=5, title="Dune", has_cover=0, author_sort="", authors=[])
        monkeypatch.setattr(db, "CalibreDB", lambda **_kw: SimpleNamespace(
            get_book=lambda _id: row, session=SimpleNamespace(close=lambda: None)))
        return row

    def test_only_where_book_and_file_have_none(self, tmp_path, book):
        bare, covered = self._epub(tmp_path / "a.epub"), self._epub(tmp_path / "b.epub", cover=True)
        assert send_title.cover_for_book_id(5, bare)[:3] == b"\xff\xd8\xff"
        assert send_title.cover_for_book_id(5, covered) is None
        assert send_title.cover_for_book_id(5, str(tmp_path / "a.pdf")) is None
        book.has_cover = 1
        assert send_title.cover_for_book_id(5, bare) is None

    def test_cover_goes_to_ebook_meta_without_a_title(self, tmp_path):
        bins, tmp = tmp_path / "bin", tmp_path / "tmp"
        bins.mkdir(), tmp.mkdir()
        tool = bins / "ebook-meta"
        tool.write_text("#!{}\nimport sys\nassert '--title' not in sys.argv\n"
                        "data = open(sys.argv[sys.argv.index('--cover') + 1], 'rb').read()\n"
                        "open(sys.argv[1], 'ab').write(data)\n".format(sys.executable))
        tool.chmod(0o755)
        source = tmp_path / "book.epub"
        source.write_bytes(b"EPUB")
        copy = send_title.apply_title(str(bins), str(source), None, str(tmp), b"JPEG")
        assert open(copy, "rb").read() == b"EPUBJPEG"
        assert source.read_bytes() == b"EPUB"
        assert os.listdir(tmp) == [os.path.basename(copy)]


class TestFindingCalibreTools:
    """A stale binaries folder must not silently disable the feature (preview incident 2026-12-20)."""

    def test_ebook_meta_falls_back_to_path(self, tmp_path, monkeypatch):
        bins = tmp_path / "onpath"
        bins.mkdir()
        fake = _fake_ebook_meta(str(bins))
        monkeypatch.setenv("PATH", str(bins))
        assert send_title.ebook_meta_path(str(tmp_path / "stale")) == fake
        assert send_title.ebook_meta_path("") == fake

    def test_configured_folder_wins(self, tmp_path, monkeypatch):
        a, b = tmp_path / "a", tmp_path / "b"
        a.mkdir(), b.mkdir()
        configured = _fake_ebook_meta(str(a))
        _fake_ebook_meta(str(b))
        monkeypatch.setenv("PATH", str(b))
        assert send_title.ebook_meta_path(str(a)) == configured

    def test_nowhere(self, tmp_path, monkeypatch):
        monkeypatch.setenv("PATH", str(tmp_path))
        assert send_title.ebook_meta_path(str(tmp_path / "stale")) == ""

    def test_apply_title_uses_path_fallback(self, tmp_path, monkeypatch):
        bins = tmp_path / "onpath"
        bins.mkdir()
        _fake_ebook_meta(str(bins))
        monkeypatch.setenv("PATH", str(bins))
        source = tmp_path / "book.epub"
        source.write_text("EPUB")
        out = apply_title("/usr/bin-does-not-exist", str(source), "T", str(tmp_path))
        assert open(out).read() == "EPUB|TITLE=T"

    def test_calibredb_falls_back_to_path(self, tmp_path, monkeypatch):
        from cps import config, embed_helper
        tool = tmp_path / "calibredb"
        tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
        monkeypatch.delenv("CWA_CALIBRE_DIR", raising=False)
        monkeypatch.setenv("CWA_CALIBRE_INSTALL_DIR", str(tmp_path / "none"))
        monkeypatch.setattr(embed_helper.cwa_paths, "CALIBRE_DIRS", ())
        monkeypatch.setenv("PATH", str(tmp_path))
        assert embed_helper.get_calibre_binarypath("calibredb") == str(tool)
        monkeypatch.setenv("PATH", "/nonexistent")
        assert embed_helper.get_calibre_binarypath("calibredb") == ""
        # calibre installed by `cwa install-calibre` while CWA runs: found with no restart
        monkeypatch.setenv("CWA_CALIBRE_INSTALL_DIR", str(tmp_path))
        assert embed_helper.get_calibre_binarypath("calibredb") == str(tool)

    def test_task_says_when_title_could_not_be_written(self, tmp_path, monkeypatch):
        from cps import config
        from cps.tasks import mail
        from cps.tasks.mail import TaskEmail
        (tmp_path / "lib" / "A").mkdir(parents=True)
        (tmp_path / "lib" / "A" / "b.epub").write_text("EPUB")
        monkeypatch.setenv("PATH", str(tmp_path))  # no ebook-meta anywhere
        monkeypatch.setattr(config, "get_book_path", lambda: str(tmp_path / "lib"))
        monkeypatch.setattr(config, "config_use_google_drive", False, raising=False)
        monkeypatch.setenv("CWA_CALIBRE_DIR", "/stale")
        monkeypatch.setattr(config, "config_embed_metadata", False, raising=False)
        monkeypatch.setattr(mail, "get_temp_dir", lambda: str(tmp_path))
        task = TaskEmail("s", "A", "b.epub", {}, "r@kindle.com", "Book send to eReader", "t", id=1)
        task.sent_title = "S - 01 - B"
        assert task._get_attachment("A", "b.epub") == b"EPUB"  # still sent
        assert "original title" in str(task.message)
