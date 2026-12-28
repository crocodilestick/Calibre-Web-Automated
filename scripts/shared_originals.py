# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Let a book in the library share its disk space with the original it came from.

Import copies every book from the originals folder (kept_originals.py). Where the library
still holds exactly the same bytes afterwards, its copy is replaced:

* by a clone (reflink) wherever the file system can make one: Btrfs, XFS, and ZFS from 2.2 on
  inside one dataset, with zfs_bclone_enabled=1 (2.2's default is 0).
  Both files stay independent, and whichever is changed later gets its own blocks. So this
  needs no setting, and works for every format and with a read-only originals folder;
* by a hard link when an admin turned that on. That is one file with two names, and a program
  that writes into the book in the library writes into the original. So it is only done for
  formats CWA never writes into (HARD_LINK_FORMATS). The one thing that would is calibre
  replacing a file, and cps/library/writer.py separates the two first.

A hard link needs both folders inside one mount of the container.

cwa_shared_originals remembers by SHA-256 what became of each original, so a file is looked
at once. Standard library plus cwa_paths.
"""

import errno
import logging
import os
import shutil
import sqlite3
import time
from contextlib import closing
from typing import Callable, Dict, List, Optional, Tuple

import original_uploads
from cwa_paths import paths

log = logging.getLogger("cwa-originals")

CLONE, HARD, NONE = "clone", "hard", "none"
HARD_LINK_FORMATS = frozenset(
    "pdf djvu cbz cbr cb7 cbt cbc m4b m4a mp4 mp3 ogg opus flac wav aac wma aax aaxc".split())
SETTING = "hard_links"            # key in cwa_kept_originals_state
TEMP_SUFFIX = ".cwa-share"
SECONDS_PER_SCAN = 20.0
GIVE_UP_AFTER = 86400             # an original no book has the bytes of was converted, or its book deleted
_FICLONE = 0x40049409             # linux/fs.h
_CANNOT = {errno.EXDEV, errno.EOPNOTSUPP, errno.ENOTTY, errno.EINVAL, errno.ENOSYS, errno.EPERM, errno.EACCES,
           errno.EMLINK, errno.EROFS}


def _clone(source: str, target: str) -> None:
    import fcntl
    with open(source, "rb") as src, open(target, "xb") as out:
        fcntl.ioctl(out.fileno(), _FICLONE, src.fileno())


def _make(source: str, target: str, hard: bool) -> Optional[str]:
    """Create target with source's bytes without copying them. Returns how, or None when
    this file system can't."""
    for kind, call in ((CLONE, _clone), (HARD, os.link)):
        if kind == HARD and not hard:
            continue
        try:
            call(source, target)
            return kind
        except OSError as e:
            _remove(target)
            if e.errno not in _CANNOT:
                raise
    return None


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _setting(column: str):
    return paths._app_db_setting(column)


def books_dir() -> str:
    """Where the book files are: another folder than metadata.db's in a split library."""
    if _setting("config_calibre_split"):
        return _setting("config_calibre_split_dir") or paths.library_dir()
    return paths.library_dir()


def hard_link_problem(root: Optional[str] = None) -> Optional[str]:
    """Why hard links can't be made from the originals folder into the library: "other_mount",
    "not_allowed" or "no_library". None when they can, or when there is no file yet to try with."""
    root = root or paths.originals_dir()
    target_dir = books_dir()
    if not os.path.isdir(target_dir):
        return "no_library"
    sample = own = None
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        sample = next((os.path.join(dirpath, f) for f in files if not f.startswith(".")), None)
        if sample:
            break
    if sample is None:
        sample = own = os.path.join(root, f".cwa-link-test-{os.getpid()}")
        try:
            open(own, "x").close()
        except OSError as e:
            # A read-only mount is always another mount than the library's.
            return "other_mount" if e.errno == errno.EROFS else "not_allowed"
    target = os.path.join(target_dir, f".cwa-link-test-{os.getpid()}")
    try:
        os.link(sample, target)
    except OSError as e:
        return "other_mount" if e.errno in (errno.EXDEV, errno.EROFS) else "not_allowed"
    finally:
        _remove(target)
        if own:
            _remove(own)
    return None


# ── the records ───────────────────────────────────────────────────────────
def hard_links_on(con) -> bool:
    row = con.execute("SELECT value FROM cwa_kept_originals_state WHERE key = ?", (SETTING,)).fetchone()
    return bool(row) and row[0] == "1"


def set_hard_links(con, on: bool) -> None:
    con.execute("INSERT OR REPLACE INTO cwa_kept_originals_state(key, value) VALUES (?, ?)", (SETTING, "1" if on else "0"))
    if on:   # books imported before may be linked as well
        con.execute("DELETE FROM cwa_shared_originals WHERE kind = ?", (NONE,))


def totals(con) -> Tuple[int, int]:
    """(books that were given shared disk space, their bytes)"""
    count, size = con.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM cwa_shared_originals WHERE kind != ?",
                              (NONE,)).fetchone()
    return count, size


