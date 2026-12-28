# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
#
# The crengine model below (which text nodes KOReader keeps, how it condenses
# whitespace, which CSS can change that) is adapted from Calibre-Web-NextGen's
# cps/services/koreader_xpointer.py (GPL-3.0-or-later), which established the
# rules from crengine's source and positions captured on a device.
"""Convert reading positions between the web reader and KOReader.

The web reader (foliate-js) names a place with a standard EPUB CFI such as
``epubcfi(/6/4!/4/10/1:671)``. KOReader names it with a crengine XPointer such
as ``/body/DocFragment[2]/body/p[5]/text().671``. Both address the same XHTML,
but count differently:

CFI (EPUB CFI spec, as foliate-js implements it)
  * steps start at ``<html>``; element ``k`` (0-based) of a parent is ``2(k+1)``
  * the text between two elements is ONE chunk at the odd index between them,
    however many DOM text nodes it holds; comments do not split a chunk
  * offsets are UTF-16 code units into the chunk's raw text

XPointer (crengine)
  * ``DocFragment[N]`` is the N-th spine itemref that names a manifest item
  * element steps count same-named siblings; the index is omitted for an only child
  * whitespace runs are condensed to one space at parse time and some
    whitespace-only text nodes are dropped; offsets are code points in that text

Only chapters both engines provably read as the same tree are converted. Anything
else returns ``None``: a position that cannot be placed exactly is reported as
such, never guessed.
"""

import html
import html.entities
import os
import posixpath
import re
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional
from urllib.parse import unquote

from lxml import etree

from .. import logger
from ..utils.epub_xml import one_declaration

log = logger.create()

_XHTML_NS = "http://www.w3.org/1999/xhtml"
_OPF_NS = "http://www.idpf.org/2007/opf"
_CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"
_EPUB_OPS_NS = "http://www.idpf.org/2007/ops"
_XHTML_MEDIA_TYPE = "application/xhtml+xml"

MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_CHAPTER_BYTES = 8 * 1024 * 1024
MAX_POSITION_CHARS = 4096
_CRENGINE_TEXT_SPLIT = 8192  # crengine splits longer source runs into several nodes
_XML_SPACE = " \t\n\r"

# crengine's display defaults before any stylesheet (fb2def.h); unknown is inline.
_BLOCK_ELEMENTS = frozenset("""
    html body head title hr form pre blockquote div h1 h2 h3 h4 h5 h6 p output
    section ol ul li dl dt dd table caption colgroup col thead tbody tfoot tr
    th td address article aside canvas fieldset figcaption figure footer header
    hgroup legend main nav noscript video center dir menu multicol noframes
    search listing textarea plaintext xmp details dialog summary frame frameset
    iframe noembed template select button marquee applet optgroup datalist map
    area track input keygen param audio source
""".split())
_NONE_ELEMENTS = frozenset("style script base basefont bgsound meta link".split())
_PRE_ELEMENTS = frozenset("pre listing textarea plaintext xmp".split())
_NO_TEXT_ELEMENTS = frozenset("""
    html head svg object embed img image table colgroup col thead tbody tfoot
    tr applet area track input keygen param audio source base basefont bgsound
    meta link
""".split())
_CSS_PROPS = ("display", "float", "white-space")
_PRE_VALUES = ("pre", "pre-wrap", "pre-line", "break-spaces")
_WS_CHAR_REF = re.compile(r"&#(?:0*(?:9|10|13|32)|[xX]0*(?:9|[aAdD]|20));|&(?:Tab|NewLine);")
_NAMED_ENTITY = re.compile(r"&([A-Za-z][A-Za-z0-9]{0,31});")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def cfi_to_xpointer(epub_path, cfi: str) -> Optional[str]:
    """KOReader XPointer for the start of a web-reader CFI (point or range)."""
    return _with_book(epub_path, lambda book: _xpointer_from_cfi(book, cfi))


def xpointer_to_cfi(epub_path, xpointer: str) -> Optional[str]:
    """Web-reader point CFI for a KOReader XPointer."""
    return _with_book(epub_path, lambda book: _cfi_from_xpointer(book, xpointer))


def cfi_to_kobo(epub_path, kepub_path, cfi: str) -> Optional[dict]:
    """Kobo location for a web-reader CFI: the reverse of :func:`kobo_to_position`.

    A Kobo opens a KEPUB at a bookmark's ``Location`` (chapter file and kepubify
    span); a bookmark with only ``ProgressPercent`` shows that percentage in the
    library but opens the book at its first page, and the Kobo then sends that
    first page back as its place. The CFI's place is counted as "N non-space
    characters into the chapter" in the EPUB, and the KEPUB span holding that
    character is the location. The text from there must match in both files.

    Returns ``{"source", "span", "chapter_percent"}``, or None.
    """
    return _with_book(epub_path, lambda book: _kobo_from_cfi(book, kepub_path, cfi))


def cfi_range_to_xpointers(epub_path, cfi: str) -> Optional[tuple]:
    """``(pos0, pos1)``, KOReader's start and end XPointers, for a web-reader range CFI.
    None when either end cannot be placed exactly (or the CFI is a point)."""
    ends = _range_ends(cfi)
    if ends is None:
        return None
    pos0, pos1 = cfi_to_xpointer(epub_path, ends[0]), cfi_to_xpointer(epub_path, ends[1])
    return (pos0, pos1) if pos0 and pos1 else None


def xpointers_to_cfi_range(epub_path, pos0: str, pos1: str) -> Optional[str]:
    """The web-reader range CFI from KOReader's start and end XPointers, as foliate-js
    writes one (common parent, then the two ends). None unless both ends map exactly
    and lie in the same spine item."""
    start, end = xpointer_to_cfi(epub_path, pos0), xpointer_to_cfi(epub_path, pos1)
    if not start or not end:
        return None
    return _join_range(start, end)


def _range_ends(cfi: str) -> Optional[tuple]:
    match = _CFI.fullmatch(cfi or "")
    if not match or len(cfi) > MAX_POSITION_CHARS or match.group(1).count(",") != 2:
        return None
    parent, start, end = match.group(1).split(",")
    if not start or not end:
        return None
    return f"epubcfi({parent}{start})", f"epubcfi({parent}{end})"


