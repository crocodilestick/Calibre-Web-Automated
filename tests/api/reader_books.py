# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Real MOBI, AZW3, FB2 and CBZ files for the reader tests, and disposable books holding them.

Used by tests/api/test_api_reader.py and tests/webapp/test_reader_formats.py.
"""

import io
import os
import shutil
import struct
import tarfile
import wave
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
AUTHOR = "Reader Formats"


def mobi_bytes():
    """A MOBI 6 book (Alice's Adventures in Wonderland)."""
    return (FIXTURES / "sample_books" / "alice_in_wonderland.mobi").read_bytes()


def azw3_bytes():
    """A KF8 book: "Kindle Fixture", chapters "Chapter One" and "Chapter Two"."""
    return (FIXTURES / "reader" / "kindle-fixture.azw3").read_bytes()


def with_drm(data):
    """The same MOBI/AZW3 with the PalmDOC header's encryption field set (Mobipocket DRM)."""
    data = bytearray(data)
    record0 = int.from_bytes(data[78:82], "big")
    data[record0 + 12:record0 + 14] = (2).to_bytes(2, "big")
    return bytes(data)


def fb2_bytes():
    sections = "".join(
        "<section><title><p>Part {n}</p></title>{paras}</section>".format(
            n=n, paras="".join("<p>FictionBook part {} line {}.</p>".format(n, i) for i in range(1, 30)))
        for n in (1, 2))
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">'
            '<description><title-info><genre>prose</genre><author><first-name>Fiction</first-name>'
            '<last-name>Book</last-name></author><book-title>FictionBook Fixture</book-title><lang>en</lang>'
            '</title-info></description><body>{}</body></FictionBook>').format(sections).encode()


def cbz_bytes(pages=3):
    """A comic of `pages` PNG pages, each saying "Page N" in big letters. Same bytes every call."""
    from PIL import Image, ImageDraw
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in range(1, pages + 1):
            img = Image.new("RGB", (600, 900), (250, 240, 215))
            draw = ImageDraw.Draw(img)
            draw.rectangle((30, 30, 570, 870), outline=(40, 40, 40), width=8)
            draw.text((200, 400), "Page {}".format(n), fill=(20, 20, 20), font_size=72)
            buf = io.BytesIO()
            img.save(buf, "PNG")
            # A fixed date: by default the entry is stamped with the current time.
            z.writestr(zipfile.ZipInfo("page{:03d}.png".format(n), date_time=(2026, 1, 1, 0, 0, 0)), buf.getvalue())
    return out.getvalue()


def _pages(archive):
    with zipfile.ZipFile(io.BytesIO(cbz_bytes(archive))) as z:
        return [(name, z.read(name)) for name in z.namelist()]


def cbr_bytes(pages=3):
    """The comic as a RAR 3 archive, its files stored uncompressed."""
    def block(kind, flags, body, data=b""):
        head = struct.pack("<BHH", kind, flags, 7 + len(body)) + body
        return struct.pack("<H", zlib.crc32(head) & 0xFFFF) + head + data
    out = b"Rar!\x1a\x07\x00" + block(0x73, 0, b"\0" * 6)
    for name, data in _pages(pages):
        name = name.encode()
        body = struct.pack("<IIBIIBBHI", len(data), len(data), 3, zlib.crc32(data), 0x5C210000, 20, 0x30,
                           len(name), 0o100644) + name
        out += block(0x74, 0x8000, body, data)
    return out + block(0x7B, 0x4000, b"")


def cbt_bytes(pages=3):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for name, data in _pages(pages):
            info = tarfile.TarInfo("comic/" + name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def cb7_bytes(pages=3):
    import py7zr
    out = io.BytesIO()
    with py7zr.SevenZipFile(out, "w") as archive:
        for name, data in _pages(pages):
            archive.writestr(data, name)
    return out.getvalue()


def pdf_bytes(pages=3):
    from PIL import Image
    images = [Image.open(io.BytesIO(data)).convert("RGB") for __, data in _pages(pages)]
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:])
    return out.getvalue()