def _note(con, sha: str, kind: str, size: int) -> None:
    con.execute("INSERT OR REPLACE INTO cwa_shared_originals(sha256, kind, size) VALUES (?, ?, ?)", (sha, kind, size))


def _pending(con) -> List[sqlite3.Row]:
    return con.execute(
        "SELECT path, size, mtime_ns, sha256, CAST(strftime('%s', seen_at) AS INTEGER) AS seen FROM cwa_kept_originals o "
        "WHERE status = 'imported' AND copy_path = '' AND sha256 != '' "
        "AND NOT EXISTS (SELECT 1 FROM cwa_shared_originals s WHERE s.sha256 = o.sha256)").fetchall()


# ── finding the book ──────────────────────────────────────────────────────
def _stored_files(metadata_db: str, sizes: List[int]) -> Dict[Tuple[int, str], List[Tuple[int, str]]]:
    """{(size, FORMAT): [(book id, path below the books folder)]}"""
    found: Dict[Tuple[int, str], List[Tuple[int, str]]] = {}
    with closing(sqlite3.connect(f"file:{metadata_db}?mode=ro", uri=True, timeout=30)) as con:
        for start in range(0, len(sizes), 500):
            chunk = sizes[start:start + 500]
            for size, fmt, book_id, folder, name in con.execute(
                    "SELECT d.uncompressed_size, d.format, b.id, b.path, d.name FROM data d JOIN books b ON b.id = d.book "
                    f"WHERE d.uncompressed_size IN ({','.join('?' * len(chunk))})", chunk):
                found.setdefault((size, fmt.upper()), []).append(
                    (book_id, os.path.join(folder, f"{name}.{fmt.lower()}")))
    return found


def _key(st: os.stat_result) -> tuple:
    return st.st_ino, st.st_size, st.st_mtime_ns


def _share(source: str, row, stored: str, hard: bool, writer, hashes: Dict[tuple, str]) -> Optional[str]:
    """Replace one stored file. Returns how, or None when it can't or must not be. hashes keeps
    what was read already: many files can have one size, and each is compared with every original."""
    original, before = os.stat(source), os.stat(stored)
    if (original.st_size, original.st_mtime_ns) != (row["size"], row["mtime_ns"]):
        return None                      # the original has changed since
    if os.path.samestat(original, before):
        return HARD
    if hashes.get((stored, *_key(before)), row["sha256"]) != row["sha256"]:
        return None
    temp = stored + TEMP_SUFFIX
    _remove(temp)
    kind = _make(source, temp, hard)     # first, because it costs nothing where it can't work
    if kind is None:
        return None
    try:
        sha = hashes[(stored, *_key(before))] = original_uploads.sha256_file(stored)
        if sha != row["sha256"]:
            return None
        if kind == CLONE:                # a file of its own: as the library's was
            shutil.copystat(stored, temp)
            if os.geteuid() == 0:
                os.chown(temp, before.st_uid, before.st_gid)
        with writer.exclusive():         # no calibredb is renaming or replacing it now
            if _key(os.stat(stored)) != _key(before) or _key(os.stat(source)) != _key(original):
                return None
            os.replace(temp, stored)
            hashes[(stored, *_key(os.stat(stored)))] = sha
        return kind
    finally:
        _remove(temp)


def share_imported(con, root: str, stop: Callable[[], bool] = lambda: False,
                   seconds: float = SECONDS_PER_SCAN) -> int:
    """Go through the originals imported since last time. Returns how many books share now."""
    rows = _pending(con)
    if not rows or _setting("config_use_google_drive"):
        return 0
    from cwa_writer import WriterError, library_writer
    hard = hard_links_on(con)
    books, end, done, hashes = books_dir(), time.monotonic() + seconds, 0, {}
    writer = library_writer(books, dict(os.environ, CALIBRE_OVERRIDE_DATABASE_PATH=paths.metadata_db_path())
                            if books != paths.library_dir() else None)
    try:
        stored = _stored_files(paths.metadata_db_path(), sorted({row["size"] for row in rows}))
    except sqlite3.Error as e:
        log.warning("could not look for books that match their originals: %s", e)
        return 0
    for row in rows:
        if stop() or time.monotonic() >= end:
            break
        source = os.path.join(root, row["path"])
        fmt = os.path.splitext(row["path"])[1][1:].upper()
        kinds, tried_all = [], True
        for _book_id, rel in stored.get((row["size"], fmt), ()):
            try:
                kinds.append(_share(source, row, os.path.join(books, rel), hard and fmt.lower() in HARD_LINK_FORMATS,
                                    writer, hashes))
            except (OSError, WriterError) as e:
                tried_all = False
                log.warning("could not share the disk space of %s: %s", row["path"], e)
        kind = next((k for k in kinds if k), None)
        if kind:
            _note(con, row["sha256"], kind, row["size"])
            done += 1
        elif (kinds and tried_all) or time.time() - row["seen"] > GIVE_UP_AFTER:
            _note(con, row["sha256"], NONE, row["size"])
    if done:
        log.info("%s book(s) in the library now share their disk space with the original", done)
    return done
