# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import posixpath
import re
import zipfile
from xml.dom import minidom
import argparse
from pathlib import Path
import sys
import sqlite3
import subprocess

import logging
import tempfile
import traceback
from datetime import datetime
import json
import shutil
from typing import Optional, Tuple
from urllib.parse import unquote

from cwa_db import CWA_DB
from cwa_paths import paths
import cwa_lock
import ingest_files

try:
    from charset_normalizer import from_bytes as _charset_from_bytes
except Exception:
    _charset_from_bytes = None

try:
    import chardet
except Exception:
    chardet = None

### Code adapted from https://github.com/innocenat/kindle-epub-fix
### Translated from Javascript to Python & modified by crocodilestick

# Compile regex pattern once at module level for performance
LANGUAGE_TAG_PATTERN = re.compile(r'^[a-z]{2,3}(-[a-z]{2,4})?$', re.IGNORECASE)
# Bytes that were not valid UTF-8, as Python's surrogateescape handler keeps them
_SURROGATE_ESCAPE_RE = re.compile('[\udc80-\udcff]+')

# ISO 639-2 defines two 3-letter sets: bibliographic (B) and terminological (T). calibre's
# canonicalize_lang() only accepts the T codes and silently discards the B variants, which leaves
# imported books with a B-coded language invisible in the library (#1495). Map B -> T.
ISO_639_2B_TO_T = {
    'alb': 'sqi', 'arm': 'hye', 'baq': 'eus', 'bur': 'mya', 'chi': 'zho',
    'cze': 'ces', 'dut': 'nld', 'fre': 'fra', 'geo': 'kat', 'ger': 'deu',
    'gre': 'ell', 'ice': 'isl', 'mac': 'mkd', 'mao': 'mri', 'may': 'msa',
    'per': 'fas', 'rum': 'ron', 'slo': 'slk', 'tib': 'bod', 'wel': 'cym',
}

### Global Variables
change_logs_dir = paths.metadata_change_logs_dir()
metadata_temp_dir = paths.metadata_temp_dir()
# Log file path
epub_fixer_log_file = paths.config_path("epub-fixer.log")

### LOGGING
# Define the logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)  # Set the logging level
# Create a FileHandler if possible, otherwise use StreamHandler
try:
    # Append: ingest, convert-library and the job worker import this module to fix one
    # file each, often at the same time. Only a run from the command line (a manual
    # single file or --all) starts the log afresh, in main().
    file_handler = logging.FileHandler(epub_fixer_log_file, mode='a', encoding='utf-8')
    # Create a Formatter and set it for the handler
    LOG_FORMAT = '%(message)s'
    formatter = logging.Formatter(LOG_FORMAT)
    file_handler.setFormatter(formatter)
    # Add the handler to the logger
    logger.addHandler(file_handler)
except FileNotFoundError:
    # Fallback for test environments where /config might not exist
    stream_handler = logging.StreamHandler()
    LOG_FORMAT = '%(message)s'
    formatter = logging.Formatter(LOG_FORMAT)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

# Kill trigger path
KILL_TRIGGER_PATH = os.path.join(tempfile.gettempdir(), ".kill_epub_fixer_trigger")


def print_and_log(string, log=True) -> None:
    """ Ensures the provided string is passed to STDOUT AND stored in the run's log file """
    if log:
        logger.info(string.replace("[cwa-kindle-epub-fixer] ", ""))
    print(string)


def exit_if_cancelled() -> None:
    if os.path.exists(KILL_TRIGGER_PATH):
        print_and_log(f"CWA EPUB FIXER PROCESS TERMINATED BY USER AT {datetime.now()}")
        try:
            os.remove(KILL_TRIGGER_PATH)
        except FileNotFoundError:
            ...
        sys.exit(0)

### LOCK
# Only one command-line run (manual single file or --all over the library) at a time;
# a second one exits with code 2. Importing the module takes no lock: ingest,
# convert-library and the job worker each fix their own staged copy, so they never touch
# the same file, and a lock at import made each of them give up whenever any other
# fixer was running ("CANCELLING... already running"). The kernel drops the lock when
# its holder dies, so a run that was killed never blocks the next one.
RUN_LOCK = "kindle_epub_fixer"


def _start_cli_run() -> None:
    if not cwa_lock.acquire(RUN_LOCK):
        print_and_log("[cwa-kindle-epub-fixer] CANCELLING... kindle-epub-fixer was initiated but is already running")
        logger.info(f"\nCWA Kindle EPUB Fixer Service - Run Ended: {datetime.now()}")
        sys.exit(2)
    _restart_log()


def _restart_log() -> None:
    """A command-line run gets a log of its own (the UI shows the last run's log)."""
    for handler in logger.handlers:
        if isinstance(handler, logging.FileHandler):
            try:
                handler.acquire()
                handler.stream.seek(0)
                handler.stream.truncate()
            except Exception:
                pass
            finally:
                handler.release()


def _same_charset(a: str, b: str) -> bool:
    norm = lambda c: c.strip().lower().replace("_", "-").replace("utf8", "utf-8")
    return norm(a) == norm(b)


