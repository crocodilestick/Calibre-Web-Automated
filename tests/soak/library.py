# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Builds a large synthetic Calibre library for the soak harness.

Titles, authors, series and tags come from a seeded generator, so two runs with the same
--books and --seed give the same library. About 2% of books are near-duplicates (same
title and author, different id) so duplicate scans have work to do. Every book gets one
small EPUB; no covers, to keep a 20,000-book library under a minute to build.
"""

import argparse
import os
import random
import shutil
import sqlite3
import uuid
import zipfile

WORDS = ("amber archive atlas autumn beacon binary cathedral cipher compass copper crown "
         "delta drift ember engine falcon feather frontier garden glass harbor hollow iron "
         "island lantern ledger marble meridian mirror monsoon night north ocean orchard "
         "paper pilgrim quarry quiet raven river saffron salt shadow signal silver solstice "
         "spire stone storm summer thread tide timber tower velvet voyage willow winter").split()
FIRST = ("Ada Bram Cleo Dara Emil Faye Gus Hana Ivo Jun Kaia Lev Mira Nico Oona Pax Rhea "
         "Sami Tova Uri Vera Wes Xan Yara Zeb").split()
LAST = ("Abbott Brandt Castell Dorsey Ekwueme Falk Grieve Holm Ishida Jansen Kowal Lund "
        "Moreau Novak Okafor Petrov Quist Rasmussen Sato Toivonen Ulloa Varga Wexley Yilmaz Zoll").split()
TAGS = ("Fantasy Science Fiction Mystery History Poetry Essays Travel Biography Thriller "
        "Romance Horror Philosophy Cooking Art Nature").split()
LANGS = ("eng", "eng", "eng", "deu", "fra", "spa")


def _title(rng):
    return " ".join(rng.choice(WORDS).capitalize() for _ in range(rng.randint(1, 4)))


def _epub_bytes(title, author):
    from io import BytesIO
    from html import escape
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                   '<rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>'
                   '</rootfiles></container>')
        z.writestr("content.opf",
                   '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
                   'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f'<dc:identifier id="id">urn:uuid:{uuid.uuid4()}</dc:identifier><dc:title>{escape(title)}</dc:title>'
                   f'<dc:creator>{escape(author)}</dc:creator><dc:language>en</dc:language></metadata>'
                   '<manifest><item id="c" href="c.xhtml" media-type="application/xhtml+xml"/></manifest>'
                   '<spine><itemref idref="c"/></spine></package>')
        z.writestr("c.xhtml", f'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>{escape(title)}</p></body></html>')
    return buf.getvalue()


def build(library, empty_library, books, seed=1):
    """Create `library` from `empty_library` with `books` synthetic books. Returns the count."""
    rng = random.Random(seed)
    if os.path.exists(library):
        shutil.rmtree(library)
    shutil.copytree(empty_library, library)
    stray = os.path.join(library, "app.db")
    if os.path.exists(stray):
        os.remove(stray)
    con = sqlite3.connect(os.path.join(library, "metadata.db"))
    # Calibre's triggers call these; the real ones live in calibre and in cps/db.py.
    con.create_function("title_sort", 1, lambda t: t)
    con.create_function("uuid4", 0, lambda: str(uuid.uuid4()))
    ids = {}

    def named(table, name):
        key = (table, name)
        if key not in ids:
            if table == "languages":
                cur = con.execute("INSERT INTO languages (lang_code) VALUES (?)", (name,))
            elif table == "tags":
                cur = con.execute("INSERT INTO tags (name) VALUES (?)", (name,))
            else:
                cur = con.execute(f"INSERT INTO {table} (name, sort) VALUES (?, ?)", (name, name))
            ids[key] = cur.lastrowid
        return ids[key]

    previous = []
    for book_id in range(1, books + 1):
        if previous and rng.random() < 0.02:
            title, author = rng.choice(previous)
        else:
            title, author = _title(rng), f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            previous.append((title, author))
            if len(previous) > 500:
                previous.pop(0)
        rel = f"{author}/{title} ({book_id})"
        folder = os.path.join(library, rel)
        os.makedirs(folder, exist_ok=True)
        stamp = f"20{rng.randint(10, 26)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d} 10:00:00+00:00"
        con.execute("INSERT INTO books (id, title, author_sort, timestamp, pubdate, series_index, path, "
                    "has_cover, last_modified) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)",
                    (book_id, title, author, stamp, stamp, float(rng.randint(1, 9)), rel, stamp))
        con.execute("INSERT INTO books_authors_link (book, author) VALUES (?, ?)", (book_id, named("authors", author)))
        if rng.random() < 0.3:
            series = f"The {rng.choice(WORDS).capitalize()} Cycle"
            con.execute("INSERT INTO books_series_link (book, series) VALUES (?, ?)", (book_id, named("series", series)))
        for tag in rng.sample(TAGS, rng.randint(0, 3)):
            con.execute("INSERT INTO books_tags_link (book, tag) VALUES (?, ?)", (book_id, named("tags", tag)))
        con.execute("INSERT INTO books_languages_link (book, lang_code, item_order) VALUES (?, ?, 0)",
                    (book_id, named("languages", rng.choice(LANGS))))
        con.execute("INSERT INTO comments (book, text) VALUES (?, ?)", (book_id, f"<p>{title} by {author}.</p>"))
        stem = f"{title} - {author}"
        data = _epub_bytes(title, author)
        with open(os.path.join(folder, f"{stem}.epub"), "wb") as f:
            f.write(data)
        con.execute("INSERT INTO data (book, format, uncompressed_size, name) VALUES (?, 'EPUB', ?, ?)",
                    (book_id, len(data), stem))
        if book_id % 2000 == 0:
            con.commit()
    con.commit()
    con.close()
    return books


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library")
    parser.add_argument("--books", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--empty-library", default=os.path.join(os.path.dirname(__file__), "..", "..", "empty_library"))
    args = parser.parse_args()
    build(args.library, args.empty_library, args.books, args.seed)
    print(f"{args.books} books in {args.library}")


if __name__ == "__main__":
    main()