def cfi_order(cfi: str) -> Optional[tuple]:
    """A sort key that puts CFIs of one book in reading order, by where each starts.
    None when it is not a CFI."""
    match = _CFI.fullmatch(cfi or "")
    if not match or len(cfi) > MAX_POSITION_CHARS:
        return None
    path = re.sub(r"\[(?:\^.|[^\]^])*\]", "", match.group(1))  # ids and other hints, which may hold anything
    parent, _, rest = path.partition(",")
    return tuple(int(n) for n in re.findall(r"[/:](\d+)", parent + rest.partition(",")[0])) or None


def _cfi_tokens(path: str) -> Optional[list]:
    """A point CFI path as step tokens, the last one carrying the character offset."""
    offset = _CFI_OFFSET.search(path)
    if not offset:
        return None
    steps = list(_CFI_STEP.finditer(path[:offset.start()]))
    if not steps or "".join(m.group(0) for m in steps) != path[:offset.start()]:
        return None
    tokens = [m.group(0) for m in steps]
    tokens[-1] += offset.group(0)
    return tokens


def _join_range(start: str, end: str) -> Optional[str]:
    a, b = _CFI.fullmatch(start), _CFI.fullmatch(end)
    if not a or not b or "!" not in a.group(1) or "!" not in b.group(1):
        return None
    spine_a, _, local_a = a.group(1).partition("!")
    spine_b, _, local_b = b.group(1).partition("!")
    if spine_a != spine_b:
        return None  # a highlight across chapters has no single range CFI
    ta, tb = _cfi_tokens(local_a), _cfi_tokens(local_b)
    if not ta or not tb:
        return None
    common = 0
    while common < len(ta) - 1 and common < len(tb) - 1 and ta[common] == tb[common]:
        common += 1
    return "epubcfi({}!{},{},{})".format(spine_a, "".join(ta[:common]), "".join(ta[common:]), "".join(tb[common:]))


def kobo_to_position(epub_path, kepub_path, source: Optional[str], span: Optional[str],
                     chapter_percent: Optional[float] = None) -> Optional[dict]:
    """KOReader XPointer and web-reader CFI for a Kobo bookmark (#1520).

    A Kobo reading a KEPUB saves its place as a chapter file (``source``) and a
    kepubify span id such as ``kobo.12.3``. CWA makes the KEPUB from the library
    EPUB, so the chapter text is the same in both: the span's place is found in
    the KEPUB chapter as "N non-space characters in", and the same count is
    walked in the EPUB chapter. The text after the span must match in both, or
    the KEPUB is from another edition and the span is not trusted.

    Without a usable span, ``chapter_percent`` (the Kobo's ContentSourceProgressPercent,
    progress within the chapter) gives the start of the paragraph that far in.

    Returns ``{"xpointer", "cfi", "exact"}`` (either string may be None), or None.
    """
    return _with_book(epub_path, lambda book: _kobo_position(book, kepub_path, source, span, chapter_percent))


def kobo_range_to_positions(epub_path, kepub_path, source: Optional[str], start_span: Optional[str],
                             start_char, end_span: Optional[str], end_char,
                             text: Optional[str] = None) -> Optional[dict]:
    """KOReader's ``pos0``/``pos1`` and the web reader's range CFI for a Kobo highlight.

    A Kobo names a highlight by chapter file (``source``) and two kepubify spans,
    each with a character offset into the span's text. Both ends are counted as
    "N non-space characters into the chapter" in the KEPUB and found again in the
    library EPUB. The text between them must be the same in both files, and the
    Kobo's own copy of the words (``text``) when it sent one, or the highlight is
    from another edition and None is returned.

    Returns ``{"pos0", "pos1", "cfi"}``; ``cfi`` is None for a highlight across chapters
    or one the CFI cannot express. None when the ends cannot be placed exactly.
    """
    return _with_book(epub_path, lambda book: _kobo_range(book, kepub_path, source, start_span, start_char,
                                                          end_span, end_char, text))


def range_to_kobo(epub_path, kepub_path, cfi: Optional[str] = None, pos0: Optional[str] = None,
                  pos1: Optional[str] = None) -> Optional[dict]:
    """The Kobo's place of a highlight: the reverse of :func:`kobo_range_to_positions`.

    The highlight is a range CFI, or KOReader's ``pos0`` and ``pos1``. Its ends are counted
    as "N non-space characters into the chapter" in the EPUB and found again in the KEPUB,
    where the words between them must be the same.

    Returns the ``span`` of a Kobo annotation without its chapter title: ``chapterFilename``,
    ``chapterProgress`` (0-1), ``startPath``, ``startChar``, ``endPath`` and ``endChar``.
    None when an end has no exact place or the two are in different files of the KEPUB.
    """
    ends = _range_ends(cfi) if cfi else None
    return _with_book(epub_path, lambda book: _kobo_span_of_range(book, kepub_path, ends, pos0, pos1))


# ---------------------------------------------------------------------------
# Book and chapter loading
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _SpineItem:
    index: int                # position among all itemrefs (CFI spine step)
    itemref_id: Optional[str]
    member: Optional[str]     # zip member
    fragment: Optional[int]   # crengine DocFragment number, 1-based
    trusted: bool             # numbering agrees across crengine DOM versions


@dataclass
class _Book:
    path: str
    spine_step: int
    items: tuple
    fragment_total: int
    chapters: dict


def _with_book(epub_path, fn):
    try:
        path = os.fspath(epub_path)
        stat = os.stat(path)
    except (OSError, TypeError):
        return None
    if stat.st_size > MAX_ARCHIVE_BYTES:
        return None
    try:
        book = _load_book(path, stat.st_mtime_ns, stat.st_size)
        return fn(book) if book is not None else None
    except Exception:
        log.debug("positions: conversion failed for %s", path, exc_info=True)
        return None


def _xml(raw: bytes):
    return etree.fromstring(one_declaration(raw), etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False))