class EPUBFixer:
    def __init__(self, manually_triggered:bool=False, current_position:str=None, db=None,
                 quiet:bool=False, keep_unchanged:bool=False):
        self.manually_triggered = manually_triggered
        # quiet: only the per-book summary line, not the dozen step lines (batched ingest
        # logs thousands of books). keep_unchanged: when nothing needed fixing, write no
        # output and no backup; the caller keeps using the original file.
        self.quiet = quiet
        self.keep_unchanged = keep_unchanged
        self.current_position = current_position # string in the form of "n/n"

        # A caller fixing many books (batched ingest) passes one CWA_DB: opening one
        # runs the schema and settings checks, a few dozen commits each time.
        self.db = db if db is not None else CWA_DB()
        self.cwa_settings = self.db.cwa_settings

        self.fixed_problems = []
        self.files = {}
        self.binary_files = {}
        self.entries = []
        self.file_original_bytes = {}
        self.file_encodings = {}
        self.file_encoding_sources = {}
        self.file_target_encodings = {}
        self.file_decode_confidence = {}
        self.decode_warnings = []

        self.encoding_confidence_threshold = 0.7

    def _normalize_encoding_name(self, encoding: Optional[str]) -> Optional[str]:
        if not encoding:
            return None
        return encoding.strip().lower().replace('_', '-').replace(' ', '')

    def _sniff_bom(self, data: bytes) -> Optional[str]:
        if data.startswith(b'\xff\xfe\x00\x00'):
            return 'utf-32-le'
        if data.startswith(b'\x00\x00\xfe\xff'):
            return 'utf-32-be'
        if data.startswith(b'\xef\xbb\xbf'):
            return 'utf-8-sig'
        if data.startswith(b'\xff\xfe'):
            return 'utf-16-le'
        if data.startswith(b'\xfe\xff'):
            return 'utf-16-be'
        return None

    @staticmethod
    def _sniff_utf16_without_bom(data: bytes) -> Optional[str]:
        """UTF-16 without a BOM, told apart by its NUL bytes (XML 1.0 appendix F).

        A markup file starts with '<' (maybe after whitespace), which UTF-16
        stores as 3C 00 or 00 3C. Those bytes also pass as valid UTF-8, so
        without this check the chapter would be read as UTF-8 full of NULs.
        """
        head = data[:64]
        for i in range(0, len(head) - 3, 2):
            lo, hi = head[i], head[i + 1]
            if hi == 0 and lo in (0x20, 0x09, 0x0a, 0x0d):
                continue
            if lo == 0 and hi in (0x20, 0x09, 0x0a, 0x0d):
                continue
            if lo == 0x3c and hi == 0 and head[i + 2] != 0 and head[i + 3] == 0:
                return 'utf-16-le'
            if lo == 0 and hi == 0x3c and head[i + 2] == 0 and head[i + 3] != 0:
                return 'utf-16-be'
            return None
        return None

    def _extract_xml_declared_encoding(self, data: bytes) -> Optional[str]:
        try:
            head = data[:1024].decode('ascii', errors='ignore')
        except Exception:
            return None
        match = re.search(r'<\?xml[^>]*encoding=["\']([^"\']+)["\']', head, re.IGNORECASE)
        if match:
            return match.group(1)
        return None

    def _extract_html_meta_charset(self, data: bytes) -> Optional[str]:
        try:
            head = data[:2048].decode('ascii', errors='ignore')
        except Exception:
            return None
        match = re.search(r'<meta[^>]+charset=["\']?([^"\'>\s]+)', head, re.IGNORECASE)
        if match:
            return match.group(1)
        match = re.search(r'charset=([^"\'>\s;]+)', head, re.IGNORECASE)
        if match:
            return match.group(1)
        return None

    def _detect_encoding(self, data: bytes, filename: str) -> Tuple[Optional[str], float, str]:
        bom = self._sniff_bom(data)
        if bom:
            return bom, 1.0, 'bom'

        utf16 = self._sniff_utf16_without_bom(data)
        if utf16:
            return utf16, 1.0, 'utf16_sniff'

        xml_decl = self._extract_xml_declared_encoding(data)
        if xml_decl:
            return xml_decl, 1.0, 'xml_decl'

        html_meta = self._extract_html_meta_charset(data)
        if html_meta:
            return html_meta, 0.95, 'html_meta'

        # No BOM or declaration: XML defaults to UTF-8, and bytes that decode
        # as strict UTF-8 are UTF-8. Guessing here can mislabel UTF-8 text
        # with few non-ASCII characters as a single-byte code page.
        try:
            data.decode('utf-8', errors='strict')
            return 'utf-8', 1.0, 'utf8_valid'
        except UnicodeDecodeError:
            pass

        if _charset_from_bytes is not None:
            try:
                matches = _charset_from_bytes(data)
                best = matches.best()
                if best and best.encoding and best.encoding != 'cp1252':
                    # Short Western text often scores the same in several code pages
                    # (cp1250, cp1252, cp1257); on a tie Windows-1252 is far the likeliest,
                    # and picking cp1250 turns "naïve" into "naďve".
                    for match in matches:
                        if (match.encoding == 'cp1252' and match.chaos <= best.chaos
                                and match.coherence >= best.coherence):
                            best = match
                            break
                if best and best.encoding:
                    # CharsetMatch has no confidence attribute; chaos is the
                    # share of the text that looks like mojibake (0.0 to 1.0).
                    return best.encoding, max(0.0, 1.0 - float(best.chaos or 0.0)), 'charset_normalizer'
            except Exception:
                pass

        if chardet is not None:
            try:
                result = chardet.detect(data)
                if result and result.get('encoding'):
                    return result.get('encoding'), float(result.get('confidence') or 0.0), 'chardet'
            except Exception:
                pass

        return None, 0.0, 'unknown'

    @staticmethod
    def _decode_utf8_with_cp1252_repair(data: bytes) -> Tuple[Optional[str], int]:
        """Decode bytes that should be UTF-8 but carry Windows-1252 bytes.

        Every byte that is not part of a valid UTF-8 sequence is read as
        Windows-1252 instead, so a chapter saved in Windows-1252 (or a UTF-8
        chapter with some Windows-1252 text pasted in) keeps its accents and
        curly quotes. Send to Kindle shows those bytes as U+FFFD otherwise.
        Returns (None, 0) when the stray bytes do not look like Windows-1252:
        a byte Windows-1252 leaves undefined, or long runs of high bytes, which
        is how whole words in Cyrillic, Greek or CJK legacy encodings look.
        Accented Western text has one or two stray bytes between ASCII letters.
        """
        text = data.decode('utf-8', errors='surrogateescape')
        bad = _SURROGATE_ESCAPE_RE.findall(text)
        if not bad:
            return None, 0
        in_long_runs = sum(len(run) for run in bad if len(run) >= 3)
        if in_long_runs * 2 > sum(len(run) for run in bad):
            return None, 0
        try:
            raw = ''.join(bad).encode('utf-8', errors='surrogateescape')
            raw.decode('cp1252')
        except UnicodeDecodeError:
            return None, 0
        repaired = len(raw)
        text = _SURROGATE_ESCAPE_RE.sub(
            lambda m: m.group(0).encode('utf-8', errors='surrogateescape').decode('cp1252'),
            text,
        )
        return text, repaired

    def _decode_text_entry(self, filename: str, data: bytes) -> Optional[str]:
        self.file_original_bytes[filename] = data

        encoding, confidence, source = self._detect_encoding(data, filename)
        encoding = self._normalize_encoding_name(encoding)
        if encoding in ('ascii', 'us-ascii'):
            # ASCII is a subset of UTF-8: nothing to convert.
            encoding = 'utf-8'
        self.file_encodings[filename] = encoding
        self.file_encoding_sources[filename] = source
        self.file_decode_confidence[filename] = confidence

        if not encoding:
            self.decode_warnings.append(f"No encoding detected for {filename}; leaving bytes unchanged")
            return None

        if confidence < self.encoding_confidence_threshold and source not in ('bom', 'xml_decl', 'html_meta'):
            self.decode_warnings.append(
                f"Low encoding confidence for {filename} ({encoding}, {confidence:.2f}); leaving bytes unchanged"
            )
            return None

        is_utf16 = encoding.startswith('utf-16')
        allow_utf16 = is_utf16 and source in ('bom', 'xml_decl')

        if is_utf16 and not allow_utf16 and source != 'utf16_sniff':
            # A statistical guess of UTF-16 with nothing in the bytes' layout
            # to back it is too often wrong to rewrite the file on.
            self.decode_warnings.append(
                f"UTF-16 detected without BOM/declaration for {filename}; leaving bytes unchanged"
            )
            return None

        try:
            text = data.decode(encoding, errors='strict')
        except Exception:
            text = None
            if encoding in ('utf-8', 'utf8', 'utf-8-sig'):
                text, repaired = self._decode_utf8_with_cp1252_repair(
                    data[3:] if data.startswith(b'\xef\xbb\xbf') else data
                )
                if text is not None:
                    self.fixed_problems.append(
                        f"Repaired {repaired} Windows-1252 byte(s) in {filename}, which is labelled UTF-8 "
                        f"(Kindle shows such bytes as replacement characters)"
                    )
        if text is None:
            # Never decode with replacement characters: that destroys the
            # original bytes for good, and Kindle shows U+FFFD either way.
            self.decode_warnings.append(
                f"Failed to decode {filename} using {encoding}; leaving bytes unchanged"
            )
            return None

        if is_utf16 and allow_utf16:
            target_encoding = encoding
        else:
            target_encoding = 'utf-8'

        self.file_target_encodings[filename] = target_encoding

        if encoding != target_encoding:
            self.fixed_problems.append(f"Converted {filename} from {encoding} to {target_encoding}")

        return text

    def _get_text_content(self, filename: str) -> Optional[str]:
        content = self.files.get(filename)
        if isinstance(content, bytes):
            return None
        return content

    def _update_html_charset(self, content: str, target_encoding: str) -> str:
        charset = target_encoding.lower()
        if charset.startswith('utf-16'):
            charset = 'utf-16'

        http_equiv_meta = f'<meta http-equiv="Content-Type" content="text/html; charset={charset}" />'
        meta_tag_pattern = re.compile(r'<meta\b[^>]*>', re.IGNORECASE)
        http_equiv_pattern = re.compile(r'\bhttp-equiv\s*=\s*["\']content-type["\']', re.IGNORECASE)
        content_attr_pattern = re.compile(r'\bcontent\s*=\s*(["\'])(.*?)\1', re.IGNORECASE | re.DOTALL)
        charset_pattern = re.compile(r'(charset\s*=\s*)[^;\s"\']+', re.IGNORECASE)
        replaced_http_equiv = False

        def update_http_equiv(match: re.Match) -> str:
            nonlocal replaced_http_equiv
            tag = match.group(0)
            if replaced_http_equiv or not http_equiv_pattern.search(tag):
                return tag

            content_match = content_attr_pattern.search(tag)
            current = charset_pattern.search(content_match.group(2)) if content_match else None
            if not current:
                return tag
            if _same_charset(current.group(0)[len(current.group(1)):], charset):
                replaced_http_equiv = True
                return tag  # already the right charset, maybe in other letter case

            content_value = charset_pattern.sub(
                lambda charset_match: f"{charset_match.group(1)}{charset}",
                content_match.group(2),
                count=1,
            )
            replaced_http_equiv = True
            return tag[:content_match.start(2)] + content_value + tag[content_match.end(2):]

        updated_content = meta_tag_pattern.sub(update_http_equiv, content)
        if replaced_http_equiv:
            return updated_content

        meta_charset_pattern = re.compile(r'<meta\b[^>]+charset=["\']?([^"\'>\s;]+)[^>]*>', re.IGNORECASE)
        found = meta_charset_pattern.search(content)
        if found:
            if _same_charset(found.group(1), charset):
                return content  # <meta charset="utf-8"> already says it: nothing to change
            return meta_charset_pattern.sub(http_equiv_meta, content, count=1)

        head_pattern = re.compile(r'<head[^>]*>', re.IGNORECASE)
        match = head_pattern.search(content)
        if match:
            insert_at = match.end()
            return content[:insert_at] + f"\n    {http_equiv_meta}" + content[insert_at:]

        return content

    def _extract_book_info_from_path(self, file_path: str) -> tuple[int | None, str]:
        """Extract book ID and format from file path.

        Expected path format: /calibre-library/Author/Title (123)/book.epub
        Returns: (book_id, format) or (None, 'EPUB')
        """
        try:
            path_parts = str(file_path).split(os.sep)
            # Look for directory with format "Title (123)"
            for part in path_parts:
                match = re.search(r'\((\d+)\)$', part)
                if match:
                    book_id = int(match.group(1))
                    format_ext = Path(file_path).suffix.lstrip('.').upper()
                    return book_id, format_ext
            return None, 'EPUB'
        except Exception:
            return None, 'EPUB'

    def _get_metadata_db_path(self) -> str:
        """Get the path to metadata.db considering split library configuration."""
        try:
            con = sqlite3.connect(paths.app_db_path(), timeout=30)
            cur = con.cursor()
            split_library = cur.execute('SELECT config_calibre_split FROM settings;').fetchone()[0]

            if split_library:
                db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
                con.close()
                return os.path.join(db_path, "metadata.db")
            else:
                con.close()
                library_location = get_library_location()
                return os.path.join(library_location, "metadata.db")
        except Exception:
            # Fallback to default location
            return paths.metadata_db_path()

    def _recalculate_checksum_after_modification(self, book_id: int, file_format: str, file_path: str) -> None:
        """Calculate and store new checksum after modifying an EPUB file."""
        try:
            # Import the checksum calculation function
            project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
            if project_root not in sys.path:
                sys.path.insert(0, project_root)

            from cps.progress_syncing.checksums import calculate_koreader_partial_md5, store_checksum, CHECKSUM_VERSION

            # Checksums are only kept (and the table only exists) with KOReader sync enabled
            from cps.progress_syncing.settings import is_koreader_sync_enabled
            if not is_koreader_sync_enabled():
                return

            # Calculate new checksum
            checksum = calculate_koreader_partial_md5(file_path)
            if not checksum:
                print_and_log(f"[cwa-kindle-epub-fixer] Warning: Failed to calculate checksum for {file_path}", log=self.manually_triggered)
                return

            # Store in database using centralized manager function
            metadb_path = self._get_metadata_db_path()
            con = sqlite3.connect(metadb_path, timeout=30)

            try:
                success = store_checksum(
                    book_id=book_id,
                    book_format=file_format,
                    checksum=checksum,
                    version=CHECKSUM_VERSION,
                    db_connection=con
                )

                if success:
                    print_and_log(f"[cwa-kindle-epub-fixer] Stored checksum {checksum[:8]}... for book {book_id} (v{CHECKSUM_VERSION})", log=self.manually_triggered)
                else:
                    print_and_log(f"[cwa-kindle-epub-fixer] Warning: Failed to store checksum for book {book_id}", log=self.manually_triggered)
            finally:
                con.close()
        except Exception as e:
            print_and_log(f"[cwa-kindle-epub-fixer] Warning: Failed to recalculate checksum: {e}", log=self.manually_triggered)
            print_and_log(traceback.format_exc(), log=self.manually_triggered)


    def backup_original_file(self, epub_path):
        """Backup original file"""
        if self.cwa_settings['auto_backup_epub_fixes']:
            try:
                output_path = paths.processed_books_dir("fixed_originals") + os.sep
                if self.manually_triggered:
                    shutil.copy2(epub_path, output_path)
                else:  # a new book: another one's original of the same name stays
                    ingest_files.keep_copy(epub_path, output_path)
            except Exception as e:
                print_and_log(f"[cwa-kindle-epub-fixer] ERROR - Error occurred when backing up {epub_path} to {output_path}:\n{e}", log=self.manually_triggered)

    def read_epub(self, epub_path):
        """Read EPUB file contents"""
        with zipfile.ZipFile(epub_path, 'r') as zip_ref:
            self.entries = zip_ref.namelist()
            for filename in self.entries:
                ext = filename.split('.')[-1]
                if filename == 'mimetype':
                    self.files[filename] = zip_ref.read(filename)
                    continue

                if ext in ['html', 'xhtml', 'htm', 'xml', 'svg', 'css', 'opf', 'ncx']:
                    data = zip_ref.read(filename)
                    decoded = self._decode_text_entry(filename, data)
                    if decoded is None:
                        self.files[filename] = data
                    else:
                        self.files[filename] = decoded
                else:
                    self.binary_files[filename] = zip_ref.read(filename)

    def fix_encoding(self):
        """Add UTF-8 encoding declaration if missing and fix malformed XML declarations"""
        xml_decl_pattern = re.compile(r'^(\s*)<\?xml[^>]*\?>', re.IGNORECASE)
        xml_decl_encoding_pattern = re.compile(
            r'^\s*<\?xml[^>]*encoding=["\']([^"\']+)["\']',
            re.IGNORECASE
        )

        for filename in list(self.files.keys()):
            ext = filename.split('.')[-1]
            content = self._get_text_content(filename)
            if content is None:
                continue

            target_encoding = self.file_target_encodings.get(filename, 'utf-8')
            declared_encoding = target_encoding
            if declared_encoding.startswith('utf-16'):
                declared_encoding = 'utf-16'

            if ext in ['html', 'htm']:
                updated = self._update_html_charset(content, declared_encoding)
                if updated != content:
                    self.fixed_problems.append(f"Updated HTML charset in {filename} to {declared_encoding}")
                self.files[filename] = updated
                continue

            if ext not in ['xhtml', 'xml', 'opf', 'ncx', 'svg']:
                continue

            # v4.0.5 onwards: fix XML declaration contributed by DendyA
            new_decl = f'<?xml version="1.0" encoding="{declared_encoding}"?>'
            decl_match = xml_decl_encoding_pattern.match(content)
            if decl_match:
                current_encoding = self._normalize_encoding_name(decl_match.group(1))
                if current_encoding != self._normalize_encoding_name(declared_encoding):
                    content = xml_decl_pattern.sub(r'\1' + new_decl, content, count=1)
                    self.fixed_problems.append(f"Updated XML declaration in {filename} to {declared_encoding}")
            elif xml_decl_pattern.match(content):
                # XML declaration present without encoding: replace while preserving leading whitespace.
                content = xml_decl_pattern.sub(r'\1' + new_decl, content, count=1)
                self.fixed_problems.append(
                    f"Added {declared_encoding} to XML declaration missing encoding info in {filename}"
                )
            else:
                content = new_decl + '\n' + content
                self.fixed_problems.append(f"Added XML declaration to {filename}")

            self.files[filename] = content

    def fix_container_xml(self):
        """Fix duplicate XML declarations in META-INF/container.xml"""
        filename = 'META-INF/container.xml'
        if filename not in self.files:
            return

        content = self._get_text_content(filename)
        if content is None:
            return
        content = content.lstrip()

        decl_pattern = r'<\?xml[^>]*\?>'
        decls = list(re.finditer(decl_pattern, content))
        if len(decls) <= 1:
            return

        first = decls[0]
        cleaned = content[:first.end()] + re.sub(decl_pattern, '', content[first.end():])

        # Validate to avoid breaking container.xml
        try:
            minidom.parseString(cleaned)
        except Exception as e:
            print_and_log(f"[cwa-kindle-epub-fixer] Warning: container.xml still invalid after cleanup: {e}", log=self.manually_triggered)
            return

        self.files[filename] = cleaned
        self.fixed_problems.append("Removed duplicate XML declaration(s) in META-INF/container.xml")

    def _find_opf_path(self) -> Optional[str]:
        """Path of the package document: from container.xml, else the only .opf"""
        container = self.files.get('META-INF/container.xml')
        if container is not None:
            try:
                dom = minidom.parseString(container)
                for rootfile in dom.getElementsByTagName('rootfile'):
                    if rootfile.getAttribute('media-type') == 'application/oebps-package+xml':
                        full_path = rootfile.getAttribute('full-path')
                        if full_path in self.files:
                            return full_path
            except Exception:
                pass
        opfs = [name for name in self.files if name.lower().endswith('.opf')]
        return opfs[0] if len(opfs) == 1 else None

    @staticmethod
    def _local_name(node) -> str:
        return (node.localName or node.nodeName or '').split(':')[-1]

    def fix_missing_spine_items(self):
        """Drop spine items whose file is not in the ZIP.

        Send to Kindle refuses such a book with E999 (tested on 9 December 2026:
        https://github.com/sjoblom/kindle-e999-study, file 12), while a table of
        contents link to a missing file is accepted. A href that only differs
        from a real file in case is pointed at that file instead.
        """
        opf_path = self._find_opf_path()
        if not opf_path:
            return
        opf_content = self._get_text_content(opf_path)
        if opf_content is None:
            return
        try:
            dom = minidom.parseString(opf_content)
        except Exception:
            return

        opf_dir = posixpath.dirname(opf_path)
        present = set(self.files) | set(self.binary_files)
        by_lower = {}
        for name in present:
            by_lower.setdefault(name.lower(), []).append(name)

        elements = dom.getElementsByTagName('*')
        items = [e for e in elements if self._local_name(e) == 'item' and e.getAttribute('href')]
        spine_ids = [e.getAttribute('idref') for e in elements if self._local_name(e) == 'itemref']

        new_content = opf_content
        fixes = []
        missing_spine = []
        for item in items:
            href = item.getAttribute('href')
            target = posixpath.normpath(posixpath.join(opf_dir, unquote(href.split('#')[0])))
            if target in present or re.match(r'^[a-z][a-z0-9+.-]*:', href, re.IGNORECASE):
                continue
            item_id = item.getAttribute('id')
            candidates = by_lower.get(target.lower(), [])
            if len(candidates) == 1:
                fixed_href = posixpath.relpath(candidates[0], opf_dir or '.')
                pattern = re.compile(r'(\bhref\s*=\s*["\'])' + re.escape(href) + r'(["\'])')
                if len(pattern.findall(new_content)) == 1:
                    new_content = pattern.sub(lambda m: m.group(1) + fixed_href + m.group(2), new_content)
                    fixes.append(
                        f"Manifest item {href} pointed at a missing file; changed it to {fixed_href}, which only differs in case"
                    )
                    continue
            if item_id and item_id in spine_ids:
                missing_spine.append((item_id, href))
            else:
                print_and_log(
                    f"[cwa-kindle-epub-fixer] Warning: manifest item {href} is not in the EPUB",
                    log=self.manually_triggered,
                )

        if missing_spine:
            missing_ids = {item_id for item_id, _ in missing_spine}
            if all(idref in missing_ids for idref in spine_ids):
                print_and_log(
                    "[cwa-kindle-epub-fixer] Warning: none of the files in the reading order exist; "
                    "Kindle will refuse this book (E999)",
                    log=self.manually_triggered,
                )
                missing_spine = []
            for item_id, href in missing_spine:
                id_value = r'\s*=\s*["\']' + re.escape(item_id) + r'["\']'
                itemref_re = re.compile(
                    r'[ \t]*<(?:\w+:)?itemref\b[^>]*\bidref' + id_value
                    + r'[^>]*?(?:/>|>\s*</(?:\w+:)?itemref>)[ \t]*\r?\n?'
                )
                item_re = re.compile(
                    r'[ \t]*<(?:\w+:)?item\b[^>]*\bid' + id_value
                    + r'[^>]*?(?:/>|>\s*</(?:\w+:)?item>)[ \t]*\r?\n?'
                )
                candidate = itemref_re.sub('', new_content)
                candidate = item_re.sub('', candidate, count=1)
                if candidate == new_content:
                    continue
                new_content = candidate
                fixes.append(
                    f"Removed {href} from the reading order: it is listed but not in the EPUB (Kindle refuses this with E999)"
                )

        if new_content == opf_content:
            return
        try:
            minidom.parseString(new_content)
        except Exception as e:
            print_and_log(
                f"[cwa-kindle-epub-fixer] Warning: could not repair the manifest of {opf_path}: {e}",
                log=self.manually_triggered,
            )
            return
        self.files[opf_path] = new_content
        self.fixed_problems.extend(fixes)

    def fix_body_id_link(self):
        """Fix linking to body ID showing up as unresolved hyperlink"""
        body_id_list = []

        # Create list of ID tag of <body>
        for filename in self.files:
            ext = filename.split('.')[-1]
            if ext in ['html', 'xhtml']:
                html = self._get_text_content(filename)
                if html is None:
                    continue
                if '<body' not in html:
                    continue
                try:
                    dom = minidom.parseString(html)
                except Exception:
                    continue
                body_elements = dom.getElementsByTagName('body')
                if body_elements and body_elements[0].hasAttribute('id'):
                    body_id = body_elements[0].getAttribute('id')
                    if body_id:
                        link_target = os.path.basename(filename) + '#' + body_id
                        body_id_list.append([link_target, os.path.basename(filename)])

        # Replace all
        for filename in self.files:
            for src, target in body_id_list:
                content = self._get_text_content(filename)
                if content is None:
                    continue
                if src in content:
                    self.files[filename] = content.replace(src, target)
                    self.fixed_problems.append(f"Replaced link target {src} with {target} in file {filename}.")

    def fix_book_language(self, default_language='en', epub_path=None):
        """Fix language field - preserves valid tags, only fixes truly invalid ones"""
        # From https://kdp.amazon.com/en_US/help/topic/G200673300
        # NOTE: Amazon's Send-to-Kindle only reads the FIRST 2 CHARACTERS of language tags.
        # This means zh-TW and zh-CN both become 'zh' (we cannot distinguish them).
        # We normalize region codes (de-DE → de) to match Amazon's behavior.
        allowed_languages = [
            # ISO 639-1 (2-character codes - what Amazon actually uses)
            'aa', 'ab', 'ae', 'af', 'ak', 'am', 'an', 'ar', 'as', 'av', 'ay', 'az', 'ba', 'be', 'bg', 'bi', 'bm',
            'bn', 'bo', 'br', 'bs', 'ca', 'ce', 'ch', 'co', 'cr', 'cs', 'cu', 'cv', 'cy', 'da', 'de', 'dv', 'dz',
            'ee', 'el', 'en', 'eo', 'es', 'et', 'eu', 'fa', 'ff', 'fi', 'fj', 'fo', 'fr', 'fy', 'ga', 'gd', 'gl',
            'gn', 'gu', 'gv', 'ha', 'he', 'hi', 'ho', 'hr', 'ht', 'hu', 'hy', 'hz', 'ia', 'id', 'ie', 'ig', 'ii',
            'ik', 'in', 'io', 'is', 'it', 'iu', 'iw', 'ja', 'ji', 'jv', 'ka', 'kg', 'ki', 'kj', 'kk', 'kl', 'km',
            'kn', 'ko', 'kr',
            'ks', 'ku', 'kv', 'kw', 'ky', 'la', 'lb', 'lg', 'li', 'ln', 'lo', 'lt', 'lu', 'lv', 'mg', 'mh', 'mi',
            'mk', 'ml', 'mn', 'mr', 'ms', 'mt', 'my', 'na', 'nb', 'nd', 'ne', 'ng', 'nl', 'nn', 'no', 'nr', 'nv',
            'ny', 'oc', 'oj', 'om', 'or', 'os', 'pa', 'pi', 'pl', 'ps', 'pt', 'qu', 'rm', 'rn', 'ro', 'ru', 'rw',
            'sa', 'sc', 'sd', 'se', 'sg', 'si', 'sk', 'sl', 'sm', 'sn', 'so', 'sq', 'sr', 'ss', 'st', 'su', 'sv',
            'sw', 'ta', 'te', 'tg', 'th', 'ti', 'tk', 'tl', 'tn', 'to', 'tr', 'ts', 'tt', 'tw', 'ty', 'ug', 'uk',
            'ur', 'uz', 've', 'vi', 'vo', 'wa', 'wo', 'xh', 'yi', 'yo', 'za', 'zh', 'zu',
            # ISO 639-2 (3-character codes - also supported)
            'aar', 'abk', 'ave', 'afr', 'aka', 'amh', 'arg', 'ara', 'asm', 'ava', 'aym', 'aze', 'bak', 'bel', 'bul',
            'bih', 'bis', 'bam', 'ben', 'tib', 'bre', 'bos', 'cat', 'che', 'cha', 'cos', 'cre', 'cze', 'chu', 'chv',
            'wel', 'dan', 'ger', 'div', 'dzo', 'ewe', 'gre', 'eng', 'epo', 'spa', 'est', 'baq', 'per', 'ful', 'fin',
            'fij', 'fao', 'fre', 'fry', 'gle', 'gla', 'glg', 'grn', 'guj', 'glv', 'hau', 'heb', 'hin', 'hmo', 'hrv',
            'hat', 'hun', 'arm', 'her', 'ina', 'ind', 'ile', 'ibo', 'iii', 'ipk', 'ido', 'ice', 'ita', 'iku', 'jpn',
            'jav', 'geo', 'kon', 'kik', 'kua', 'kaz', 'kal', 'khm', 'kan', 'kor', 'kau', 'kas', 'kur', 'kom', 'cor',
            'kir', 'lat', 'ltz', 'lug', 'lim', 'lin', 'lao', 'lit', 'lub', 'lav', 'mlg', 'mah', 'mao', 'mac', 'mal',
            'mon', 'mar', 'may', 'mlt', 'bur', 'nau', 'nob', 'nde', 'nep', 'ndo', 'dut', 'nno', 'nor', 'nbl', 'nav',
            'nya', 'oci', 'oji', 'orm', 'ori', 'oss', 'pan', 'pli', 'pol', 'pus', 'por', 'que', 'roh', 'run', 'rum',
            'rus', 'kin', 'san', 'srd', 'snd', 'sme', 'sag', 'sin', 'slo', 'slv', 'smo', 'sna', 'som', 'alb', 'srp',
            'ssw', 'sot', 'sun', 'swe', 'swa', 'tam', 'tel', 'tgk', 'tha', 'tir', 'tuk', 'tgl', 'tsn', 'ton', 'tur',
            'tso', 'tat', 'twi', 'tah', 'uig', 'ukr', 'urd', 'uzb', 'ven', 'vie', 'vol', 'wln', 'wol', 'xho', 'yid',
            'yor', 'zha', 'chi', 'zul',
            # ISO 639-2 terminological (T) codes for the 20 languages that also have a
            # bibliographic (B) form above. calibre's canonicalize_lang() requires the T form,
            # so B codes are mapped to these before validation (see ISO_639_2B_TO_T).
            'sqi', 'hye', 'eus', 'mya', 'zho', 'ces', 'nld', 'fra', 'kat', 'deu',
            'ell', 'isl', 'mkd', 'mri', 'msa', 'fas', 'ron', 'slk', 'bod', 'cym',
        ]

        try:
            # Find OPF file
            if 'META-INF/container.xml' not in self.files:
                print('Cannot find META-INF/container.xml')
                return

            container_xml = minidom.parseString(self.files['META-INF/container.xml'])
            opf_filename = None
            for rootfile in container_xml.getElementsByTagName('rootfile'):
                if rootfile.getAttribute('media-type') == 'application/oebps-package+xml':
                    opf_filename = rootfile.getAttribute('full-path')
                    break

            # Read OPF file
            if not opf_filename or opf_filename not in self.files:
                print('Cannot find OPF file!')
                return

            opf_content = self._get_text_content(opf_filename)
            if opf_content is None:
                return
            if 'xmlns:dc' not in opf_content:
                # Adding <dc:language> here would use an unbound prefix and
                # leave the OPF unparseable.
                print_and_log(f"[cwa-kindle-epub-fixer] Skipping language update for {opf_filename} (missing xmlns:dc)", log=self.manually_triggered)
                return

            opf = minidom.parseString(opf_content)
            language_tags = opf.getElementsByTagName('dc:language')
            language = None
            original_language = None

            # Check if language tag exists and has content
            if not language_tags or not language_tags[0].firstChild:
                # No language tag - try to detect from Calibre metadata, else use default
                language = self._detect_language_from_metadata(epub_path) or default_language
                self.fixed_problems.append(f"No language tag found. Setting to: {language}")
            else:
                # Language tag exists - extract and validate
                original_language = language_tags[0].firstChild.nodeValue.strip()
                
                # First check if the language looks like a valid code format (case-insensitive)
                # Valid: en, de, zh, en-US, en-us, de-DE, zh-TW, eng, deu, zho
                # Invalid: Unknown, undefined, garbage, 12345
                if LANGUAGE_TAG_PATTERN.match(original_language):
                    # Looks like a proper language tag - extract and normalize base language code
                    simplified_lang = original_language.split('-')[0].lower()

                    if simplified_lang in allowed_languages:
                        # Valid language code - use it
                        language = simplified_lang
                        
                        # If original had region code or different case, note the normalization
                        if original_language.lower() != language and '-' in original_language:
                            self.fixed_problems.append(f"Normalized language from {original_language} to {language} (Amazon only reads base code)")
                        elif original_language != language:
                            self.fixed_problems.append(f"Normalized language from {original_language} to {language} (case standardization)")
                    else:
                        # Looks like a valid language tag but is not in Amazon's supported list.
                        # Preserve the metadata instead of replacing it with a default.
                        language = simplified_lang
                        if original_language.lower() != language and '-' in original_language:
                            self.fixed_problems.append(
                                f"Preserved language {original_language} as {language} (not in Amazon list; normalized base code)"
                            )
                        elif original_language != language:
                            self.fixed_problems.append(
                                f"Preserved language {original_language} as {language} (not in Amazon list; case standardization)"
                            )
                        else:
                            self.fixed_problems.append(
                                f"Preserved language '{original_language}' (not in Amazon list)"
                            )
                else:
                    # Doesn't look like a language tag at all (e.g., "Unknown", "garbage")
                    detected = self._detect_language_from_metadata(epub_path)
                    if detected:
                        language = detected
                        self.fixed_problems.append(f"Invalid language tag '{original_language}'. Detected from metadata: {language}")
                    else:
                        language = default_language
                        self.fixed_problems.append(f"Invalid language tag '{original_language}'. Using default: {language}")

            # calibre's canonicalize_lang() only accepts ISO 639-2 terminological (T) codes; it
            # silently discards the bibliographic (B) variants ('fre', 'ger', 'dut', ...), which
            # leaves the imported book invisible in the library (#1495). Convert B -> T once the
            # language has been resolved, so the earlier normalization notes stay accurate.
            if language in ISO_639_2B_TO_T:
                converted = ISO_639_2B_TO_T[language]
                self.fixed_problems.append(
                    f"Converted ISO 639-2/B language code '{language}' to '{converted}' for calibre compatibility"
                )
                language = converted

            # Update or create language tag
            if not language_tags:
                # Create new tag
                language_tag = opf.createElement('dc:language')
                text_node = opf.createTextNode(language)
                language_tag.appendChild(text_node)
                metadata_nodes = opf.getElementsByTagName('metadata')
                if not metadata_nodes:
                    return
                metadata_nodes[0].appendChild(language_tag)
            else:
                # Update existing tag
                if language_tags[0].firstChild:
                    language_tags[0].firstChild.nodeValue = language
                else:
                    text_node = opf.createTextNode(language)
                    language_tags[0].appendChild(text_node)

            # Only write if we actually changed something
            if original_language != language or not original_language:
                # Use regex replacement to preserve XML formatting instead of minidom.toxml()
                # This prevents attribute reordering which can break Amazon's parser
                opf_content = opf_content
                
                if not language_tags:
                    # Need to add language tag - insert before </metadata>
                    if '</metadata>' not in opf_content:
                        return
                    opf_content = opf_content.replace(
                        '</metadata>',
                        f'    <dc:language>{language}</dc:language>\n  </metadata>'
                    )
                else:
                    # Replace existing language tag content. Also match an empty
                    # self-closing tag (<dc:language/>) and one with attributes:
                    # Amazon delivers a book with no language as fixed layout.
                    opf_content = re.sub(
                        r'<dc:language(\s[^>]*?)?\s*(?:/>|>.*?</dc:language>)',
                        lambda m: f'<dc:language{(m.group(1) or "").rstrip()}>{language}</dc:language>',
                        opf_content,
                        count=1,
                        flags=re.DOTALL
                    )
                
                self.files[opf_filename] = opf_content

        except Exception as e:
            print_and_log(f'[cwa-kindle-epub-fixer] Skipping language validation - EPUB has non-standard structure: {e}', log=self.manually_triggered)

    def _detect_language_from_metadata(self, epub_path=None):
        """Attempt to detect language from Calibre's metadata.db"""
        try:
            # Extract book_id from the EPUB file path
            if not epub_path:
                return None
                
            book_id, _ = self._extract_book_info_from_path(epub_path)
            if not book_id:
                return None
            
            # Query metadata.db for language
            metadb_path = self._get_metadata_db_path()
            con = sqlite3.connect(metadb_path, timeout=30)
            cur = con.cursor()
            
            # Get language from books table via languages link table
            result = cur.execute(
                '''SELECT languages.lang_code 
                   FROM books 
                   JOIN books_languages_link ON books.id = books_languages_link.book
                   JOIN languages ON books_languages_link.lang_code = languages.id
                   WHERE books.id = ?
                   LIMIT 1''',
                (book_id,)
            ).fetchone()
            
            con.close()
            
            if result and result[0]:
                lang = result[0].lower().split('-')[0]  # Normalize
                print_and_log(f"[cwa-kindle-epub-fixer] Detected language '{lang}' from Calibre metadata", log=self.manually_triggered)
                return lang
                
        except Exception as e:
            # Silent fail - this is just a helpful fallback
            pass
        
        return None

    def fix_stray_img(self):
        """Fix stray IMG tags"""
        for filename in list(self.files.keys()):
            ext = filename.split('.')[-1]
            if ext in ['html', 'xhtml']:
                content = self._get_text_content(filename)
                if content is None:
                    continue
                no_src_pattern = re.compile(r'<img\b(?![^>]*\bsrc\s*=)[^>]*>', re.IGNORECASE)
                empty_src_pattern = re.compile(r'<img\b[^>]*\bsrc\s*=\s*(?:"\s*"|\'\s*\')[^>]*>', re.IGNORECASE)

                updated = empty_src_pattern.sub('', content)
                updated = no_src_pattern.sub('', updated)

                if updated != content:
                    self.fixed_problems.append(f"Remove stray image tag(s) in {filename}")
                    self.files[filename] = updated

    def strip_embedded_fonts(self):
        """Remove embedded font files and @font-face CSS declarations for Kindle compatibility"""
        # Remove font files from binary files
        font_extensions = ('.ttf', '.otf', '.woff', '.woff2', '.eot')
        fonts_removed = []
        
        for filename in list(self.binary_files.keys()):
            if filename.lower().endswith(font_extensions):
                del self.binary_files[filename]
                fonts_removed.append(filename)
        
        if fonts_removed:
            self.fixed_problems.append(f"Removed {len(fonts_removed)} embedded font file(s) for Kindle compatibility")
            
            # Also remove font references from OPF manifest
            opf_path = 'content.opf'
            if opf_path in self.files:
                opf_content = self.files[opf_path]
                for font_file in fonts_removed:
                    # Remove manifest item for this font
                    # Match: <item href="fonts/00001.ttf" id="..." media-type="..."/>
                    pattern = re.compile(
                        r'<item[^>]*href=["\']' + re.escape(font_file) + r'["\'][^>]*/?>',
                        re.IGNORECASE
                    )
                    opf_content = pattern.sub('', opf_content)
                
                self.files[opf_path] = opf_content
        
        # Remove @font-face declarations from CSS files
        font_face_pattern = re.compile(r'@font-face\s*\{[^}]*\}', re.IGNORECASE | re.DOTALL)
        
        for filename in list(self.files.keys()):
            if filename.endswith('.css'):
                original_css = self.files[filename]
                cleaned_css = font_face_pattern.sub('', original_css)
                
                if cleaned_css != original_css:
                    self.files[filename] = cleaned_css
                    self.fixed_problems.append(f"Removed @font-face declarations from {filename}")
    
    def remove_javascript(self):
        """Remove JavaScript code for Kindle compatibility (not supported)"""
        script_pattern = re.compile(r'<script[^>]*>.*?</script>', re.IGNORECASE | re.DOTALL)
        
        for filename in list(self.files.keys()):
            ext = filename.split('.')[-1]
            if ext in ['html', 'xhtml', 'htm']:
                original_content = self.files[filename]
                cleaned_content = script_pattern.sub('', original_content)
                
                if cleaned_content != original_content:
                    self.files[filename] = cleaned_content
                    self.fixed_problems.append(f"Removed JavaScript from {filename}")
    
    def validate_images(self):
        """Validate images for Kindle compatibility and report issues"""
        issues = []
        total_size = 0
        
        # Supported formats by Kindle
        supported_formats = {
            b'\xff\xd8\xff': 'JPEG',
            b'\x89PNG': 'PNG',
            b'GIF87a': 'GIF',
            b'GIF89a': 'GIF'
        }
        
        for filename in list(self.binary_files.keys()):
            ext = filename.split('.')[-1].lower()
            if ext in ['jpg', 'jpeg', 'png', 'gif', 'svg', 'webp', 'bmp']:
                file_data = self.binary_files[filename]
                file_size = len(file_data)
                total_size += file_size
                
                # Check for unsupported formats
                if ext in ['svg', 'webp']:
                    issues.append(f"{filename}: {ext.upper()} format has limited Kindle support")
                
                # Check individual file size (warn if > 2MB)
                if file_size > 2 * 1024 * 1024:
                    size_mb = file_size / (1024 * 1024)
                    issues.append(f"{filename}: Large image ({size_mb:.1f}MB) may cause issues")
                
                # Verify actual format matches extension
                format_detected = None
                for magic_bytes, format_name in supported_formats.items():
                    if file_data.startswith(magic_bytes):
                        format_detected = format_name
                        break
                
                if format_detected and ext in ['jpg', 'jpeg'] and format_detected != 'JPEG':
                    issues.append(f"{filename}: File type mismatch (ext: {ext}, actual: {format_detected})")
                elif format_detected and ext == 'png' and format_detected != 'PNG':
                    issues.append(f"{filename}: File type mismatch (ext: {ext}, actual: {format_detected})")
        
        if issues:
            for issue in issues:
                self.fixed_problems.append(f"Image validation warning: {issue}")
        
        # Check total EPUB size (warn if approaching 50MB uncompressed)
        total_size_mb = total_size / (1024 * 1024)
        if total_size_mb > 40:
            self.fixed_problems.append(f"Warning: Total image size is {total_size_mb:.1f}MB (Kindle works best with <50MB total)")
    
    def validate_css(self):
        """Validate CSS and only fix actual syntax errors, warn about potential Kindle issues"""
        for filename in list(self.files.keys()):
            if filename.endswith('.css'):
                original_css = self.files[filename]
                issues_found = []
                
                # Check for syntax errors that would break rendering
                # 1. Unclosed braces
                open_braces = original_css.count('{')
                close_braces = original_css.count('}')
                if open_braces != close_braces:
                    issues_found.append(f"CSS syntax error: mismatched braces ({open_braces} open, {close_braces} close)")
                
                # 2. Invalid @import statements (must be at top)
                lines = original_css.split('\n')
                import_after_rules = False
                seen_rule = False
                for line in lines:
                    stripped = line.strip()
                    if stripped and not stripped.startswith('/*') and not stripped.startswith('*/'):
                        if '@import' in stripped:
                            if seen_rule:
                                import_after_rules = True
                        elif stripped.startswith('@') or '{' in stripped:
                            seen_rule = True
                
                if import_after_rules:
                    issues_found.append("CSS syntax error: @import must appear before other rules")
                
                # 3. Check for common Kindle-problematic features (warning only, don't remove)
                kindle_warnings = []
                if re.search(r'position\s*:\s*(absolute|fixed)', original_css, re.IGNORECASE):
                    kindle_warnings.append("absolute/fixed positioning")
                if re.search(r'@media', original_css, re.IGNORECASE):
                    kindle_warnings.append("media queries")
                if re.search(r'javascript:', original_css, re.IGNORECASE):
                    kindle_warnings.append("javascript URLs")
                
                # Only report if there are actual syntax errors
                if issues_found:
                    for issue in issues_found:
                        self.fixed_problems.append(f"CSS validation: {issue} in {filename}")
                
                # Add informational note about Kindle compatibility (not counted as a fix needing action)
                if kindle_warnings:
                    warning_str = ', '.join(kindle_warnings)
                    print_and_log(f"[cwa-kindle-epub-fixer] Note: {filename} uses {warning_str} (may render differently on Kindle)", log=self.manually_triggered)

    def strip_amazon_identifiers(self):
        """Remove ASIN/Amazon identifiers and Calibre metadata from OPF file.
        
        Amazon may reject books that already have an ASIN in their system.
        Also removes Calibre-specific metadata that's not needed for Kindle.
        """
        opf_path = 'content.opf'
        if opf_path not in self.files:
            return
        
        opf_content = self.files[opf_path]
        
        try:
            dom = minidom.parseString(opf_content)
            package = dom.getElementsByTagName('package')[0]
            metadata = dom.getElementsByTagName('metadata')[0]
            
            changes_made = False
            
            # Remove Calibre namespace from package tag
            if package.hasAttribute('xmlns:calibre'):
                package.removeAttribute('xmlns:calibre')
                changes_made = True
                print_and_log("[cwa-kindle-epub-fixer] Removing Calibre namespace from package tag", log=self.manually_triggered)
            
            # Remove Calibre namespace from metadata tag
            if metadata.hasAttribute('xmlns:calibre'):
                metadata.removeAttribute('xmlns:calibre')
                changes_made = True
            
            # Remove Amazon/MOBI-ASIN identifiers using regex (preserve structure)
            identifiers_removed = []
            
            # Match AMAZON and MOBI-ASIN identifiers
            asin_pattern = re.compile(
                r'<dc:identifier[^>]*opf:scheme=["\'](?:AMAZON|MOBI-ASIN|mobi-asin|calibre)["\'][^>]*>.*?</dc:identifier>',
                re.IGNORECASE | re.DOTALL
            )
            
            matches = asin_pattern.findall(opf_content)
            if matches:
                for match in matches:
                    # Extract scheme and value for logging
                    scheme_match = re.search(r'opf:scheme=["\']([^"\']+)["\']', match)
                    if scheme_match:
                        identifiers_removed.append(scheme_match.group(1))
                
                opf_content = asin_pattern.sub('', opf_content)
                changes_made = True
            
            if identifiers_removed:
                print_and_log(f"[cwa-kindle-epub-fixer] Removing Amazon/Calibre identifiers: {', '.join(identifiers_removed)}", log=self.manually_triggered)
                self.fixed_problems.append(f"Removed {len(identifiers_removed)} Amazon/Calibre identifier(s)")
            
            # Remove Calibre-specific meta tags using regex (preserve structure)
            calibre_meta_pattern = re.compile(
                r'<meta[^>]*name=["\']calibre:[^"\']+["\'][^>]*/>',
                re.IGNORECASE
            )
            
            calibre_matches = calibre_meta_pattern.findall(opf_content)
            if calibre_matches:
                opf_content = calibre_meta_pattern.sub('', opf_content)
                changes_made = True
                print_and_log(f"[cwa-kindle-epub-fixer] Removing {len(calibre_matches)} Calibre meta tag(s)", log=self.manually_triggered)
                self.fixed_problems.append(f"Removed {len(calibre_matches)} Calibre meta tag(s)")
            
            # Remove xmlns:calibre from metadata tag if present
            if 'xmlns:calibre=' in opf_content:
                opf_content = re.sub(r'\s*xmlns:calibre="[^"]*"', '', opf_content)
                changes_made = True
            
            if changes_made:
                self.files[opf_path] = opf_content
            
        except Exception as e:
            print_and_log(f"[cwa-kindle-epub-fixer] Warning: Could not strip Amazon identifiers: {e}", log=self.manually_triggered)

    def write_epub(self, output_path):
        """Write the EPUB. A copy first: opening the book itself for writing empties it, and a
        restart at that moment left it empty."""
        unfinished = str(output_path) + ".fixing"
        try:
            self._write_epub(unfinished)
            try:
                os.chmod(unfinished, os.stat(output_path).st_mode & 0o7777)
            except OSError:  # a new file, or a network share that refuses chmod
                pass
            os.replace(unfinished, output_path)
        except BaseException:
            Path(unfinished).unlink(missing_ok=True)
            raise

    def _write_epub(self, output_path):
        with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zip_ref:
            # First write mimetype file
            if 'mimetype' in self.files:
                mimetype_content = self.files['mimetype']
                if isinstance(mimetype_content, str):
                    mimetype_content = mimetype_content.encode('utf-8')
                zip_ref.writestr('mimetype', mimetype_content, compress_type=zipfile.ZIP_STORED)

            # Add text files
            for filename, content in self.files.items():
                if filename != 'mimetype':
                    if isinstance(content, bytes):
                        zip_ref.writestr(filename, content)
                    else:
                        encoding = self.file_target_encodings.get(filename, 'utf-8')
                        zip_ref.writestr(filename, content.encode(encoding))

            # Add binary files
            for filename, content in self.binary_files.items():
                zip_ref.writestr(filename, content)

    def export_issue_summary(self, epub_path):
        if self.current_position:
            line_suffix = f"[cwa-kindle-epub-fixer] {self.current_position} - "
        else:
            line_suffix = "[cwa-kindle-epub-fixer] "

        if self.fixed_problems:
            print_and_log(line_suffix + f"{len(self.fixed_problems)} issues fixed with {epub_path}:", log=self.manually_triggered)
            for count, problem in enumerate(self.fixed_problems):
                print_and_log(f"   {str(count + 1).zfill(2)} - {problem}", log=self.manually_triggered)
        else:
            print_and_log(line_suffix + f"No issues found! - {epub_path}", log=self.manually_triggered)

    def add_entry_to_db(self, input_path, output_path):
        if self.fixed_problems:
            fixed_problems = []
            for count, problem in enumerate(self.fixed_problems):
                fixed_problems.append(f"{str(count + 1).zfill(2)} - {problem}")
            fixed_problems = "\n".join(fixed_problems)
        else:
            fixed_problems = "No fixes required"

        self.db.epub_fixer_add_entry(Path(input_path).stem,
                                    bool(self.manually_triggered),
                                    len(self.fixed_problems),
                                    str(self.cwa_settings['auto_backup_epub_fixes']),
                                    output_path,
                                    fixed_problems)


    def _step(self, message: str) -> None:
        if not self.quiet:
            print_and_log(message, log=self.manually_triggered)

    def process(self, input_path, output_path=None, default_language='en'):
        """Process a single EPUB file"""
        if not output_path:
            output_path = input_path

        # Extract book_id and format from path for checksum management
        book_id, book_format = self._extract_book_info_from_path(input_path)

        # Load EPUB
        self._step("[cwa-kindle-epub-fixer] Loading provided EPUB...")
        self.read_epub(input_path)

        if self.decode_warnings:
            for warning in self.decode_warnings:
                print_and_log(f"[cwa-kindle-epub-fixer] Warning: {warning}", log=self.manually_triggered)

        # Run fixing procedures
        self._step("[cwa-kindle-epub-fixer] Checking linking to body ID to prevent unresolved hyperlinks...")
        self.fix_body_id_link()
        self._step("[cwa-kindle-epub-fixer] Checking META-INF/container.xml integrity...")
        self.fix_container_xml()
        self._step("[cwa-kindle-epub-fixer] Checking every file in the reading order exists...")
        self.fix_missing_spine_items()
        self._step("[cwa-kindle-epub-fixer] Checking UTF-8 encoding declaration...")
        self.fix_encoding()
        self._step("[cwa-kindle-epub-fixer] Checking language field tag is valid...")
        self.fix_book_language(default_language, input_path)
        self._step("[cwa-kindle-epub-fixer] Checking for stray images...")
        self.fix_stray_img()

        # Notify user and/or write to log
        self.export_issue_summary(input_path)

        if self.keep_unchanged and not self.fixed_problems:
            # Nothing to fix: no backup, no rewritten copy. Still recorded in cwa.db.
            self.add_entry_to_db(input_path, input_path)
            return self.fixed_problems

        # Back Up Original File (before an in-place write replaces it)
        self._step("[cwa-kindle-epub-fixer] Backing up original file...")
        self.backup_original_file(input_path)

        # Write EPUB
        self._step("[cwa-kindle-epub-fixer] Writing EPUB...")
        if Path(output_path).is_dir():
            output_path = output_path + os.path.basename(input_path)
        self.write_epub(output_path)
        self._step("[cwa-kindle-epub-fixer] EPUB successfully written.")

        # Calculate and store new checksum after modification
        if book_id and self.fixed_problems:
            # Only recalculate if fixes were actually applied
            self._recalculate_checksum_after_modification(book_id, book_format, output_path)

        # Add entry to cwa.db
        self._step("[cwa-kindle-epub-fixer] Adding run to cwa.db...")
        self.add_entry_to_db(input_path, output_path)
        self._step("[cwa-kindle-epub-fixer] Run successfully added to cwa.db.")
        return self.fixed_problems


