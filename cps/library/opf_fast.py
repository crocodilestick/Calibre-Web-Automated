# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Read an EPUB's metadata straight from its OPF, fast, for batched imports.

calibre's own EPUB reader takes about 1.6 ms a book and, when a book has no cover, renders
one from the first page in a separate process (about 130 ms a book). For a bulk import
that is most of the time. This reads the OPF with zipfile and ElementTree instead, about
0.15 ms a book, and only extracts a cover the book actually declares. On the test fixtures
and 1,000 synthetic books it returns the same title, authors, tags, publisher and year as
calibre; languages stay as the OPF writes them ("en"), for the writer to normalise.

Standard library only: the job worker and its process pool load it without importing the
``cps`` package (which would build the Flask app). Anything it cannot read with
confidence raises ``OpfError``; the caller then imports that one file the old way, through
calibre, so nothing is lost by being strict here.

    item = parse_epub("book.epub", cover_dir="covers")
    # {"path", "fmt", "title", "authors", "tags", "series", "series_index", "publisher",
    #  "pubdate", "languages", "identifiers", "comments", "cover_path"}
"""

import os
import posixpath
import re
import uuid
import zipfile
from html.parser import HTMLParser
from urllib.parse import unquote
from xml.etree import ElementTree

__all__ = ["OpfError", "parse_epub", "names_cover", "MAX_OPF_BYTES", "MAX_COVER_BYTES"]

MAX_OPF_BYTES = 4 * 1024 * 1024      # a real OPF is a few KB; anything bigger is not one
MAX_COVER_BYTES = 30 * 1024 * 1024   # matches the order of cover_download_max_mb
_CONTAINER = "META-INF/container.xml"
_COVER_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}
_DECLARATIONS = re.compile(rb"\A\s*(<\?xml\s[^>]*\?>)(?:\s*<\?xml\s[^>]*\?>)*")
_IGNORED_ID_SCHEMES = {"uuid", "calibre", "uri", "url", ""}
_ISBN = re.compile(r"^(?:urn:)?isbn:?\s*([0-9Xx-]{10,17})$", re.I)


class OpfError(Exception):
    """The EPUB could not be read here; import it through calibre instead."""


def _local(tag):
    """Element name without its namespace: '{http://purl.org/dc/...}title' -> 'title'."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _attr(element, name):
    """Attribute by local name, whatever namespace prefix the OPF used (opf:role, role)."""
    for key, value in element.attrib.items():
        if _local(key) == name:
            return value
    return None


def _text(element):
    value = "".join(element.itertext()).strip()
    return value or None


def _read_member(archive, name, limit):
    try:
        info = archive.getinfo(name)
    except KeyError:
        raise OpfError(f"missing {name}") from None
    if info.file_size > limit:
        raise OpfError(f"{name} is {info.file_size} bytes, over the {limit} byte limit")
    try:
        return archive.read(info)
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
        raise OpfError(f"cannot read {name}: {exc}") from exc


def _parse_xml(data, what):
    if b"<!ENTITY" in data:
        # Entity declarations have no business in an OPF and are the vehicle for
        # expansion attacks; calibre can deal with the odd legitimate one.
        raise OpfError(f"{what} declares XML entities")
    # A blank line before <?xml ...?>, or that declaration twice (older Kindle fixes put a second
    # one in front). calibre forgives both.
    data = _DECLARATIONS.sub(rb"\1", data, count=1)
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise OpfError(f"{what} is not well-formed XML: {exc}") from exc


def _opf_path(archive):
    root = _parse_xml(_read_member(archive, _CONTAINER, 1024 * 1024), _CONTAINER)
    for element in root.iter():
        if _local(element.tag) == "rootfile":
            media_type = element.get("media-type", "application/oebps-package+xml")
            path = element.get("full-path")
            if path and media_type == "application/oebps-package+xml":
                return path
    raise OpfError("container.xml names no OPF")


def _resolve(opf_path, href):
    """Manifest href -> name inside the zip, relative to the OPF's folder."""
    href = unquote(href.split("#", 1)[0])
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(opf_path), href))
    if joined.startswith("../") or joined == "..":
        raise OpfError(f"manifest item points outside the book: {href}")
    return joined