@lru_cache(maxsize=8)
def _load_book(path: str, _mtime_ns: int, _size: int) -> Optional[_Book]:
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        rootfile = _xml(archive.read("META-INF/container.xml")).find(f".//{{{_CONTAINER_NS}}}rootfile")
        if rootfile is None or not rootfile.get("full-path"):
            return None
        opf_path = rootfile.get("full-path")
        package = _xml(archive.read(opf_path))
    spine = package.find(f"{{{_OPF_NS}}}spine")
    if spine is None:
        return None
    spine_step = 2 * ([c for c in package if isinstance(c.tag, str)].index(spine) + 1)
    opf_dir = posixpath.dirname(opf_path)
    manifest = {}
    for item in package.iterfind(f"{{{_OPF_NS}}}manifest/{{{_OPF_NS}}}item"):
        item_id, href = item.get("id"), item.get("href")
        if item_id and href and item_id not in manifest:
            manifest[item_id] = (href, item.get("media-type"))
    items, fragment, trusted = [], 0, True
    for index, ref in enumerate(c for c in spine if isinstance(c.tag, str)):
        entry = manifest.get(ref.get("idref"))
        member = number = None
        if entry is not None:
            href, media_type = entry
            candidate = posixpath.normpath(posixpath.join(opf_dir, unquote(href)))
            member = candidate if candidate in names else None
            fragment += 1
            number = fragment
            # Older crengine DOMs only numbered XHTML items it could open; the two
            # numberings agree while every item so far is such an item.
            trusted = trusted and media_type == _XHTML_MEDIA_TYPE and member is not None
        else:
            trusted = False
        items.append(_SpineItem(index, ref.get("id"), member, number, trusted))
    return _Book(path, spine_step, tuple(items), fragment, {})


@dataclass
class _Chapter:
    root: object
    body: object
    rules: tuple      # (property, value, (tag, classes, ids)) from the book's CSS
    split: frozenset  # decoded text of source runs crengine splits
    kept: dict


def _chapter(book: _Book, item: _SpineItem) -> Optional[_Chapter]:
    if item.member is None or not item.trusted:
        return None
    if item.member not in book.chapters:
        try:
            book.chapters[item.member] = _load_chapter(book.path, item.member)
        except (etree.XMLSyntaxError, UnicodeDecodeError, KeyError):
            log.debug("positions: cannot parse %s in %s", item.member, book.path, exc_info=True)
            book.chapters[item.member] = None
    return book.chapters[item.member]


def _load_chapter(path: str, member: str) -> Optional[_Chapter]:
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo(member)
        if info.file_size > MAX_CHAPTER_BYTES:
            return None
        text = archive.read(member).decode("utf-8-sig")
        if _refused(text):
            return None
        # A browser's XML parser knows the XHTML entities only under an XHTML
        # doctype; without one it fails and foliate re-parses as HTML, a different tree.
        if _NAMED_ENTITY.search(_strip_xml_entities(text)) and "XHTML" not in text[:1024].upper():
            return None
        root = _xml(_numeric_entities(text).encode("utf-8"))
        body = root.find(f"{{{_XHTML_NS}}}body")
        if body is None or etree.QName(root).localname != "html":
            return None
        if _nesting_refused(root):
            return None
        css = _chapter_css(archive, member, root)
    split = frozenset(html.unescape(run) for run in re.findall(r">([^<]{%d,})" % _CRENGINE_TEXT_SPLIT, text))
    return _Chapter(root, body, tuple(_css_rules(css)), split, {})


def _refused(text: str) -> bool:
    # crengine inserts referenced whitespace without condensing it; CDATA is
    # merged differently by the two parsers.
    return bool(_WS_CHAR_REF.search(text)) or "<![CDATA[" in text


def _strip_xml_entities(text: str) -> str:
    return re.sub(r"&(?:amp|lt|gt|quot|apos);", "", text)


def _numeric_entities(text: str) -> str:
    def replace(match):
        name = match.group(1)
        if name in ("amp", "lt", "gt", "quot", "apos"):
            return match.group(0)
        chars = html.entities.html5.get(name + ";")
        return "".join(f"&#{ord(c)};" for c in chars) if chars else match.group(0)
    return _NAMED_ENTITY.sub(replace, text)


def _nesting_refused(root) -> bool:
    """Markup crengine re-boxes (it auto-closes these the way HTML parsers do)."""
    closes_p = frozenset("""address article aside blockquote center details dialog dir
        div dl fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 header hgroup
        hr main menu nav ol p pre section table ul listing xmp plaintext summary search""".split())
    headings = frozenset("h1 h2 h3 h4 h5 h6".split())
    for el in root.iter():
        if not isinstance(el.tag, str) or not _xhtml(el):
            continue
        name = _local(el)
        if name == "p":
            bad = closes_p
        elif name in headings:
            bad = headings
        elif name == "a":
            bad = {"a"}
        else:
            continue
        if any(isinstance(s.tag, str) and _xhtml(s) and _local(s) in bad for s in el.iterdescendants()):
            return True
    return False


def _chapter_css(archive, member: str, root) -> str:
    parts, budget = [], [2 * 1024 * 1024]
    head = root.find(f"{{{_XHTML_NS}}}head")

    def read(target, depth):
        if depth > 4 or budget[0] <= 0:
            return
        try:
            data = archive.read(target).decode("utf-8", errors="replace")
        except KeyError:
            return
        budget[0] -= len(data)
        parts.append(data)
        for imp in re.finditer(r"@import\s+(?:url\()?\s*['\"]?([^'\")\s;]+)", data):
            read(posixpath.normpath(posixpath.join(posixpath.dirname(target), unquote(imp.group(1)))), depth + 1)

    for el in (head if head is not None else []):
        if not isinstance(el.tag, str):
            continue
        if _local(el) == "link" and "stylesheet" in (el.get("rel") or "").lower().split():
            href = el.get("href")
            if href and "://" not in href:
                read(posixpath.normpath(posixpath.join(posixpath.dirname(member), unquote(href))), 0)
        elif _local(el) == "style":
            parts.append(el.text or "")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# CSS: only enough to know when a stylesheet MAY change what is modelled
# ---------------------------------------------------------------------------

def _declarations(block: str):
    for decl in block.split(";"):
        if ":" in decl:
            prop, value = decl.split(":", 1)
            prop = prop.strip().lower()
            if prop in _CSS_PROPS:
                yield prop, value.replace("!important", "").strip().lower()


def _css_rules(css: str):
    css = re.sub(r"/\*.*?\*/", " ", css, flags=re.S)
    css = re.sub(r"@[\w-]+[^{};]*;", " ", css)
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        found = list(_declarations(match.group(2)))
        for selector in match.group(1).split(",") if found else ():
            compound = _subject_compound(selector)
            if compound is not None:
                for prop, value in found:
                    yield prop, value, compound


