# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Builds the demo Calibre library: metadata.db rows, a generated cover.jpg and small
readable book files per book. Runs once, before the app starts."""

import hashlib
import os
import shutil
import sqlite3
import uuid
import zipfile
from html import escape

from PIL import Image, ImageDraw, ImageFont

from catalog import BOOKS

# Muted cover colours, picked per book from a hash of its title.
PALETTE = ["#2f3e46", "#6b2737", "#1d3557", "#3a5a40", "#7f5539", "#4a4e69", "#8d6a9f",
           "#264653", "#9c6644", "#355070", "#6d597a", "#b56576", "#283618", "#5f0f40"]


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow without FreeType
        return ImageFont.load_default()


def _wrap(draw, text, font, width):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    lines.append(line)
    return lines


def make_cover(path, title, author, series):
    w, h = 600, 900
    digest = int(hashlib.md5(title.encode()).hexdigest(), 16)
    bg = PALETTE[digest % len(PALETTE)]
    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img)
    ink = "#f4ede1"
    d.rectangle([28, 28, w - 28, h - 28], outline=ink, width=3)
    d.line([60, 560, w - 60, 560], fill=ink, width=2)
    title_font, author_font, small = _font(58), _font(34), _font(26)
    y = 120
    for line in _wrap(d, title, title_font, w - 120):
        d.text((w / 2, y), line, font=title_font, fill=ink, anchor="ma")
        y += 70
    if series:
        d.text((w / 2, 600), f"{series[0]} {series[1]:g}", font=small, fill=ink, anchor="ma")
    d.text((w / 2, h - 140), author, font=author_font, fill=ink, anchor="ma")
    img.save(path, "JPEG", quality=85)


def make_epub(path, title, author, lang, blurb):
    chapters = [(f"Chapter {n}", " ".join([blurb] * 12)) for n in range(1, 4)]
    book_id = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, title)}"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        manifest = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>'
                           for i in range(len(chapters)))
        spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters)))
        z.writestr("OEBPS/content.opf",
                   f'<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
                   f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">{book_id}</dc:identifier>'
                   f'<dc:title>{escape(title)}</dc:title><dc:creator>{escape(author)}</dc:creator><dc:language>{lang[:2]}</dc:language>'
                   f'<meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata>'
                   f'<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>{manifest}</manifest>'
                   f'<spine>{spine}</spine></package>')
        nav = "".join(f'<li><a href="c{i}.xhtml">{escape(name)}</a></li>' for i, (name, _) in enumerate(chapters))
        z.writestr("OEBPS/nav.xhtml",
                   f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
                   f'<head><title>{escape(title)}</title></head><body><nav epub:type="toc"><ol>{nav}</ol></nav></body></html>')
        for i, (name, text) in enumerate(chapters):
            paras = "".join(f"<p>{escape(text)}</p>" for _ in range(6))
            z.writestr(f"OEBPS/c{i}.xhtml",
                       f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
                       f'<head><title>{escape(name)}</title></head><body><h1>{escape(name)}</h1>{paras}</body></html>')


def make_pdf(path, title):
    """A one-page PDF with the title on it."""
    text = title.encode("latin-1", "replace").decode("latin-1").replace("(", "[").replace(")", "]")
    stream = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    with open(path, "wb") as f:
        f.write(bytes(out))


def build_library(library, empty_library):
    """Copy the empty library to `library` and fill it with BOOKS."""
    shutil.copytree(empty_library, library)
    app_db = os.path.join(library, "app.db")
    if os.path.exists(app_db):
        os.remove(app_db)
    con = sqlite3.connect(os.path.join(library, "metadata.db"))
    con.create_function("title_sort", 1, lambda t: t)
    con.create_function("uuid4", 0, lambda: str(uuid.uuid4()))
    ids = {}

    def get_id(table, name):
        key = (table, name)
        if key not in ids:
            if table == "languages":
                cur = con.execute("INSERT INTO languages (lang_code) VALUES (?)", (name,))
            elif table in ("tags", "publishers"):
                cur = con.execute(f"INSERT INTO {table} (name) VALUES (?)", (name,))
            else:
                cur = con.execute(f"INSERT INTO {table} (name, sort) VALUES (?, ?)", (name, name))
            ids[key] = cur.lastrowid
        return ids[key]

    def rating_id(value):
        key = ("ratings", value)
        if key not in ids:
            ids[key] = con.execute("INSERT INTO ratings (rating) VALUES (?)", (value,)).lastrowid
        return ids[key]

    for book_id, (title, author, series, tags, lang, year, publisher, rating, formats, blurb) in enumerate(BOOKS, 1):
        rel = f"{author}/{title} ({book_id})"
        folder = os.path.join(library, rel)
        os.makedirs(folder, exist_ok=True)
        added = f"2026-{(book_id % 11) + 1:02d}-{(book_id % 27) + 1:02d} 10:00:00+00:00"
        con.execute("INSERT INTO books (id, title, author_sort, timestamp, pubdate, series_index, path, "
                    "has_cover, last_modified) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
                    (book_id, title, author, added, f"{year:04d}-01-01 00:00:00+00:00",
                     series[1] if series else 1.0, rel, added))
        con.execute("INSERT INTO books_authors_link (book, author) VALUES (?, ?)", (book_id, get_id("authors", author)))
        if series:
            con.execute("INSERT INTO books_series_link (book, series) VALUES (?, ?)", (book_id, get_id("series", series[0])))
        for tag in tags:
            con.execute("INSERT INTO books_tags_link (book, tag) VALUES (?, ?)", (book_id, get_id("tags", tag)))
        con.execute("INSERT INTO books_languages_link (book, lang_code, item_order) VALUES (?, ?, 0)",
                    (book_id, get_id("languages", lang)))
        con.execute("INSERT INTO books_publishers_link (book, publisher) VALUES (?, ?)",
                    (book_id, get_id("publishers", publisher)))
        if rating:
            con.execute("INSERT INTO books_ratings_link (book, rating) VALUES (?, ?)", (book_id, rating_id(rating)))
        con.execute("INSERT INTO comments (book, text) VALUES (?, ?)", (book_id, f"<p>{escape(blurb)}</p>"))

        make_cover(os.path.join(folder, "cover.jpg"), title, author, series)
        stem = f"{title} - {author}"
        for fmt in formats:
            file = os.path.join(folder, f"{stem}.{fmt.lower()}")
            if fmt == "EPUB":
                make_epub(file, title, author, lang, blurb)
            elif fmt == "PDF":
                make_pdf(file, title)
            else:  # MOBI/AZW3 placeholders: listed and downloadable, not readable
                with open(file, "wb") as f:
                    f.write(b"demo placeholder\n")
            con.execute("INSERT INTO data (book, format, uncompressed_size, name) VALUES (?, ?, ?, ?)",
                        (book_id, fmt, os.path.getsize(file), stem))
    con.commit()
    con.close()