def _refines(metas):
    """EPUB 3 <meta refines="#id" property="..."> -> {id: {property: value}}."""
    out = {}
    for meta in metas:
        target = meta.get("refines", "")
        prop = meta.get("property")
        if target.startswith("#") and prop:
            out.setdefault(target[1:], {})[prop] = _text(meta)
    return out


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _authors(creators, refined, version):
    """dc:creator elements that are authors. EPUB 2 marks them opf:role="aut", EPUB 3 with
    a refining role meta. As in calibre, a creator with no role is an author too in EPUB 2;
    in EPUB 3 only when no creator is marked as one."""
    epub3 = (version or "").strip().startswith("3")
    authors, unroled = [], []
    for creator in creators:
        name = _text(creator)
        if not name:
            continue
        role = _attr(creator, "role") or refined.get(creator.get("id", ""), {}).get("role")
        if role is None:
            (unroled if epub3 else authors).append(name)
        elif role.strip().lower() == "aut":
            authors.append(name)
    return authors or unroled


def _identifiers(elements, unique_id):
    found = {}
    for element in elements:
        value = _text(element)
        if not value:
            continue
        scheme = (_attr(element, "scheme") or "").strip().lower()
        match = _ISBN.match(value)
        if match:
            scheme, value = "isbn", match.group(1).replace("-", "").upper()
        elif not scheme and ":" in value and not value.lower().startswith(("urn:uuid:", "http")):
            scheme, value = value.split(":", 1)
            scheme = scheme.strip().lower()
            value = value.strip()
        if scheme == "isbn":
            value = value.replace("-", "").replace(" ", "").upper()
        if element.get("id") == unique_id and scheme in ("", "uuid"):
            continue
        if scheme in _IGNORED_ID_SCHEMES or not value:
            continue
        found.setdefault(scheme, value)
    return found


def _series(metas, refined):
    """calibre's EPUB 2 metas first, then the EPUB 3 belongs-to-collection form."""
    series = index = None
    for meta in metas:
        name = meta.get("name")
        if name == "calibre:series":
            series = (meta.get("content") or "").strip() or None
        elif name == "calibre:series_index":
            index = _float(meta.get("content"))
    if series:
        return series, index
    for meta in metas:
        if meta.get("property") == "belongs-to-collection" and _text(meta):
            props = refined.get(meta.get("id", ""), {})
            if props.get("collection-type", "series") == "series":
                return _text(meta), _float(props.get("group-position"))
    return None, None


def _tags(subjects):
    """dc:subject values split on commas, as calibre does ("Holmes, Sherlock" is two tags)."""
    tags = []
    for element in subjects:
        for tag in (_text(element) or "").split(","):
            tag = tag.strip()
            if tag and tag not in tags:
                tags.append(tag)
    return tags


def _pubdate(dates):
    """Prefer the date marked as publication (EPUB 2 opf:event); otherwise the first one."""
    chosen = None
    for element in dates:
        value = _text(element)
        if not value:
            continue
        event = (_attr(element, "event") or "").lower()
        if event == "publication":
            return value
        if chosen is None and event not in ("modification", "creation", "conversion"):
            chosen = value
    return chosen


def _cover_item(manifest, metas):
    """The manifest item the book declares as its cover image, or None."""
    for item in manifest:  # EPUB 3
        if "cover-image" in (item.get("properties") or "").split():
            return item
    by_id = {item.get("id"): item for item in manifest}
    for meta in metas:  # EPUB 2: <meta name="cover" content="manifest id">
        if meta.get("name") == "cover":
            item = by_id.get(meta.get("content"))
            if item is not None and (item.get("media-type") or "").startswith("image/"):
                return item
    return None


MAX_COVER_PAGE_BYTES = 256 * 1024
MAX_COVER_PAGE_TEXT = 20             # characters beside the picture, on a page that is a cover


class _CoverPage(HTMLParser):
    """The pictures and the amount of visible text on one page."""

    def __init__(self):
        super().__init__()
        self.images, self.text, self._skip = [], 0, 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("title", "style", "script"):
            self._skip += 1
        elif tag == "img" and attrs.get("src"):
            self.images.append(attrs["src"])
        elif tag in ("image", "svg:image") and (attrs.get("xlink:href") or attrs.get("href")):
            self.images.append(attrs.get("xlink:href") or attrs["href"])

    def handle_startendtag(self, tag, attrs):
        if tag not in ("title", "style", "script"):
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ("title", "style", "script") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.text += len("".join(data.split()))