def _subject_compound(selector: str):
    selector = selector.strip()
    if not selector or "::" in selector or re.search(r":(before|after|first-letter|first-line|marker)\b", selector):
        return None
    last = re.split(r"\s*[>+~]\s*|\s+", selector)[-1]
    last = re.sub(r":[\w-]+(\([^)]*\))?", "", re.sub(r"\[[^\]]*\]", "", last))
    tag = re.match(r"^([A-Za-z][\w-]*|\*)?", last).group(1)
    tag = None if tag in (None, "*") else tag.lower().split("|")[-1]
    return tag, frozenset(re.findall(r"\.([\w-]+)", last)), frozenset(re.findall(r"#([\w-]+)", last))


def _may_match(el, compound) -> bool:
    tag, classes, ids = compound
    return ((tag is None or tag == _local(el).lower())
            and (not classes or classes <= set((el.get("class") or "").split()))
            and (not ids or el.get("id") in ids))


def _category(value: str) -> str:
    value = (value.split() or [""])[0]
    if value == "none":
        return "none"
    return "inline" if value.startswith("inline") or value == "contents" else "block"


def _local(el) -> str:
    return etree.QName(el).localname


def _xhtml(el) -> bool:
    return etree.QName(el).namespace in (None, _XHTML_NS)


def _layout(chapter: _Chapter, el):
    """(display category, certain) under crengine's defaults and the book's CSS."""
    if not _xhtml(el):
        display = "inline"
    elif _local(el) in _NONE_ELEMENTS or el.get("hidden") is not None:
        display = "none"
    elif _local(el) == "span" and "pagebreak" in (el.get(f"{{{_EPUB_OPS_NS}}}type") or "").split():
        display = "none"
    else:
        display = "block" if _local(el) in _BLOCK_ELEMENTS else "inline"
    certain = not ((el.get("align") or "").lower() in ("left", "right")
                   and _local(el) in ("img", "table", "embed", "iframe", "input", "object"))
    rules = list(_declarations(el.get("style") or ""))
    rules += [(p, v) for p, v, c in chapter.rules if p != "white-space" and _may_match(el, c)]
    for prop, value in rules:
        if (prop == "display" and _category(value) != display) or (prop == "float" and value != "none"):
            certain = False
    return display, certain


def _preformatted(chapter: _Chapter, el) -> bool:
    node = el
    while node is not None and isinstance(node.tag, str):
        if _xhtml(node) and _local(node) in _PRE_ELEMENTS:
            return True
        rules = list(_declarations(node.get("style") or ""))
        rules += [(p, v) for p, v, c in chapter.rules if p == "white-space" and _may_match(node, c)]
        if any(p == "white-space" and (v.split() or [""])[0] in _PRE_VALUES for p, v in rules):
            return True
        node = node.getparent()
    return False


# ---------------------------------------------------------------------------
# Text nodes as each engine sees them
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Text:
    """The ``ordinal``-th DOM text child of ``parent``."""
    parent: object
    ordinal: int
    value: str


@dataclass(frozen=True)
class _Pos:
    element: object          # parent of the text, or the addressed element
    text: Optional[_Text]
    offset: int              # code points into text.value


def _raw_children(el):
    """DOM child sequence: str for text nodes; elements, comments and PIs as nodes."""
    out = [el.text] if el.text else []
    for child in el:
        out.append(child)
        if child.tail:
            out.append(child.tail)
    return out


def _is_ws(text: str) -> bool:
    return not text.strip(_XML_SPACE)


def _crengine_texts(chapter: _Chapter, parent) -> Optional[list]:
    if parent not in chapter.kept:
        chapter.kept[parent] = _compute_crengine_texts(chapter, parent)
    return chapter.kept[parent]


def _compute_crengine_texts(chapter: _Chapter, parent):
    if not _xhtml(parent) or _local(parent) in _NO_TEXT_ELEMENTS or _preformatted(chapter, parent):
        return None
    raw, ordinal = [], 0
    for child in _raw_children(parent):
        if isinstance(child, str):
            if len(child) >= _CRENGINE_TEXT_SPLIT or child in chapter.split:
                return None
            raw.append(_Text(parent, ordinal, child))
            ordinal += 1
        elif isinstance(child.tag, str):
            raw.append(child)
    for a, b in zip(raw, raw[1:]):
        if isinstance(a, _Text) and isinstance(b, _Text) and _is_ws(a.value) and _is_ws(b.value):
            return None  # crengine's two trimming passes disagree here
    has_ws = any(isinstance(c, _Text) and _is_ws(c.value) for c in raw)
    display, certain = _layout(chapter, parent)
    layouts = {id(c): _layout(chapter, c) for c in raw if not isinstance(c, _Text)}
    if has_ws and (not certain or not all(ok for _d, ok in layouts.values())):
        return None
    block = display == "block"
    # whitespace arriving while a block has no child yet is never inserted
    while block and raw and isinstance(raw[0], _Text) and _is_ws(raw[0].value):
        raw = raw[1:]
    has_block_child = any(layouts[id(c)][0] == "block" for c in raw if not isinstance(c, _Text))
    if display == "inline" and has_ws and has_block_child:
        return None  # crengine re-boxes blocks inside inlines
    if not block or not has_block_child:
        return [c for c in raw if isinstance(c, _Text)]

    def inline(node):
        return node is not None and (isinstance(node, _Text) or layouts[id(node)][0] == "inline")

    kept = []
    for i, node in enumerate(raw):
        if isinstance(node, _Text):
            if _is_ws(node.value) and not (inline(raw[i - 1] if i else None)
                                           and inline(raw[i + 1] if i + 1 < len(raw) else None)):
                continue
            kept.append(node)
    return kept


def _condense(raw: str):
    """crengine's text for a non-pre node and the raw index of each kept char."""
    out, starts, in_space = [], [], False
    for index, ch in enumerate(raw):
        if ch in _XML_SPACE:
            if in_space:
                continue
            in_space = True
            out.append(" ")
        else:
            in_space = False
            out.append(ch)
        starts.append(index)
    return "".join(out), starts


def _raw_to_condensed(raw: str, offset: int) -> int:
    return sum(1 for start in _condense(raw)[1] if start < offset)


