# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Small stand-ins for library books that are not on a KOReader device yet.

A placeholder has the name the real file will have, so KOReader's history, collections and
covers keep working when the plugin renames the download over it. It carries the title,
authors, series, tags and a scaled cover with a download badge.

EPUB and KEPUB books get an EPUB. PDFs and comics get a real PDF or CBZ: the cover and a page
with the message. KOReader goes by content, but an EPUB named ``.cbz`` opens as a comic with no
message, and one named ``.pdf`` has no cover in KOReader 2025.10.

Every placeholder names ``META-INF/cwa-placeholder.json`` near its end, which is how the plugin
tells one from a book: a file in the zip, a comment in a PDF. Raise BUILD when the output changes, so that devices fetch new ones.
"""

import io
import json
import os
import zipfile
from html import escape

from .. import constants, logger

try:
    from wand.color import Color
    from wand.drawing import Drawing
    from wand.exceptions import WandException
    from wand.font import Font
    from wand.image import Image
    use_IM = True
    COVER_ERRORS = (WandException, OSError, ValueError)
except (ImportError, RuntimeError):
    use_IM = False
    COVER_ERRORS = (OSError, ValueError)

log = logger.create()

BUILD = 2
MARKER = "META-INF/cwa-placeholder.json"
COVER_SIZE = (400, 600)
MAX_PLAIN_COVER = 300 * 1024
MESSAGE = "This book is not on the device yet. Open it from the CWA menu to download it."

_CONTAINER = ('<?xml version="1.0"?>\n<container version="1.0" '
              'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
              'full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')


def _xml(value):
    """Escaped text without the control characters XML 1.0 forbids."""
    return escape("".join(c for c in str(value or "") if c in "\t\n\r" or ord(c) >= 32
                          and not 0xD800 <= ord(c) <= 0xDFFF and c not in "\ufffe\uffff"))


def _badge(picture):
    """Draw a round download arrow in the bottom right corner, above the reading bar that KOReader's
    shelves draw along the foot of a cover."""
    r = max(round(picture.width * 0.11), 8)
    x, y = picture.width - r - r // 3, picture.height - r - round(picture.width * 0.12)
    line = max(r // 7, 2)
    with Drawing() as draw:
        draw.stroke_color, draw.stroke_width, draw.fill_color = Color("white"), max(line // 2, 1), Color("#1e1e1e")
        draw.circle((x, y), (x + r, y))
        draw.stroke_width = line
        draw.line((x, y - r * 0.5), (x, y + r * 0.25))
        draw.stroke_width, draw.fill_color = 0, Color("white")
        draw.polygon([(x - r * 0.4, y + r * 0.05), (x + r * 0.4, y + r * 0.05), (x, y + r * 0.55)])
        draw(picture)


def _jpeg(picture):
    picture.format = "jpeg"
    picture.compression_quality = 78
    return picture.make_blob()


def cover_jpeg(path, badge=True):
    """The cover file scaled down, with the badge, or None when there is no usable one."""
    if not path or not os.path.isfile(path):
        return None
    try:
        if not use_IM:  # a pip install may lack it: the cover as it is, when small enough
            if not _is_jpeg(path) or os.path.getsize(path) > MAX_PLAIN_COVER:
                return None
            with open(path, "rb") as f:
                return f.read()
        # The hint lets JPEG skip decoding pixels we throw away.
        with Image() as picture:
            picture.options["jpeg:size"] = "{}x{}".format(*(2 * side for side in COVER_SIZE))
            picture.read(filename="jpeg:" + path if _is_jpeg(path) else path)
            picture.strip()
            picture.background_color = Color("white")
            picture.alpha_channel = "remove"
            picture.transform_colorspace("srgb")
            picture.transform(resize="{}x{}>".format(*COVER_SIZE))
            if badge:
                _badge(picture)
            return _jpeg(picture)
    except COVER_ERRORS as e:
        log.warning("Placeholder: could not read the cover %s: %s", path, e)
        return None


def title_cover(title, authors):
    """A cover with the title and author on it, for a book that has none, so it shows the
    badge too. None when the font lacks the script: KOReader then draws its own cover."""
    texts = [" ".join(str(text or "").split()) for text in (title, ", ".join(authors[:2]))]
    if not use_IM or not texts[0] or any(ord(c) >= 0x530 and not 0x2000 <= ord(c) <= 0x206F for c in "".join(texts)):
        return None
    font = os.path.join(constants.STATIC_DIR, "standard_fonts", "LiberationSans-Regular.ttf")
    width, height = COVER_SIZE
    try:
        with Image(width=width, height=height, background=Color("#464a52")) as picture:
            for text, size, limit, top, room in ((texts[0], 40, 90, 60, 300), (texts[1], 24, 60, 380, 90)):
                if not text:
                    continue
                text = text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
                # A leading @ or a % would be read as a file name or an escape.
                text = text.replace("\\", "\\\\").replace("%", "%%")
                picture.caption(("\\" if text[0] == "@" else "") + text, left=30, top=top, width=width - 60,
                                height=room, font=Font(font, size, Color("white")), gravity="center")
            _badge(picture)
            return _jpeg(picture)
    except COVER_ERRORS as e:
        log.warning("Placeholder: could not draw a cover: %s", e)
        return None


def _is_jpeg(path):
    with open(path, "rb") as f:
        return f.read(3) == b"\xff\xd8\xff"


def _message_picture():
    """The message as a picture: drawing text would need a font on the server."""
    with open(os.path.join(constants.STATIC_DIR, "koreader-placeholder.jpg"), "rb") as f:
        return f.read()


def _page(title, body):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{}'
            '</title></head><body>{}</body></html>').format(_xml(title), body)


def _epub(info, cover):
    uid = "urn:cwa:placeholder:{}".format(info["book_id"])
    meta = ['<dc:identifier id="id">{}</dc:identifier>'.format(uid),
            "<dc:title>{}</dc:title>".format(_xml(info["title"])),
            "<dc:language>{}</dc:language>".format(_xml(info.get("language") or "und"))]
    meta += ['<dc:creator opf:role="aut">{}</dc:creator>'.format(_xml(a)) for a in info["authors"]]
    meta += ["<dc:subject>{}</dc:subject>".format(_xml(t)) for t in info["tags"]]
    if info.get("series"):
        meta.append('<meta name="calibre:series" content="{}"/>'.format(_xml(info["series"])))
        meta.append('<meta name="calibre:series_index" content="{}"/>'.format(_xml(info["series_index"])))
    items = ['<item id="page" href="page.xhtml" media-type="application/xhtml+xml"/>',
             '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>']
    spine, guide = ['<itemref idref="page"/>'], ""
    files = {}
    if cover:  # without one KOReader draws its own from the title and author
        meta.append('<meta name="cover" content="cover"/>')
        items += ['<item id="cover" href="cover.jpg" media-type="image/jpeg"/>',
                  '<item id="coverpage" href="cover.xhtml" media-type="application/xhtml+xml"/>']
        spine.insert(0, '<itemref idref="coverpage"/>')
        guide = '<guide><reference type="cover" title="Cover" href="cover.xhtml"/></guide>'
        files["cover.xhtml"] = _page(info["title"], '<div><img src="cover.jpg" alt="" style="width:100%"/></div>')
    files["content.opf"] = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
        'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:opf="http://www.idpf.org/2007/opf">{}</metadata><manifest>{}</manifest><spine toc="ncx">{}</spine>{}'
        '</package>').format("".join(meta), "".join(items), "".join(spine), guide)
    files["page.xhtml"] = _page(info["title"], "<h1>{}</h1><p>{}</p>".format(_xml(info["title"]), _xml(MESSAGE)))
    files["toc.ncx"] = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        '<head><meta name="dtb:uid" content="{0}"/></head><docTitle><text>{1}</text></docTitle><navMap>'
        '<navPoint id="n" playOrder="1"><navLabel><text>{1}</text></navLabel><content src="page.xhtml"/></navPoint>'
        '</navMap></ncx>').format(uid, _xml(info["title"]))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", _CONTAINER)
        z.writestr(MARKER, _marker(info))
        for name, text in files.items():
            z.writestr(name, text)
        if cover:
            z.writestr("cover.jpg", cover, zipfile.ZIP_STORED)
    return out.getvalue()


def _cbz(info, cover):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        if cover:
            z.writestr("001.jpg", cover)
        z.writestr("002.jpg", _message_picture())
        z.writestr(MARKER, _marker(info))
    return out.getvalue()


def _jpeg_shape(data):
    """(width, height, components) from the JPEG's frame header, or None."""
    at = 2
    while at + 9 < len(data) and data[at] == 0xFF:
        kind, length = data[at + 1], int.from_bytes(data[at + 2:at + 4], "big")
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(data[at + 7:at + 9], "big"), int.from_bytes(data[at + 5:at + 7], "big"), data[at + 9]
        at += 2 + length
    return None