def _page_cover_item(archive, opf_path, package, manifest):
    """The manifest item of the picture on the book's cover page: the guide's cover page, else
    the first page. For books that show a cover without declaring one. None when the page is
    anything but a single picture, such as a title page."""
    by_id = {item.get("id"): item for item in manifest}
    by_name = {}
    for item in manifest:
        try:
            by_name[_resolve(opf_path, item.get("href") or "")] = item
        except OpfError:
            continue
    guide = [e.get("href") for e in package.iter()
             if _local(e.tag) == "reference" and (e.get("type") or "").lower() == "cover"]
    first = next((e.get("idref") for e in package.iter() if _local(e.tag) == "itemref"), None)
    if first in by_id:
        guide.append(by_id[first].get("href"))
    for page in filter(None, guide):
        try:
            name = _resolve(opf_path, page)
            item = by_name.get(name)
            if item is not None and (item.get("media-type") or "").lower() in _COVER_TYPES:
                return item
            parsed = _CoverPage()
            parsed.feed(_read_member(archive, name, MAX_COVER_PAGE_BYTES).decode("utf-8", "replace"))
            if len(parsed.images) != 1 or parsed.text > MAX_COVER_PAGE_TEXT:
                continue
            item = by_name.get(_resolve(name, parsed.images[0]))
        except OpfError:
            continue
        if item is not None and (item.get("media-type") or "").lower() in _COVER_TYPES:
            return item
    return None


def names_cover(path):
    """Whether an EPUB has a cover of its own: a declared one that is in the file, or a picture
    as its cover page. Raises OpfError when the book can't be read here."""
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise OpfError(f"not a readable zip: {exc}") from exc
    with archive:
        opf_path = _opf_path(archive)
        package = _parse_xml(_read_member(archive, opf_path, MAX_OPF_BYTES), opf_path)
        manifest = [e for e in package.iter() if _local(e.tag) == "item"]
        declared = _cover_item(manifest, [e for e in package.iter() if _local(e.tag) == "meta"])
        if declared is not None:
            try:
                archive.getinfo(_resolve(opf_path, declared.get("href") or ""))
                return True
            except (KeyError, OpfError):
                pass
        return _page_cover_item(archive, opf_path, package, manifest) is not None


def _extract_cover(archive, opf_path, item, cover_dir):
    media_type = (item.get("media-type") or "").lower()
    ext = _COVER_TYPES.get(media_type)
    href = item.get("href")
    if not ext or not href:
        return None
    data = _read_member(archive, _resolve(opf_path, href), MAX_COVER_BYTES)
    if not data:
        return None
    os.makedirs(cover_dir, exist_ok=True)
    # Our own file name: nothing from inside the book decides where the file lands.
    target = os.path.join(cover_dir, uuid.uuid4().hex + ext)
    with open(target, "wb") as handle:
        handle.write(data)
    return target


def parse_epub(path, cover_dir=None):
    """Metadata of one EPUB as a plain, JSON-safe dict (the shape ``writer.add_books`` takes).

    ``cover_dir``: when given, the declared cover image is written there and its path
    returned in ``cover_path``; the caller owns and cleans that folder. Without a declared one
    the picture on its cover page counts. Otherwise ``cover_path`` is None: none is made up.
    Raises ``OpfError`` for anything it cannot read with confidence.
    """
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise OpfError(f"not a readable zip: {exc}") from exc
    with archive:
        opf_path = _opf_path(archive)
        package = _parse_xml(_read_member(archive, opf_path, MAX_OPF_BYTES), opf_path)
        if _local(package.tag) != "package":
            raise OpfError("OPF root is not <package>")
        metadata = manifest = None
        for child in package:
            name = _local(child.tag)
            if name == "metadata" and metadata is None:
                metadata = child
            elif name == "manifest" and manifest is None:
                manifest = child
        if metadata is None:
            raise OpfError("OPF has no <metadata>")

        elements = {}
        metas = []
        for element in metadata.iter():
            name = _local(element.tag)
            if name == "meta":
                metas.append(element)
            elif element is not metadata:
                elements.setdefault(name, []).append(element)
        refined = _refines(metas)

        titles = [t for t in (_text(e) for e in elements.get("title", [])) if t]
        series, series_index = _series(metas, refined)
        cover_path = None
        if cover_dir is not None and manifest is not None:
            items = [i for i in manifest if _local(i.tag) == "item"]
            item = _cover_item(items, metas)
            if item is None:
                item = _page_cover_item(archive, opf_path, package, items)
            if item is not None:
                cover_path = _extract_cover(archive, opf_path, item, cover_dir)

        description = elements.get("description", [])
        return {
            "path": os.fspath(path),
            "fmt": "EPUB",
            "title": titles[0] if titles else None,
            "authors": _authors(elements.get("creator", []), refined, package.get("version")),
            "tags": _tags(elements.get("subject", [])),
            "series": series,
            "series_index": series_index,
            "publisher": next((t for t in (_text(e) for e in elements.get("publisher", [])) if t), None),
            "pubdate": _pubdate(elements.get("date", [])),
            "languages": [t for t in (_text(e) for e in elements.get("language", [])) if t],
            "identifiers": _identifiers(elements.get("identifier", []), package.get("unique-identifier")),
            "comments": _text(description[0]) if description else None,
            "cover_path": cover_path,
        }