def _condensed_to_raw(raw: str, offset: int) -> Optional[int]:
    text, starts = _condense(raw)
    if offset < 0 or offset > len(text):
        return None
    return len(raw) if offset == len(text) else starts[offset]


def _utf16_len(text: str) -> int:
    return len(text) + sum(1 for ch in text if ord(ch) > 0xFFFF)


def _from_utf16(text: str, units: int) -> Optional[int]:
    count = 0
    for index, ch in enumerate(text):
        if count == units:
            return index
        count += 2 if ord(ch) > 0xFFFF else 1
    return len(text) if count == units else None


# ---------------------------------------------------------------------------
# XPointer
# ---------------------------------------------------------------------------

_XP = re.compile(r"((?:/(?:text\(\)|[A-Za-z_][\w-]*)(?:\[\d+\])?)+)(?:\.(\d+))?")
_XP_STEP = re.compile(r"/(text\(\)|[A-Za-z_][\w-]*)(?:\[(\d+)\])?")


def _pos_from_xpointer(book: _Book, xpointer: str):
    if not isinstance(xpointer, str) or len(xpointer) > MAX_POSITION_CHARS:
        return None
    match = _XP.fullmatch(xpointer)
    if not match:
        return None
    steps = [(m.group(1), int(m.group(2)) if m.group(2) else None) for m in _XP_STEP.finditer(match.group(1))]
    offset = int(match.group(2)) if match.group(2) is not None else None
    if (len(steps) < 3 or steps[0] not in (("body", None), ("body", 1))
            or steps[1][0] != "DocFragment" or steps[2] not in (("body", None), ("body", 1))):
        return None
    number = steps[1][1]
    if number is None:
        if book.fragment_total != 1:
            return None
        number = 1
    item = next((i for i in book.items if i.fragment == number), None)
    chapter = _chapter(book, item) if item else None
    if chapter is None:
        return None
    node, rest = chapter.body, steps[3:]
    for position, (name, index) in enumerate(rest):
        if index == 0:
            return None
        if name == "text()":
            texts = _crengine_texts(chapter, node)
            if position != len(rest) - 1 or offset is None or not texts or (index or 1) > len(texts):
                return None
            text = texts[(index or 1) - 1]
            raw_offset = _condensed_to_raw(text.value, offset)
            return None if raw_offset is None else (item, chapter, _Pos(node, text, raw_offset))
        same = [c for c in node if isinstance(c.tag, str) and _local(c) == name]
        if (index or 1) > len(same):
            return None
        node = same[(index or 1) - 1]
        if not _xhtml(node) and not (_local(node) == "svg" and position == len(rest) - 1):
            return None
    if offset not in (None, 0) or node is chapter.body:
        return None
    return item, chapter, _Pos(node, None, 0)


def _xpointer_string(book: _Book, item: _SpineItem, chapter: _Chapter, pos: _Pos) -> Optional[str]:
    parts, node = [], pos.element
    while node is not chapter.body:
        parent = node.getparent()
        if parent is None or (not _xhtml(node) and _local(node) != "svg"):
            return None
        same = [c for c in parent if isinstance(c.tag, str) and _local(c) == _local(node)]
        parts.append("/" + _local(node) + (f"[{same.index(node) + 1}]" if len(same) > 1 else ""))
        node = parent
    fragment = f"/DocFragment[{item.fragment}]" if book.fragment_total > 1 else "/DocFragment"
    head = "/body" + fragment + "/body" + "".join(reversed(parts))
    if pos.text is None:
        return head + ".0"
    texts = _crengine_texts(chapter, pos.element)
    if texts and pos.text not in texts:
        # foliate may report a position in a whitespace-only node crengine drops:
        # move to the start of the next text crengine keeps under the same parent.
        later = [t for t in texts if t.ordinal > pos.text.ordinal]
        pos = _Pos(pos.element, later[0], 0) if later and _is_ws(pos.text.value) else None
        if pos is None:
            return None
    if not texts:
        return None
    step = "/text()" + (f"[{texts.index(pos.text) + 1}]" if len(texts) > 1 else "")
    return f"{head}{step}.{_raw_to_condensed(pos.text.value, pos.offset)}"


# ---------------------------------------------------------------------------
# CFI (EPUB CFI spec, foliate-js flavour)
# ---------------------------------------------------------------------------

_CFI = re.compile(r"epubcfi\((.*)\)")
_CFI_STEP = re.compile(r"/(\d+)(?:\[(?:[^\]\^]|\^.)*\])?")
_CFI_OFFSET = re.compile(r":(\d+)(?:\[(?:[^\]\^]|\^.)*\])?$")


def _chunks(el):
    """foliate's indexChildNodes: element k at 2(k+1), the text before it at 2k+1."""
    chunks, current, index, ordinal = {}, [], 1, 0
    for child in _raw_children(el):
        if isinstance(child, str):
            current.append(_Text(el, ordinal, child))
            ordinal += 1
        elif isinstance(child.tag, str):
            chunks[index] = current
            chunks[index + 1] = child
            current, index = [], index + 2
    chunks[index] = current
    return chunks


def _split_cfi(cfi: str):
    """(spine path, start path) of a point or range CFI, start offset kept."""
    match = _CFI.fullmatch(cfi or "")
    if not match or len(cfi) > MAX_POSITION_CHARS:
        return None
    body = match.group(1)
    parent, start, _end = (body.split(",") + ["", ""])[:3] if "," in body else (body, "", "")
    path = parent + start
    if "!" not in path:
        return None
    spine, _, local = path.partition("!")
    return spine, local


def _steps(path: str):
    offset_match = _CFI_OFFSET.search(path)
    offset = int(offset_match.group(1)) if offset_match else None
    if offset_match:
        path = path[:offset_match.start()]
    steps = [int(m.group(1)) for m in _CFI_STEP.finditer(path)]
    if "".join(m.group(0) for m in _CFI_STEP.finditer(path)) != path:
        return None
    return steps, offset


def _xpointer_from_cfi(book: _Book, cfi: str) -> Optional[str]:
    found = _pos_from_cfi(book, cfi)
    return _xpointer_string(book, *found) if found else None


