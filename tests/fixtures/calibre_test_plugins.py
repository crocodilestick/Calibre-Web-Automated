# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Harmless Calibre file-type plugins and synthetic books for ingest tests.

Nothing here touches DRM. The plugins only stand in for the *shape* of
real ones so the ingest pipeline can be exercised end to end:

* ``CWA Test Probe`` (epub): records each call in
  ``<calibre config dir>/cwa-test-probe.log`` and returns the book untouched.
* ``CWA Test Fake ACSM`` (acsm): turns a synthetic ``.acsm`` made by
  :func:`write_fake_acsm` into a tiny EPUB, the way an ACSM fulfilment plugin
  would. A ``locked`` ``.acsm`` yields an EPUB carrying an Adobe-style
  ``META-INF/rights.xml`` and ``encryption.xml``, which mimics what a reader
  gets when fulfilment works but DRM removal does not. The "encrypted" file is
  plain text: it is a marker, not encryption.

Run as a script to write the plugin zips and sample books to a directory::

    python tests/fixtures/calibre_test_plugins.py OUTDIR
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

PROBE_PLUGIN_NAME = "CWA Test Probe"
FAKE_ACSM_PLUGIN_NAME = "CWA Test Fake ACSM"
FAKE_ACSM_MARKER = "CWA-FAKE-ACSM"

# Shared by the plugin source below and by the test helpers in this module.
_EPUB_WRITER = r'''
import zipfile


def write_epub(path, title, locked=False):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>'
            '</rootfiles></container>')
        z.writestr("content.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
            'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:identifier id="id">cwa-test-' + title.replace(" ", "-") + '</dc:identifier>'
            '<dc:title>' + title + '</dc:title><dc:creator>CWA Test Suite</dc:creator>'
            '<dc:language>en</dc:language></metadata><manifest>'
            '<item id="c" href="c.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
            '</manifest><spine toc="ncx"><itemref idref="c"/></spine></package>')
        z.writestr("toc.ncx",
            '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            '<head/><docTitle><text>' + title + '</text></docTitle><navMap><navPoint id="n" playOrder="1">'
            '<navLabel><text>Start</text></navLabel><content src="c.xhtml"/></navPoint></navMap></ncx>')
        z.writestr("c.xhtml",
            '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>'
            + title + '</title></head><body><p>Synthetic test book.</p></body></html>')
        if locked:
            z.writestr("META-INF/rights.xml",
                '<?xml version="1.0"?><adept:rights xmlns:adept="http://ns.adobe.com/adept">'
                '<adept:licenseToken><adept:fulfillment>cwa-test</adept:fulfillment>'
                '</adept:licenseToken></adept:rights>')
            z.writestr("META-INF/encryption.xml",
                '<?xml version="1.0"?><encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" '
                'xmlns:enc="http://www.w3.org/2001/04/xmlenc#"><enc:EncryptedData>'
                '<enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
                '<enc:CipherData><enc:CipherReference URI="c.xhtml"/></enc:CipherData>'
                '</enc:EncryptedData></encryption>')
'''

_PROBE_SOURCE = '''
import os
from calibre.customize import FileTypePlugin


class CWATestProbe(FileTypePlugin):
    name = %(name)r
    description = "Test only: records that Calibre called it, changes nothing."
    supported_platforms = ["linux", "osx", "windows"]
    author = "CWA test suite"
    version = (1, 0, 0)
    minimum_calibre_version = (5, 0, 0)
    file_types = {"epub"}
    on_import = True
    on_preprocess = True

    def run(self, path_to_ebook):
        from calibre.constants import config_dir
        with open(os.path.join(config_dir, "cwa-test-probe.log"), "a") as log:
            log.write("called %%s\\n" %% os.path.basename(path_to_ebook))
        return path_to_ebook
''' % {"name": PROBE_PLUGIN_NAME}

_FAKE_ACSM_SOURCE = _EPUB_WRITER + '''
from calibre.customize import FileTypePlugin


class CWATestFakeAcsm(FileTypePlugin):
    name = %(name)r
    description = "Test only: turns a synthetic .acsm into a tiny EPUB. No DRM code."
    supported_platforms = ["linux", "osx", "windows"]
    author = "CWA test suite"
    version = (1, 0, 0)
    minimum_calibre_version = (5, 0, 0)
    file_types = {"acsm"}
    on_import = True
    on_preprocess = True

    def run(self, path_to_ebook):
        with open(path_to_ebook, "rb") as f:
            data = f.read().decode("utf-8", "replace")
        if %(marker)r not in data:
            return path_to_ebook
        title = data.split("<title>", 1)[-1].split("</title>", 1)[0] or "Fake ACSM Book"
        out = self.temporary_file(".epub")
        out.close()
        write_epub(out.name, title, locked="LOCKED" in data)
        return out.name
''' % {"name": FAKE_ACSM_PLUGIN_NAME, "marker": FAKE_ACSM_MARKER}

_ns: dict = {}
exec(_EPUB_WRITER, _ns)
write_epub = _ns["write_epub"]


def build_plugin_zip(dest: Path, source: str) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w") as z:
        z.writestr("__init__.py", source)
    return dest


def build_probe_plugin(dest_dir: Path) -> Path:
    return build_plugin_zip(Path(dest_dir) / "CWA Test Probe.zip", _PROBE_SOURCE)


def build_fake_acsm_plugin(dest_dir: Path) -> Path:
    return build_plugin_zip(Path(dest_dir) / "CWA Test Fake ACSM.zip", _FAKE_ACSM_SOURCE)


def write_fake_acsm(path: Path, title: str, locked: bool = False) -> Path:
    """A synthetic stand-in for an Adobe .acsm. It contains no real token."""
    state = "LOCKED" if locked else "OPEN"
    Path(path).write_text(
        '<?xml version="1.0"?>\n'
        f'<fulfillmentToken xmlns="http://ns.adobe.com/adept"><!-- {FAKE_ACSM_MARKER} {state} -->'
        f'<resourceItemInfo><metadata><title>{title}</title></metadata></resourceItemInfo>'
        '</fulfillmentToken>\n',
        encoding="utf-8",
    )
    return Path(path)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    out = Path(argv[1])
    (out / "plugins").mkdir(parents=True, exist_ok=True)
    (out / "books").mkdir(parents=True, exist_ok=True)
    print(build_probe_plugin(out / "plugins"))
    print(build_fake_acsm_plugin(out / "plugins"))
    write_epub(str(out / "books" / "Plugin Probe Book.epub"), "Plugin Probe Book")
    print(write_fake_acsm(out / "books" / "Fake Loan.acsm", "Fake Loan Book"))
    print(write_fake_acsm(out / "books" / "Fake Locked Loan.acsm", "Fake Locked Loan", locked=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