def _pdf_text(value):
    text = "".join(c for c in str(value or "") if ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF)
    return b"<" + (b"\xfe\xff" + text.encode("utf-16-be")).hex().encode() + b">"


def _pdf(info, cover):
    """One page per picture, each the size of its picture."""
    pictures = [(data, shape) for data, shape in ((d, _jpeg_shape(d)) for d in (cover, _message_picture()) if d)
                if shape and shape[2] in (1, 3)]
    objects = [b"<</Type/Catalog/Pages 2 0 R>>",
               b"<</Type/Pages/Count %d/Kids[%s]>>" % (
                   len(pictures), b" ".join(b"%d 0 R" % (4 + 3 * i) for i in range(len(pictures)))),
               b"<</Title %s/Author %s/Keywords %s>>" % (
                   _pdf_text(info["title"]), _pdf_text(", ".join(info["authors"])), _pdf_text(", ".join(info["tags"])))]
    for i, (data, (width, height, components)) in enumerate(pictures):
        page = 4 + 3 * i
        draw = b"%d 0 0 %d 0 0 cm /P Do" % (width, height)
        objects += [
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 %d %d]/Contents %d 0 R/Resources<</XObject<</P %d 0 R>>>>>>" % (
                width, height, page + 1, page + 2),
            b"<</Length %d>>stream\n%s\nendstream" % (len(draw), draw),
            b"<</Type/XObject/Subtype/Image/Width %d/Height %d/BitsPerComponent 8/ColorSpace/%s/Filter/DCTDecode"
            b"/Length %d>>stream\n%s\nendstream" % (
                width, height, b"DeviceGray" if components == 1 else b"DeviceRGB", len(data), data)]
    out, places = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    out += b"%%%s %s\n" % (MARKER.encode(), _marker(info).encode())
    return out + b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<</Size %d/Root 1 0 R/Info 3 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, b"".join(b"%010d 00000 n \n" % place for place in places), len(objects) + 1, len(out))


def _marker(info):
    return json.dumps({"book_id": info["book_id"], "format": info["format"], "version": info["version"]})


def build(info, cover_path=None):
    """The placeholder's bytes. ``info``: book_id, format, version, title, authors, tags,
    series, series_index, language."""
    cover = cover_jpeg(cover_path) or title_cover(info["title"], info["authors"])
    return {"CBZ": _cbz, "PDF": _pdf}.get(info["format"], _epub)(info, cover)