def _pos_from_cfi(book: _Book, cfi: str):
    """(spine item, chapter, _Pos) a web-reader CFI points at, or None."""
    split = _split_cfi(cfi)
    if split is None:
        return None
    spine, local = _steps(split[0]), _steps(split[1])
    if not spine or not local or spine[1] is not None or len(spine[0]) != 2 or spine[0][0] != book.spine_step:
        return None
    item_index = spine[0][1] // 2 - 1
    if spine[0][1] % 2 or not 0 <= item_index < len(book.items):
        return None
    item = book.items[item_index]
    chapter = _chapter(book, item)
    if chapter is None:
        return None
    steps, offset = local
    node = chapter.root
    for depth, step in enumerate(steps):
        target = _chunks(node).get(step)
        if target is None:
            return None
        if isinstance(target, list):  # a text chunk: must be the last step
            if depth != len(steps) - 1:
                return None
            pos = _text_pos(node, target, offset or 0)
            return (item, chapter, pos) if pos else None
        node = target
    if node is chapter.root or node is chapter.body:
        return None
    # An element position: crengine addresses an element's start as ".0", but a
    # text start is what both readers land on precisely, so prefer the first text.
    if node.text and not _is_ws(node.text):
        return item, chapter, _Pos(node, _Text(node, 0, node.text), 0)
    return item, chapter, _Pos(node, None, 0)


def _text_pos(parent, chunk, units) -> Optional[_Pos]:
    total = 0
    for text in chunk:
        length = _utf16_len(text.value)
        if total + length >= units:
            offset = _from_utf16(text.value, units - total)
            return _Pos(parent, text, offset) if offset is not None else None
        total += length
    return None


def _assertion(value) -> str:
    """An id assertion as foliate writes one; omitted when the id needs escaping."""
    return f"[{value}]" if value and re.fullmatch(r"[^\[\]\^,;()!/:\s]+", value) else ""


def _cfi_from_xpointer(book: _Book, xpointer: str) -> Optional[str]:
    found = _pos_from_xpointer(book, xpointer)
    if found is None:
        return None
    return _cfi_for_pos(book, *found)


def _cfi_for_pos(book: _Book, item: _SpineItem, chapter: _Chapter, pos: _Pos) -> Optional[str]:
    steps, node = [], pos.element
    while node is not chapter.root:
        parent = node.getparent()
        if parent is None:
            return None
        k = [c for c in parent if isinstance(c.tag, str)].index(node)
        steps.append(f"{2 * (k + 1)}{_assertion(node.get('id'))}")
        node = parent
    path = "".join(f"/{s}" for s in reversed(steps))
    spine = f"/{book.spine_step}/{2 * (item.index + 1)}{_assertion(item.itemref_id)}"
    if pos.text is None:
        return f"epubcfi({spine}!{path})"
    # find the chunk holding the text and the UTF-16 offset within the chunk
    texts_before, chunk_index, units = 0, 1, 0
    for child in _raw_children(pos.element):
        if isinstance(child, str):
            if texts_before == pos.text.ordinal:
                units += _utf16_len(child[:pos.offset])
                return f"epubcfi({spine}!{path}/{chunk_index}:{units})"
            units += _utf16_len(child)
            texts_before += 1
        elif isinstance(child.tag, str):
            chunk_index += 2
            units = 0
    return None


# ---------------------------------------------------------------------------
# Kobo (KEPUB span) positions
# ---------------------------------------------------------------------------

_KOBO_SPAN = re.compile(r"kobo\.\d+\.\d+")
_SKIP_TEXT = frozenset(("script", "style", "head"))
_SIGNATURE = 40  # non-space characters compared after the place


def _item_for_source(book: _Book, source: Optional[str]) -> Optional[_SpineItem]:
    """The spine item the Kobo names, matched on the zip path or its tail."""
    if not source or len(source) > MAX_POSITION_CHARS:
        return None
    wanted = posixpath.normpath(unquote(source.split("#", 1)[0]).lstrip("/"))
    exact = [i for i in book.items if i.member == wanted]
    if exact:
        return exact[0]
    tails = [i for i in book.items if i.member and (i.member.endswith("/" + wanted)
                                                     or wanted.endswith("/" + i.member))]
    return tails[0] if len(tails) == 1 else None


def _walk(el):
    """Text nodes under ``el`` in document order as (parent, ordinal, text), and the
    elements themselves as (element, None, None) when entered."""
    ordinal = 0
    for child in _raw_children(el):
        if isinstance(child, str):
            yield el, ordinal, child
            ordinal += 1
        elif isinstance(child.tag, str) and etree.QName(child).localname not in _SKIP_TEXT:
            yield child, None, None
            yield from _walk(child)


def _visible(text: str) -> str:
    return "".join(ch for ch in text if not ch.isspace())


_SPLIT_PART = re.compile(r"^(?P<stem>.+)_split_(?P<n>\d+)(?P<ext>\.[^./]+)$")


def _unsplit(member: Optional[str]) -> Optional[str]:
    """The EPUB chapter a KEPUB part such as ``ch_split_002.html`` was cut from."""
    match = _SPLIT_PART.match(member or "")
    return match.group("stem") + match.group("ext") if match else None


def _kepub_parts(kepub_path, member: str):
    """[(zip member, <body>)] of an EPUB chapter in the KEPUB, in reading order.

    Calibre's KEPUB output cuts a long chapter into ``<name>_split_NNN<ext>``
    files; kepubify keeps it whole. Empty when the chapter is not in the KEPUB."""
    if not kepub_path or not member:
        return []
    root_ext = posixpath.splitext(member)
    try:
        with zipfile.ZipFile(os.fspath(kepub_path)) as archive:
            names = archive.namelist()
            if member in names:
                wanted = [member]
            else:
                found = []
                for name in names:
                    match = _SPLIT_PART.match(name)
                    if match and match.group("stem") == root_ext[0] and match.group("ext") == root_ext[1]:
                        found.append((int(match.group("n")), name))
                wanted = [name for _n, name in sorted(found)]
            parts = []
            for name in wanted:
                if archive.getinfo(name).file_size > MAX_CHAPTER_BYTES:
                    return []
                raw = archive.read(name)
                root = _xml(_numeric_entities(raw.decode("utf-8-sig")).encode("utf-8"))
                body = root.find(f"{{{_XHTML_NS}}}body")
                if body is None:
                    return []
                parts.append((name, body))
            return parts
    except (OSError, KeyError, zipfile.BadZipFile, TypeError, etree.XMLSyntaxError, UnicodeDecodeError, ValueError):
        return []