def text_pdf_bytes(pages=12):
    """A PDF with words on every page, a two-level outline and a web link on page 1. The
    word "lantern" is on pages 3 and 8, twice on page 8."""
    chapters = [("Setting out", 1, []), ("The long road", 5, [("A lantern", 8)]), ("Home again", 10, [])]
    out, at = bytearray(b"%PDF-1.4\n"), {}

    def add(num, body):
        at[num] = len(out)
        out.extend("{} 0 obj\n".format(num).encode() + body + b"\nendobj\n")

    def page_ref(n):
        return 10 + 2 * n

    ids, nxt = [], page_ref(pages) + 10
    for __, __, kids in chapters:
        ids.append(nxt)
        nxt += 1 + len(kids)
    add(1, b"<< /Type /Catalog /Pages 2 0 R /Outlines 4 0 R >>")
    add(2, "<< /Type /Pages /Count {} /Kids [{}] >>".format(
        pages, " ".join("{} 0 R".format(page_ref(n)) for n in range(1, pages + 1))).encode())
    add(3, b"<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman >>")
    add(4, "<< /Type /Outlines /First {} 0 R /Last {} 0 R /Count {} >>".format(ids[0], ids[-1], len(ids)).encode())
    add(5, b"<< /Type /Annot /Subtype /Link /Rect [72 60 300 90] /Border [0 0 0] "
           b"/A << /S /URI /URI (https://example.com/) >> >>")
    dest = "/Dest [{} 0 R /XYZ 0 792 0]"
    for i, (title, n, kids) in enumerate(chapters):
        extra = " /Next {} 0 R".format(ids[i + 1]) if i + 1 < len(ids) else ""
        extra += " /Prev {} 0 R".format(ids[i - 1]) if i else ""
        if kids:
            extra += " /First {0} 0 R /Last {1} 0 R /Count {2}".format(ids[i] + 1, ids[i] + len(kids), len(kids))
        add(ids[i], "<< /Title ({}) /Parent 4 0 R {}{} >>".format(title, dest.format(page_ref(n)), extra).encode())
        for k, (kid, kn) in enumerate(kids):
            add(ids[i] + 1 + k, "<< /Title ({}) /Parent {} 0 R {} >>".format(
                kid, ids[i], dest.format(page_ref(kn))).encode())
    for n in range(1, pages + 1):
        lines = ["This is page {} of the journey.".format(n)] + ["The road went on over the hills and down again."] * 20
        if n == 3:
            lines[5] = "She lit the lantern and looked at the map."
        if n == 8:
            lines[4], lines[15] = "The lantern had gone out.", "He carried the LANTERN home."
        text = " ".join("({}) Tj T*".format(line) for line in lines)
        stream = "0.8 0.2 0.1 rg 72 700 200 24 re f 0 g BT /F1 18 Tf 26 TL 72 660 Td {} ET".format(text).encode()
        add(page_ref(n), "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {} 0 R "
                         "/Resources << /Font << /F1 3 0 R >> >>{} >>".format(
                             page_ref(n) + 1, " /Annots [5 0 R]" if n == 1 else "").encode())
        add(page_ref(n) + 1, "<< /Length {} >>\nstream\n".format(len(stream)).encode() + stream + b"\nendstream")
    xref, size = len(out), max(at) + 1
    out.extend("xref\n0 {}\n0000000000 65535 f \n".format(size).encode())
    for num in range(1, size):
        out.extend("{:010d} 00000 {} \n".format(at.get(num, 0), "n" if num in at else "f").encode())
    out.extend("trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{}\n%%EOF\n".format(size, xref).encode())
    return bytes(out)


def djvu_bytes():
    """Three pages saying "Page N" (cjb2 and djvm of djvulibre)."""
    return (FIXTURES / "reader" / "pages.djvu").read_bytes()


def wav_bytes(seconds=60):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(b"\x80" * 8000 * seconds)
    return out.getvalue()


def txt_bytes():
    """Hard-wrapped plain text in Windows-1252 with two chapters."""
    line = "The caf\u00e9 on the corner was closed, and nobody in the town knew why it was."
    paragraph = "\r\n".join([line] * 3 + ["The end of it."])
    chapter = "\r\n\r\n".join([paragraph] * 12)
    return "Chapter 1\r\n\r\n{0}\r\n\r\nChapter 2: Later\r\n\r\n{0}\r\n".format(chapter).encode("cp1252")


BUILDERS = {"MOBI": mobi_bytes, "AZW3": azw3_bytes, "FB2": fb2_bytes, "CBZ": cbz_bytes}


def make_book(title, files):
    """A book holding `files` ({FORMAT: bytes}) on disk and in metadata.db. Returns its id."""
    from cps import calibre_db, config, db
    calibre_db.create_functions(config)
    session = calibre_db.session
    now = datetime.now(timezone.utc)
    book = db.Books(title, title, AUTHOR, now, datetime(2000, 1, 1), 1.0, now,
                    "placeholder/placeholder", None, [], [])
    session.add(book)
    session.flush()
    book.path = "{}/{} ({})".format(AUTHOR, title, book.id)
    author = session.query(db.Authors).filter(db.Authors.name == AUTHOR).first() or db.Authors(AUTHOR, AUTHOR)
    book.authors.append(author)
    book.languages.append(session.query(db.Languages).filter(db.Languages.lang_code == "eng").one())
    for fmt, data in files.items():
        session.add(db.Data(book.id, fmt, len(data), title))
    session.commit()
    folder = os.path.join(config.get_book_path(), book.path)
    os.makedirs(folder, exist_ok=True)
    for fmt, data in files.items():
        with open(os.path.join(folder, "{}.{}".format(title, fmt.lower())), "wb") as f:
            f.write(data)
    return book.id


def remove_book(book_id):
    """Undo make_book: the rows, the folder, and any places saved for it."""
    from cps import calibre_db, config, db, ub
    session = calibre_db.session
    book = session.query(db.Books).filter(db.Books.id == book_id).first()
    if book is None:
        return
    folder = os.path.join(config.get_book_path(), book.path)
    session.query(db.Data).filter(db.Data.book == book_id).delete()
    book.authors.clear()
    book.languages.clear()
    session.delete(book)
    session.commit()
    shutil.rmtree(folder, ignore_errors=True)
    for model in (ub.Bookmark, ub.ReadBook):
        ub.session.query(model).filter(model.book_id == book_id).delete()
    for state in ub.session.query(ub.KoboReadingState).filter(ub.KoboReadingState.book_id == book_id).all():
        ub.session.delete(state)
    ub.session.commit()
