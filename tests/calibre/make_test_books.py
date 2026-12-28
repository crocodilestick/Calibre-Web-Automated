# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes the small test corpus used by tests/calibre/calibre_ops.sh (stdlib only).

Usage: python3 make_test_books.py <out dir>
"""
import zipfile, os, sys, struct, zlib
out=sys.argv[1]; os.makedirs(out,exist_ok=True)
def png(w,h,rgb):
    raw=b''.join(b'\x00'+bytes(rgb)*w for _ in range(h))
    def ch(t,d): return struct.pack('>I',len(d))+t+d+struct.pack('>I',zlib.crc32(t+d)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+ch(b'IHDR',struct.pack('>IIBBBBB',w,h,8,2,0,0,0))+ch(b'IDAT',zlib.compress(raw))+ch(b'IEND',b'')
def epub(path,title,author,cover):
    z=zipfile.ZipFile(path,'w'); z.writestr('mimetype','application/epub+zip',compress_type=zipfile.ZIP_STORED)
    z.writestr('META-INF/container.xml','<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    man='<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
    meta=''
    if cover:
        man+='<item id="cover" href="cover.png" media-type="image/png" properties="cover-image"/>'; meta='<meta name="cover" content="cover"/>'
        z.writestr('OEBPS/cover.png',png(300,450,(180,40,40)))
    z.writestr('OEBPS/content.opf',f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf"><dc:title>{title}</dc:title><dc:creator opf:role="aut">{author}</dc:creator><dc:language>en</dc:language><dc:identifier id="id">urn:isbn:9780000000{sum(map(ord, title)) % 1000:03d}</dc:identifier><dc:subject>Test</dc:subject>{meta}</metadata><manifest>{man}</manifest><spine toc="ncx"><itemref idref="c1"/></spine></package>')
    z.writestr('OEBPS/toc.ncx','<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/><docTitle><text>T</text></docTitle><navMap><navPoint id="n1" playOrder="1"><navLabel><text>Ch 1</text></navLabel><content src="c1.xhtml"/></navPoint></navMap></ncx>')
    body=''.join(f'<p>Paragraph {i} of {title}. Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor.</p>' for i in range(200))
    z.writestr('OEBPS/c1.xhtml',f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>{title}</title></head><body><h1>Chapter 1</h1>{body}</body></html>')
    z.close()
epub(f'{out}/with_cover.epub','Covered Book','Ada Writer',True)
epub(f'{out}/no_cover.epub','Bare Book','Bob Author',False)
z=zipfile.ZipFile(f'{out}/comic.cbz','w')
for i in range(3): z.writestr(f'p{i:02d}.png',png(600,900,(30*i,90,160)))
z.close()
open(f'{out}/plain.txt','w').write('Plain Title\n\n'+'\n\n'.join('Line %d of plain text.'%i for i in range(300)))
open(f'{out}/page.html','w').write('<html><head><title>Html Book</title></head><body>'+''.join('<p>para %d</p>'%i for i in range(100))+'</body></html>')
open(f'{out}/cover.png','wb').write(png(400,600,(20,120,60)))