def _kepub_span_place(kepub_path, member: str, span: str, part: Optional[str] = None):
    """(non-space characters before the span, the next characters) in the KEPUB chapter.

    The count runs from the start of the whole chapter. ``part`` is the KEPUB file
    the Kobo named, when the chapter was split: span ids restart in every part."""
    if not _KOBO_SPAN.fullmatch(span or ""):
        return None
    before, found, after = 0, False, []
    for name, body in _kepub_parts(kepub_path, member):
        for node, ordinal, text in _walk(body):
            if ordinal is None:
                if not found and node.get("id") == span and (part is None or name == part):
                    found = True
                continue
            visible = _visible(text)
            if found:
                after.append(visible)
                if sum(map(len, after)) >= _SIGNATURE:
                    return before, "".join(after)[:_SIGNATURE]
            else:
                before += len(visible)
    if not found:
        return None
    return before, "".join(after)[:_SIGNATURE]


def _place_in_chapter(chapter: _Chapter, count: int, snap: bool):
    """The _Pos ``count`` non-space characters into the chapter, and the text from there.

    ``snap`` moves to the start of that text node (a paragraph start, for a
    position that is only approximate)."""
    seen, found, after = 0, None, []
    for parent, ordinal, text in _walk(chapter.body):
        if ordinal is None:
            continue
        visible = _visible(text)
        if found is None and seen + len(visible) > count:
            need, offset = count - seen, None
            for index, ch in enumerate(text):
                if ch.isspace():
                    continue
                if need == 0:
                    offset = index
                    break
                need -= 1
            if offset is None:
                return None
            found = _Pos(parent, _Text(parent, ordinal, text), 0 if snap else offset)
            after.append(_visible(text[offset:]))
        elif found is not None:
            after.append(visible)
        else:
            seen += len(visible)
        if found is not None and sum(map(len, after)) >= _SIGNATURE:
            break
    if found is None:
        return None
    return found, "".join(after)[:_SIGNATURE]


def _chapter_visible_length(chapter: _Chapter) -> int:
    return sum(len(_visible(text)) for _p, ordinal, text in _walk(chapter.body) if ordinal is not None)


def _kobo_position(book: _Book, kepub_path, source, span, chapter_percent):
    item, part = _item_for_source(book, source), None
    if item is None and _unsplit(source):
        # A part of a chapter Calibre's KEPUB output split: the EPUB has it whole.
        item, part = _item_for_source(book, _unsplit(source)), source.split("#", 1)[0].lstrip("/")
    chapter = _chapter(book, item) if item else None
    if chapter is None:
        return None
    place, exact = None, False
    if part is not None:
        part = next((name for name, _b in _kepub_parts(kepub_path, item.member)
                     if name == part or name.endswith("/" + part) or part.endswith("/" + name)), None)
        chapter_percent = None  # it measures the part, not the chapter
        if part is None:
            return None
    kepub = _kepub_span_place(kepub_path, item.member, span, part) if span else None
    if kepub is not None:
        count, signature = kepub
        found = _place_in_chapter(chapter, count, snap=False)
        if found is not None and signature and found[1] == signature:
            place, exact = found[0], True
        else:
            log.debug("positions: Kobo span %s in %s does not match the EPUB text", span, item.member)
    if place is None and chapter_percent is not None:
        try:
            fraction = min(max(float(chapter_percent), 0.0), 100.0) / 100.0
        except (TypeError, ValueError):
            fraction = None
        total = _chapter_visible_length(chapter) if fraction is not None else 0
        if total:
            found = _place_in_chapter(chapter, min(int(total * fraction), total - 1), snap=True)
            place = found[0] if found else None
    if place is None:
        return None
    xpointer = _xpointer_string(book, item, chapter, place)
    cfi = _cfi_for_pos(book, item, chapter, place)
    if xpointer is None and cfi is None:
        return None
    return {"xpointer": xpointer, "cfi": cfi, "exact": exact}


def _kepub_char_count(parts, span: str, char: int, part: Optional[str]) -> Optional[int]:
    """Non-space characters in the KEPUB chapter before ``char`` characters into ``span``."""
    if not _KOBO_SPAN.fullmatch(span or ""):
        return None
    before, remaining = 0, None
    for name, body in parts:
        for node, ordinal, text in _walk(body):
            if ordinal is None:
                if remaining is None and node.get("id") == span and (part is None or name == part):
                    remaining = char
                    if remaining == 0:
                        return before
                continue
            if remaining is None:
                before += len(_visible(text))
                continue
            taken = text[:remaining]
            before += len(_visible(taken))
            remaining -= len(taken)
            if remaining <= 0:
                return before
    return before if remaining is not None else None


def _chapter_visible_text(body) -> str:
    return "".join(_visible(text) for _p, ordinal, text in _walk(body) if ordinal is not None)


def _kobo_range(book: _Book, kepub_path, source, start_span, start_char, end_span, end_char, text):
    try:
        start_char, end_char = int(start_char), int(end_char)
    except (TypeError, ValueError):
        return None
    if start_char < 0 or end_char < 0:
        return None
    item, part = _item_for_source(book, source), None
    if item is None and _unsplit(source):
        item, part = _item_for_source(book, _unsplit(source)), source.split("#", 1)[0].lstrip("/")
    chapter = _chapter(book, item) if item else None
    parts = _kepub_parts(kepub_path, item.member) if chapter is not None else []
    if not parts:
        return None
    if part is not None:
        part = next((name for name, _b in parts
                     if name == part or name.endswith("/" + part) or part.endswith("/" + name)), None)
        if part is None:
            return None
    start = _kepub_char_count(parts, _kobo_span_id(start_span), start_char, part)
    end = _kepub_char_count(parts, _kobo_span_id(end_span), end_char, part)
    if start is None or end is None or end <= start:
        return None
    words = _chapter_visible_text(chapter.body)[start:end]
    kepub_words = "".join(_chapter_visible_text(body) for _n, body in parts)[start:end]
    if len(words) != end - start or words != kepub_words:
        log.debug("positions: Kobo highlight in %s does not match the EPUB text", item.member)
        return None
    if text and _visible(text) != words:
        log.debug("positions: Kobo highlight text differs from the book in %s", item.member)
        return None
    first = _place_in_chapter(chapter, start, snap=False)
    last = _place_in_chapter(chapter, end - 1, snap=False)
    if first is None or last is None:
        return None
    # KOReader's pos1 is just after the last character.
    after = _Pos(last[0].element, last[0].text, last[0].offset + 1)
    pos0 = _xpointer_string(book, item, chapter, first[0])
    pos1 = _xpointer_string(book, item, chapter, after)
    if not pos0 or not pos1:
        return None
    start_cfi, end_cfi = _cfi_for_pos(book, item, chapter, first[0]), _cfi_for_pos(book, item, chapter, after)
    cfi = _join_range(start_cfi, end_cfi) if start_cfi and end_cfi else None
    return {"pos0": pos0, "pos1": pos1, "cfi": cfi}