def get_library_location() -> str:
    con = sqlite3.connect(paths.app_db_path(), timeout=30)
    cur = con.cursor()
    split_library = cur.execute('SELECT config_calibre_split FROM settings;').fetchone()[0]

    if split_library:
        split_path = cur.execute('SELECT config_calibre_split_dir FROM settings;').fetchone()[0]
        con.close()
        return split_path
    else:
        con.close()
        return f"{paths.library_dir()}/"

def get_all_epubs_in_library() -> list[str]:
    """ Returns a list if the book dir given contains files of one or more of the supported formats"""
    library_location = get_library_location()
    library_files = [os.path.join(dirpath,f) for (dirpath, dirnames, filenames) in os.walk(library_location) for f in filenames]
    epubs_in_library = [f for f in library_files if f.endswith(f'.epub')]
    return epubs_in_library


def main():
    parser = argparse.ArgumentParser(
        prog='kindle-epub-fixer',
        description='Checks the encoding of a given EPUB file and automatically corrects any errors that could \
        prevent the file from being compatible with Amazon\'s Send-to-Kindle service. If the "-all" flag is \
        passed, all epub files in the user\'s calibre library will be processed'
    )
    parser.add_argument('--input_file', '-i', required=False, help='Input EPUB file path')
    parser.add_argument('--output', '-o', required=False, help='Output EPUB file path')
    parser.add_argument('--language', '-l', required=False, default='en', help='Default language to use if not specified or invalid')
    parser.add_argument('--suffix', '-s',required=False,  default=False, action='store_true', help='Adds suffix "fixed" to output filename if given')
    parser.add_argument('--all', '-a', required=False, default=False, action='store_true', help='Will attempt to fix any issues in every EPUB in th user\'s library')

    args = parser.parse_args()
    if args.input_file or args.all:
        _start_cli_run()

    ### CATCH INCOMPATIBLE COMBINATIONS OF ARGUMENTS
    if not args.input_file and not args.all:
        print("[cwa-kindle-epub-fixer] ERROR - No file provided")
        # logger.info(f"\nCWA Kindle EPUB Fixer Service - Run Ended: {datetime.now()}\n")
        sys.exit(4)
    elif args.all and args.input_file:
        print("[cwa-kindle-epub-fixer] ERROR - Can't give all and a filepath at the same time")
        # logger.info(f"\nCWA Kindle EPUB Fixer Service - Run Ended: {datetime.now()}\n")
        sys.exit(5)

    ### INPUT_FILE PROVIDED
    elif args.input_file and not args.all:
        logger.info(f"CWA Kindle EPUB Fixer Service - Run Started: {datetime.now()}\n")
        exit_if_cancelled()
        # Validate input file
        if not Path(args.input_file).exists():
            print(f"[cwa-kindle-epub-fixer] ERROR - Given file {args.input_file} does not exist")
            logger.info(f"\nCWA Kindle EPUB Fixer Service - Run Ended: {datetime.now()}\n")
            sys.exit(3)
        if not args.input_file.lower().endswith('.epub'):
            print("[cwa-kindle-epub-fixer] ERROR - The input file must be an EPUB file with a .epub extension.")
            logger.info(f"\nCWA Kindle EPUB Fixer Service - Run Ended: {datetime.now()}\n")
            sys.exit(1)
        # Determine output path
        if args.output:
            output_path = args.output
        else:
            if args.suffix:
                output_path = Path(args.input_file.split('.epub')[0] + " - fixed.epub")
            else:
                output_path = Path(args.input_file)
        # Run EPUBFixer
        print(f"[cwa-kindle-epub-fixer] Processing given file - {args.input_file}...")
        try:
            exit_if_cancelled()
            EPUBFixer(manually_triggered=True).process(args.input_file, output_path, args.language)
        except Exception as e:
            print(f"[cwa-kindle-epub-fixer] ERROR - Error processing {args.input_file}: {e}")
            logger.info(f"\nCWA Kindle EPUB Fixer Service - Run Ended: {datetime.now()}\n")
            sys.exit(6)
        logger.info(f"\nCWA Kindle EPUB Fixer Service - Run Ended: {datetime.now()}\n")
        sys.exit(0)

    ### ALL PASSED AS ARGUMENT
    elif args.all and not args.input_file:
        logger.info(f"CWA Kindle EPUB Fixer Service - Run Started: {datetime.now()}\n")
        print_and_log("[cwa-kindle-epub-fixer] Processing all epubs in library...")
        exit_if_cancelled()
        epubs_to_process = get_all_epubs_in_library()
        if len(epubs_to_process) > 0:
            print_and_log(f"[cwa-kindle-epub-fixer] {len(epubs_to_process)} EPUBs found to process.")
            errored_files = {}
            for count, epub in enumerate(epubs_to_process):
                exit_if_cancelled()
                current_position = f"{count + 1}/{len(epubs_to_process)}"
                try:
                    print_and_log(f"\n[cwa-kindle-epub-fixer] {current_position} - Processing {epub}...")
                    exit_if_cancelled()
                    EPUBFixer(manually_triggered=True, current_position=current_position).process(epub, epub, args.language)
                except Exception as e:
                    print_and_log(f"[cwa-kindle-epub-fixer] {current_position} - The following error occurred when processing {epub}:\n{e}")
                    errored_files |= {epub:e}
            if errored_files:
                print_and_log(f"\n[cwa-kindle-epub-fixer] {len(epubs_to_process) - len(errored_files)}/{len(epubs_to_process)} EPUBs in library successfully processed")
                print_and_log(f"\n[cwa-kindle-epub-fixer] The following {len(errored_files)} encountered errors:\n")
                for file in errored_files:
                    print_and_log(f"   - {file}")
                    print_and_log(f"      - Error Encountered: {errored_files[file]}")
            else:
                print_and_log(f"\n[cwa-kindle-epub-fixer] All {len(epubs_to_process)} EPUBs in Library successfully processed! Exiting now...")
        else:
            print_and_log("[cwa-kindle-epub-fixer] No EPUBs found to process. Exiting now...")
        logger.info(f"\nCWA Kindle EPUB Fixer Service - Run Ended: {datetime.now()}\n")
        sys.exit(0)


if __name__ == "__main__":
    main()
