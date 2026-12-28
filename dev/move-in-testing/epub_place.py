# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A place in a real EPUB, worked out without CWA's own code."""
import posixpath, urllib.parse, zipfile
import xml.etree.ElementTree as ET


def place(path, share, length=40):
    """The first long paragraph about this far into the book: {cfi, range, text, start, end}, the
    last two as KOReader names them. None if the book has none that can be read."""
    with zipfile.ZipFile(path) as z:
        opf = ET.fromstring(z.read('META-INF/container.xml')).find('.//{*}rootfile').get('full-path')
        tree = ET.fromstring(z.read(opf)); at = [e.tag.rpartition('}')[2] for e in tree if isinstance(e.tag, str)].index('spine')
        refs = tree.find('{*}spine').findall('{*}itemref')
        href = {i.get('id'): i.get('href') for i in tree.iter('{http://www.idpf.org/2007/opf}item')}
        for i in range(int(len(refs) * share), len(refs)):
            name = posixpath.normpath(posixpath.join(posixpath.dirname(opf), urllib.parse.unquote(href[refs[i].get('idref')])))
            root = ET.fromstring(z.read(name)); body = root.find('{*}body')
            if body is None: continue
            tags = [e for e in root if isinstance(e.tag, str)]
            found = _walk(body, '/%d' % (2 * tags.index(body) + 2), '/body', length)
            if not found: continue
            cfi, pointer, text = found; base = '/%d/%d' % (2 * at + 2, 2 * i + 2)
            pointer = f'/body/DocFragment[{i + 1}]{pointer}/text().'
            return {'cfi': f'epubcfi({base}!{cfi}/1:0)', 'range': f'epubcfi({base}!{cfi},/1:0,/1:{length})', 'text': text[:length],
                    'start': pointer + '0', 'end': pointer + str(length)}


def _walk(parent, cfi, pointer, length):
    children = [e for e in parent if isinstance(e.tag, str)]
    for n, e in enumerate(children):
        same = [x for x in children if x.tag == e.tag]; tag = e.tag.rpartition('}')[2]
        here = f'{cfi}/{2 * n + 2}', f'{pointer}/{tag}' + (f'[{same.index(e) + 1}]' if len(same) > 1 else '')
        text = e.text or ''
        # One text node with single spaces only, so that every reader counts the same characters.
        if tag == 'p' and not len(e) and len(text) > length + 5 and ' '.join(text[:length + 1].split()) == text[:length + 1].strip() and text[0].strip():
            return here[0], here[1], text
        found = _walk(e, *here, length)
        if found: return found