def _kobo_span_id(path: Optional[str]) -> Optional[str]:
    """``kobo.12.3`` from a Kobo annotation path such as ``span#kobo\\.12\\.3``."""
    if not isinstance(path, str):
        return None
    return path.rsplit("#", 1)[-1].replace("\\", "") or None


def _visible_before(chapter: _Chapter, pos: _Pos) -> Optional[int]:
    """Non-space characters in the chapter before ``pos``."""
    count = 0
    for node, ordinal, text in _walk(chapter.body):
        if ordinal is None:
            if pos.text is None and node is pos.element:
                return count
            continue
        if pos.text is not None and node is pos.text.parent and ordinal == pos.text.ordinal:
            return count + len(_visible(text[:pos.offset]))
        count += len(_visible(text))
    return None


def _kobo_from_cfi(book: _Book, kepub_path, cfi):
    found = _pos_from_cfi(book, cfi)
    if found is None:
        return None
    item, chapter, pos = found
    target = _visible_before(chapter, pos)
    parts = _kepub_parts(kepub_path, item.member)
    if target is None or not parts:
        return None
    epub_text = "".join(_visible(text) for _p, ordinal, text in _walk(chapter.body) if ordinal is not None)
    best, count, kepub_text, lengths = None, 0, [], {}
    for name, body in parts:
        part_start = count
        for node, ordinal, text in _walk(body):
            if ordinal is None:
                node_id = node.get("id") or ""
                if count <= target and _KOBO_SPAN.fullmatch(node_id):
                    best = (name, node_id, part_start, count)
                continue
            visible = _visible(text)
            kepub_text.append(visible)
            count += len(visible)
        lengths[name] = count - part_start
    kepub_text = "".join(kepub_text)
    if best is None or kepub_text[target:target + _SIGNATURE] != epub_text[target:target + _SIGNATURE]:
        log.debug("positions: no KEPUB span for %s in %s", cfi, item.member)
        return None
    name, span, part_start, span_at = best
    part_length = lengths[name]
    return {"source": name, "span": span,
            "chapter_percent": round(100.0 * (span_at - part_start) / part_length, 2) if part_length else 0.0}


def _kobo_span_of_range(book: _Book, kepub_path, ends, pos0, pos1):
    if ends:
        first, last = (_pos_from_cfi(book, end) for end in ends)
    elif pos0 and pos1:
        first, last = _pos_from_xpointer(book, pos0), _pos_from_xpointer(book, pos1)
    else:
        return None
    if first is None or last is None or first[0].member != last[0].member:
        return None
    item, chapter, _pos = first
    start, end = _visible_before(chapter, first[2]), _visible_before(chapter, last[2])
    if start is None or end is None or end <= start:
        return None
    parts = _kepub_parts(kepub_path, item.member)
    if "".join(_chapter_visible_text(body) for _n, body in parts)[start:end] \
            != _chapter_visible_text(chapter.body)[start:end]:
        log.debug("positions: a highlight in %s does not match the KEPUB text", item.member)
        return None
    a, b = _kepub_char_at(parts, start), _kepub_char_at(parts, end - 1)
    if a is None or b is None or a[0] != b[0]:
        return None
    name, start_span, start_char, progress = a
    return {"chapterFilename": _name_in_manifest(kepub_path, name), "chapterProgress": progress,
            "startPath": _kobo_span_path(start_span), "startChar": start_char,
            "endPath": _kobo_span_path(b[1]), "endChar": b[2] + 1}


def _kepub_char_at(parts, count: int):
    """(file, span id, character of the span's text, fraction of the file) of the non-space
    character with ``count`` others before it in the chapter. None when no span holds it."""
    seen = 0
    for name, body in parts:
        length = len(_chapter_visible_text(body))
        if seen + length <= count:
            seen += length
            continue
        part_start, span, span_el, before = seen, None, None, 0
        for node, ordinal, text in _walk(body):
            if ordinal is None:
                if _KOBO_SPAN.fullmatch(node.get("id") or ""):
                    span, span_el, before = node.get("id"), node, 0
                continue
            visible = len(_visible(text))
            if seen + visible > count:
                if span_el is None or (node is not span_el and span_el not in node.iterancestors()):
                    return None
                places = [index for index, ch in enumerate(text) if not ch.isspace()]
                return name, span, before + places[count - seen], round((count - part_start) / length, 6)
            seen += visible
            before += len(text)
    return None


def _kobo_span_path(span: str) -> str:
    """``span#kobo\\.12\\.3``, as the Kobo writes it, from ``kobo.12.3``."""
    return "span#" + span.replace(".", "\\.")


def _name_in_manifest(kepub_path, member: str) -> str:
    """How the Kobo names a file of the KEPUB: the OPF's folder and the manifest's href as it
    is written there, such as ``OEBPS/../OEBPS/ch1.xhtml`` or ``OEBPS/part%20two.xhtml``."""
    with zipfile.ZipFile(os.fspath(kepub_path)) as archive:
        rootfile = _xml(archive.read("META-INF/container.xml")).find(f".//{{{_CONTAINER_NS}}}rootfile")
        opf_path = rootfile.get("full-path")
        package = _xml(archive.read(opf_path))
    folder = posixpath.dirname(opf_path)
    for item in package.iterfind(f"{{{_OPF_NS}}}manifest/{{{_OPF_NS}}}item"):
        name = posixpath.join(folder, item.get("href") or "")
        if posixpath.normpath(unquote(name)) == member:
            return name
    return member
