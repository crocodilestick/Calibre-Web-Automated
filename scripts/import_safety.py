# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Imports that a crash or a power cut interrupts lose no book and add none twice.

* set_aside(), settle(), recover(): calibre and shutil leave it to the system when a book is
  really written, which takes up to half a minute, and a power cut in between left an empty
  book, with the ingest file gone. Waiting for a busy hard disk makes imports several times
  slower, so an imported file moves to a hidden folder in the ingest folder instead, and the
  worker deletes it there once its book is on the disk. After a power cut the worker checks
  the books of the files still there and gives back those that didn't make it.
* note() and unfinished(): calibredb add can't mark a book as this file's. So the highest
  book id is noted first, and when the same file comes again after a crash, a newer book with
  exactly its bytes, that no other import finished, is the one it became. A conversion never
  gives the same bytes twice, so the note also holds what each try was about to add. Batches
  give each book a uuid (cwa_ingest_batch.ingest_uuid) and note that.

Standard library plus cwa_paths. Whatever goes wrong here, the import goes on as it would
without; only a disk that reports a write error keeps the ingest file.
"""

import ctypes
import errno
import filecmp
import functools
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional

import original_uploads
from cwa_paths import paths

# What a disk that can't store the book says. Anything else means that the file system has no
# fsync (some network shares), or that the file has moved on: nothing to wait for.
_WRITE_ERRORS = {errno.EIO, errno.ENOSPC, errno.EDQUOT}
_AT_ONCE = 8                      # a disk writes several waiting files in one go
_MANY = 10                        # files; from here on one syncfs is quicker, on a hard disk ten times

ASIDE = ".cwa_imported"           # in the ingest folder: a rename there costs nothing
_ASIDE_SUFFIX = ".imported"       # no format's, so no watcher takes the file for a new book
_SETTLE_AFTER = 40.0              # seconds without an import; by then most is written anyway
_SETTLE_AT_LAST = 600.0           # during a long import, so that its files don't pile up
_LOOK_AGAIN = 3.0
_SETTLER = "CWA_IMPORTS_SETTLED"  # set by the worker that empties the folder
_MANIFEST = ".cwa.json"


class Unfinished(NamedTuple):
    book_id: int
    damaged: bool                 # its file or cover is cut short or missing
    stub: bool = False            # calibredb was cut off before it wrote more than the title


# ── on the disk ───────────────────────────────────────────────────────────
def fsync(path: str) -> bool:
    """Wait until a file or folder is on the disk. False when the disk reports an error."""
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as e:
        if e.errno in _WRITE_ERRORS:
            print(f"[import-safety] {path} could not be written to the disk: {e}", flush=True)
            return False
    return True


def _sync_file_system(folder: str) -> Optional[bool]:
    """Wait until everything written to the folder's file system is on the disk. None when that
    can't be asked for here: a FUSE file system (mergerfs, Unraid's shares) says yes and does
    nothing, while it does pass on an fsync."""
    try:
        device = os.stat(folder).st_dev
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                about, _, kind = line.partition(" - ")
                if about.split()[2] == f"{os.major(device)}:{os.minor(device)}" and kind.startswith("fuse"):
                    return None
        syncfs = ctypes.CDLL(None, use_errno=True).syncfs
        fd = os.open(folder, os.O_RDONLY)
        try:
            if syncfs(fd) == 0:
                return True
            error = ctypes.get_errno()
        finally:
            os.close(fd)
    except (OSError, AttributeError, IndexError):
        return None
    if error not in _WRITE_ERRORS:
        return None
    print(f"[import-safety] {folder} could not be written to the disk: {os.strerror(error)}", flush=True)
    return False


def on_disk(book_ids: Iterable[int], metadata_db: str, books_dir: str) -> bool:
    """Wait until these books, their files and their rows, are on the disk. False when the disk
    reports an error: then the ingest file has to stay."""
    ids = sorted({int(i) for i in book_ids if i is not None})
    if not ids:
        return True
    files, folders = set(), set()
    try:
        with closing(_library(metadata_db)) as con:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                for folder, name, fmt in con.execute(
                        "SELECT b.path, d.name, d.format FROM books b LEFT JOIN data d ON d.book = b.id "
                        f"WHERE b.id IN ({','.join('?' * len(chunk))})", chunk):
                    folder = os.path.join(books_dir, folder)
                    folders.update((folder, os.path.dirname(folder)))
                    files.add(os.path.join(folder, "cover.jpg"))
                    if name and fmt:
                        files.add(os.path.join(folder, f"{name}.{fmt.lower()}"))
    except (sqlite3.Error, OSError) as e:
        print(f"[import-safety] could not look up the imported book(s): {e}", flush=True)
        return True
    # The rows are in the -wal until SQLite moves them. SQLite takes no locks on that file; on
    # metadata.db it does, and closing it here would drop those of this process's connections.
    waits = [*sorted(files), *sorted(folders), metadata_db + "-wal"]
    if len(files) >= _MANY:
        done = [_sync_file_system(folder) for folder in {books_dir, os.path.dirname(metadata_db)}]
        if None not in done:
            return all(done)
    with ThreadPoolExecutor(_AT_ONCE) as pool:
        return all(list(pool.map(fsync, waits)))


def gone(ingest_files: Iterable[str]) -> None:
    """Call after ingest files were deleted or moved: a power cut must not bring them back, as
    they would be imported again."""
    folders = set()
    for path in ingest_files:
        folder = os.path.dirname(path)
        while folder != os.path.dirname(folder) and not os.path.isdir(folder):    # an empty one went too
            folder = os.path.dirname(folder)
        folders.add(folder)
    for folder in folders:
        fsync(folder)


# ── what is being imported ────────────────────────────────────────────────
def _notes_dir() -> str:
    return os.path.join(paths.config_dir(), ".cwa_unfinished_imports")


def _note_file(path: str) -> str:
    return os.path.join(_notes_dir(), hashlib.sha256(os.fsencode(path)).hexdigest()[:32] + ".json")


def _library(metadata_db: str):
    def connect(mode: str):
        con = sqlite3.connect(f"file:{metadata_db}?mode={mode}", uri=True, timeout=30)
        try:
            con.execute("SELECT 1 FROM sqlite_master").fetchone()
            return con
        except sqlite3.Error:
            con.close()
            raise
    try:
        return connect("ro")
    except sqlite3.OperationalError:
        # calibredb was killed while it wrote. Opening the library for writing undoes the half
        # that it wrote, as calibre itself would.
        connect("rw").close()
        return connect("ro")


@functools.lru_cache(maxsize=1)
def _boot() -> str:
    """Changes with every start of the machine, not of the container. Empty when unknown."""
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
            return f.read().strip().replace("-", "")[:12]
    except OSError:
        return ""


def _read(file: str) -> Optional[dict]:
    try:
        with open(file, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write(file: str, data: dict) -> None:
    """Not waited for, as a busy hard disk takes seconds: the disk gets the note before the book
    that is written next, and at worst that book comes in twice."""
    os.makedirs(_notes_dir(), exist_ok=True)
    with open(file + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(file + ".tmp", file)
    threading.Thread(target=lambda: fsync(file) and fsync(_notes_dir()), name="note-to-disk").start()


def _about(path: str) -> dict:
    """The file as it is now, with its manifest: that is gone before the file is."""
    st = os.stat(path)
    about = {"path": path, "size": st.st_size, "mtime_ns": st.st_mtime_ns}
    try:
        with open(path + _MANIFEST, encoding="utf-8") as f:
            about["manifest"] = f.read()
    except (OSError, ValueError):
        pass
    return about


def _is_there(about: dict) -> bool:
    """Whether the noted file is (still, or again) in the ingest folder."""
    try:
        st = os.stat(about["path"])
        return (about["size"], about["mtime_ns"]) == (st.st_size, st.st_mtime_ns)
    except (OSError, KeyError, TypeError):
        return False


def noted(path: str) -> Optional[dict]:
    """The note about an earlier import of exactly this file that was cut off."""
    data = _read(_note_file(path))
    return data if data and data.get("path") == path and _is_there(data) else None


def _made_before(note_of_path: dict) -> Dict[str, int]:
    """{SHA-256: size} of the files that earlier tries made of the ingest file."""
    made = note_of_path.get("made")
    return made if isinstance(made, dict) else {}


def note(path: str, metadata_db: str, made: Optional[str] = None) -> None:
    """Call right before the ingest file ``path`` is added to the library. ``made`` is the file
    that goes in when that isn't ``path`` itself: a conversion, or one that the Kindle fixer wrote."""
    # From a try that was cut off: its book, if any, is above the id noted then.
    data = noted(path)
    if data and not made:
        return
    try:
        new = {original_uploads.sha256_file(made): os.path.getsize(made)} if made else {}
        if data:
            _write(_note_file(path), {**data, "made": {**_made_before(data), **new}})
            return
        with closing(_library(metadata_db)) as con:
            highest = con.execute("SELECT COALESCE(MAX(id), 0) FROM books").fetchone()[0]
            library = original_uploads.library_uuid(con)
        _write(_note_file(path), {**_about(path), "after": highest, "library": library, "made": new})
    except (OSError, ValueError, sqlite3.Error) as e:
        print(f"[import-safety] could not note the import of {os.path.basename(path)}: {e}", flush=True)


def cut_off(path: str, metadata_db: str) -> int:
    """Call when the system ended calibre while it converted or added ``path``. How often that
    has happened to this file, 0 when it can't be remembered."""
    note(path, metadata_db)
    data = noted(path)
    if not data:
        return 0
    try:
        times = int(data.get("cut_off") or 0) + 1
        _write(_note_file(path), {**data, "cut_off": times})
        return times
    except (OSError, ValueError, TypeError) as e:
        print(f"[import-safety] could not note the import of {os.path.basename(path)}: {e}", flush=True)
        return 0


def note_batch(files: Dict[str, str]) -> None:
    """Call right before a batch is added: the uuid that each ingest file's book gets."""
    try:
        about = []
        for path, marker in files.items():
            about.append({**_about(path), "uuid": marker})
        _write(os.path.join(_notes_dir(), f"batch-{uuid.uuid4().hex}.json"), {"boot": _boot(), "files": about})
    except (OSError, ValueError) as e:
        print(f"[import-safety] could not note the import of {len(files)} file(s): {e}", flush=True)


def forget(path: str) -> None:
    """Call once ``path`` has left the ingest folder for good."""
    try:
        os.remove(_note_file(path))
    except OSError:
        pass


def _all_notes() -> Dict[str, List[dict]]:
    """{note file: what it says about each ingest file}."""
    try:
        names = [name for name in os.listdir(_notes_dir()) if name.endswith(".json")]
    except OSError:
        return {}
    notes = {}
    for name in names:
        data = _read(os.path.join(_notes_dir(), name)) or {}
        files = data.get("files") if name.startswith("batch-") else [data]
        notes[os.path.join(_notes_dir(), name)] = [f for f in files or [] if isinstance(f, dict) and f.get("path")]
    return notes


def _forget_the_gone(root: str) -> None:
    """Drop the notes whose files have all left the ingest folder, also the hidden one in it."""
    # The notes first: a file set aside in between is then still seen, at one place or the other.
    notes = _all_notes()
    there = {file: any(_is_there(f) for f in files) for file, files in notes.items()}
    aside = {entry.original for entry in _set_aside(root)}
    for file, files in notes.items():
        if not there[file] and not any(f["path"] in aside for f in files):
            gone(f["path"] for f in files)
            try:
                os.remove(file)
            except OSError:
                pass


def unfinished(path: str, staged: str, fmt: str, metadata_db: str, books_dir: str,
               title_of: Optional[Callable[[], str]] = None) -> Optional[Unfinished]:
    """The book that an interrupted import already made of ``path``, or None. ``staged`` is the
    file about to be added, ``title_of`` gives the title that calibre would give it."""
    data = noted(path)
    if not data:
        return None
    try:
        made = _made_before(data)
        sizes = sorted({os.path.getsize(staged), *made.values()})
        with closing(_library(metadata_db)) as con:
            if data.get("book"):         # recover() found it by its uuid or its number
                state = _state(con, books_dir, int(data["book"]))
                return None if state is None else Unfinished(int(data["book"]), not state)
            library = original_uploads.library_uuid(con)
            if data.get("library") != library:
                return None
            rows = con.execute(
                "SELECT b.id, b.uuid, b.title, b.path, b.has_cover, d.name, d.uncompressed_size "
                "FROM books b LEFT JOIN data d ON d.book = b.id WHERE b.id > ? AND (d.book IS NULL OR "
                f"(d.format = ? AND d.uncompressed_size IN ({','.join('?' * len(sizes))}))) ORDER BY b.id",
                (int(data["after"]), fmt.upper(), *sizes)).fetchall()
        stub = None
        titles = {os.path.splitext(os.path.basename(staged))[0]}
        damaged = []
        for book_id, book_uuid, title, folder, has_cover, name, size in rows:
            if _finished_elsewhere(library, book_id, book_uuid, os.path.basename(path)):
                continue
            if not folder:                # of no use to anyone, so the first may go, even another file's
                stub = stub or Unfinished(int(book_id), True, stub=True)
                continue
            stored = os.path.join(books_dir, folder, f"{name}.{fmt.lower()}")
            if name and os.path.isfile(stored) and os.path.getsize(stored) == size:
                filecmp.clear_cache()
                if filecmp.cmp(staged, stored, shallow=False) or (
                        size in made.values() and original_uploads.sha256_file(stored) in made):
                    return Unfinished(int(book_id), _cover_is_lost(os.path.dirname(stored), has_cover))
                continue
            damaged.append((int(book_id), title, os.path.join(books_dir, folder)))
        # A damaged book is this file's when it holds the start of it, or has its title. Any other
        # may be another file's, or one that somebody added by hand.
        if damaged and title_of:
            titles.add(title_of())
        for book_id, title, folder in damaged:
            if title in titles or _holds_the_start(folder, fmt, staged):
                return Unfinished(book_id, True)
        return stub
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as e:
        print(f"[import-safety] could not look for an interrupted import of {os.path.basename(path)}: {e}", flush=True)
        return None


class NotAStub(Exception):
    pass


def check_stub(book_id: int, metadata_db: str) -> None:
    """Call with the library lock held, as another import may have been about to finish the book."""
    with closing(_library(metadata_db)) as con:
        if not con.execute("SELECT 1 FROM books WHERE id = ? AND path = '' AND id NOT IN (SELECT book FROM data)",
                           (book_id,)).fetchone():
            raise NotAStub(book_id)


def _holds_the_start(folder: str, fmt: str, staged: str) -> bool:
    try:
        parts = [e.path for e in os.scandir(folder) if e.name.lower().endswith("." + fmt.lower()) and e.stat().st_size]
    except OSError:
        return False
    for part in parts:
        with open(part, "rb") as a, open(staged, "rb") as b:
            while True:
                got = a.read(1 << 20)
                if not got:
                    return True
                if got != b.read(len(got)):
                    break
    return False


def _finished_elsewhere(library: str, book_id: int, book_uuid: str, filename: str) -> bool:
    """Whether another file's import made this book: every finished import is recorded with its file name."""
    with closing(sqlite3.connect(paths.cwa_db_path(), timeout=10)) as con:
        names = [name for (name,) in con.execute(
            "SELECT filename FROM cwa_original_uploads WHERE library_uuid = ? AND book_id = ? AND book_uuid = ?",
            (library, book_id, book_uuid))]
    return bool(names) and filename not in names


# ── imported files, until their books are on the disk ─────────────────────
class _Aside(NamedTuple):
    folder: str                   # <ingest>/.cwa_imported/<boot>-<time>-<book ids>-<random>
    boot: str
    since: float
    book_ids: List[int]
    file: str                     # where it is now
    original: str                 # where it was


def _set_aside(root: str) -> List[_Aside]:
    found = []
    try:
        names = os.listdir(os.path.join(root, ASIDE))
    except OSError:
        return found
    for name in names:
        folder = os.path.join(root, ASIDE, name)
        try:
            boot, since, ids, _ = name.split("-")
            book_ids = [int(i) for i in ids.split("_")]
            for at, _dirs, files in os.walk(folder):
                for file in files:
                    if file.endswith(_ASIDE_SUFFIX):
                        file = os.path.join(at, file)
                        original = os.path.join(root, os.path.relpath(file, folder)[:-len(_ASIDE_SUFFIX)])
                        found.append(_Aside(folder, boot, float(since), book_ids, file, original))
        except ValueError:
            continue
    return found


def _set_aside_since(root: str, boot: str) -> List[float]:
    """When files were set aside since the machine started, from the folder names alone: looking
    into thousands of folders every few seconds slowed a big import down."""
    try:
        names = [name.split("-") for name in os.listdir(os.path.join(root, ASIDE))]
    except OSError:
        return []
    return [float(name[1]) for name in names if len(name) == 4 and name[0] == boot and name[1].isdigit()]


def set_aside(path: str, book_ids: Iterable[int], root: str) -> bool:
    """Take an imported file out of the ingest folder without waiting for the disk. False when
    it is still there: wait with on_disk() before deleting it."""
    ids = sorted({int(i) for i in book_ids if i is not None})
    inside = os.path.relpath(path, root)
    if not ids or not os.environ.get(_SETTLER) or inside.startswith(os.pardir):
        return False
    folder = os.path.join(root, ASIDE, f"{_boot()}-{int(time.time())}-{'_'.join(map(str, ids))}-{uuid.uuid4().hex[:8]}")
    target = os.path.join(folder, inside + _ASIDE_SUFFIX)
    try:
        os.makedirs(os.path.dirname(target))
        os.rename(path, target)
        return True
    except OSError:                   # a folder mounted into the ingest folder, too long a name
        shutil.rmtree(folder, ignore_errors=True)
        return False


def settle(root: str, metadata_db: str, books_dir: str, after: float = _SETTLE_AFTER) -> bool:
    """Delete the files set aside whose books are on the disk by now. False when the disk
    reports an error or the library can't be read; they stay then."""
    boot, now = _boot(), time.time()
    ages = [now - since for since in _set_aside_since(root, boot)]
    if ages and 0 <= min(ages) < after and max(ages) < _SETTLE_AT_LAST:
        return True                   # books are still coming in: a busy disk has enough to do
    waiting = [e for e in _set_aside(root) if e.boot == boot]
    if waiting:
        if not on_disk({i for e in waiting for i in e.book_ids}, metadata_db, books_dir):
            return False
        try:
            waiting = _without_the_lost(waiting, metadata_db, books_dir)
        except (OSError, sqlite3.Error) as error:
            print(f"[import-safety] could not check the imported books: {error}", flush=True)
            return False
        # The moves too, or a power cut could bring a file back to where it was.
        gone([e.original for e in waiting] + [e.folder for e in waiting])
        for e in waiting:
            shutil.rmtree(e.folder, ignore_errors=True)
    _forget_the_gone(root)
    try:
        for name in os.listdir(os.path.join(root, ASIDE)):       # a kill before the move left it empty
            folder = os.path.join(root, ASIDE, name)
            if time.time() - os.stat(folder).st_mtime > after and not any(files for _at, _dirs, files in os.walk(folder)):
                shutil.rmtree(folder, ignore_errors=True)
        os.rmdir(os.path.join(root, ASIDE))
    except OSError:
        pass
    return True


def _without_the_lost(waiting: List[_Aside], metadata_db: str, books_dir: str) -> List[_Aside]:
    """A NAS can lose power while this machine runs on: give back the files whose books are empty
    or missing now. Only those, as a book that was edited since can be smaller than it was. And
    only once: a file whose book is lost again goes to the failed imports."""
    def lost(entries: List[_Aside]) -> List[_Aside]:
        with closing(_library(metadata_db)) as con:
            return [e for e in entries if any(_is_lost(con, books_dir, i) for i in e.book_ids)]
    found = lost(waiting)
    if found:
        time.sleep(_LOOK_AGAIN)   # an edit that moves the book's folder looks the same
        found = lost(found)
    if found and not os.listdir(books_dir):
        raise OSError(f"{books_dir} is empty")        # its disk or share isn't there right now
    about = {f["path"]: f for files in _all_notes().values() for f in files} if found else {}
    for e in found:
        if "book" in (about.get(e.original) or {}):
            _to_failed(e)
        else:
            _back_to_ingest(e, about, e.book_ids)
    return [e for e in waiting if e not in found]


def _to_failed(e: _Aside) -> None:
    folder = paths.processed_books_dir("failed")
    os.makedirs(folder, exist_ok=True)
    kept = _free_name(os.path.join(folder, os.path.basename(e.original)))
    shutil.move(e.file, kept)
    shutil.rmtree(e.folder, ignore_errors=True)
    forget(e.original)
    print(f"[import-safety] {os.path.basename(e.original)} was imported twice and its book is missing or empty "
          f"again; the file is kept as {kept}", flush=True)


def _is_lost(con, books_dir: str, book_id: int) -> bool:
    for folder, name, fmt in con.execute("SELECT b.path, d.name, d.format FROM books b JOIN data d ON d.book = b.id "
                                         "WHERE b.id = ?", (book_id,)).fetchall():
        try:
            # opened, because a share answers a plain question from what it remembers
            with open(os.path.join(books_dir, folder, f"{name}.{fmt.lower()}"), "rb") as f:
                if os.fstat(f.fileno()).st_size == 0:
                    return True
        except FileNotFoundError:
            return True
    return False


def _cover_is_lost(folder: str, has_cover) -> bool:
    try:
        return bool(has_cover) and os.path.getsize(os.path.join(folder, "cover.jpg")) == 0
    except OSError:
        return True


def restore_cover(book_id: int, book_file: str, metadata_db: str, books_dir: str, env: Optional[dict] = None) -> None:
    """Give a damaged book the cover of its file again. Without one the web app draws it."""
    try:
        with closing(_library(metadata_db)) as con:
            row = con.execute("SELECT path, has_cover FROM books WHERE id = ?", (book_id,)).fetchone()
        folder = os.path.join(books_dir, row[0]) if row else ""
        if not row or not _cover_is_lost(folder, row[1]):
            return
        new = os.path.join(folder, "cover.jpg.new")
        subprocess.run([paths.calibre_bin("ebook-meta"), book_file, "--get-cover", new], env=env, timeout=120,
                       check=False, stdout=subprocess.DEVNULL)
        if os.path.exists(new) and os.path.getsize(new):
            os.replace(new, os.path.join(folder, "cover.jpg"))
        else:
            for name in ("cover.jpg", "cover.jpg.new"):
                if os.path.exists(os.path.join(folder, name)):
                    os.remove(os.path.join(folder, name))
    except (OSError, sqlite3.Error, subprocess.SubprocessError) as e:
        print(f"[import-safety] could not restore the cover of book {book_id}: {e}", flush=True)


def _state(con, books_dir: str, book_id: int) -> Optional[bool]:
    """None when the library doesn't have the book, else whether all its files are whole."""
    rows = con.execute("SELECT b.path, b.has_cover, d.name, d.format, d.uncompressed_size FROM books b "
                       "LEFT JOIN data d ON d.book = b.id WHERE b.id = ?", (book_id,)).fetchall()
    if not rows:
        return None
    if _cover_is_lost(os.path.join(books_dir, rows[0][0]), rows[0][1]):
        return False
    for folder, _has_cover, name, fmt, size in rows:
        try:
            if not name or os.path.getsize(os.path.join(books_dir, folder, f"{name}.{fmt.lower()}")) < (size or 1):
                return False
        except OSError:
            return False
    return True


def recover(root: str, metadata_db: str, books_dir: str) -> None:
    """Call when the worker starts, before it looks for books. After a restart of the machine,
    give back every ingest file whose book didn't reach the disk, and link files that came back
    to the books they already are."""
    boot = _boot()
    notes = _all_notes()
    about = {f["path"]: f for files in notes.values() for f in files}
    old = [e for e in _set_aside(root) if e.boot != boot]
    batches = [f for f in notes if os.path.basename(f).startswith("batch-") and (_read(f) or {}).get("boot") != boot]
    if not old and not batches:
        return
    with closing(_library(metadata_db)) as con:
        for e in old:
            states = [_state(con, books_dir, i) for i in e.book_ids]
            if all(states):
                rest = os.path.basename(e.folder).split("-", 1)[1]
                os.rename(e.folder, os.path.join(root, ASIDE, f"{boot}-{rest}"))   # settle() deletes it
            else:
                _back_to_ingest(e, about, [i for i, state in zip(e.book_ids, states) if state is not None])
        for file in batches:
            for f in notes[file]:
                if _is_there(f) and not noted(f["path"]):
                    row = con.execute("SELECT id FROM books WHERE uuid = ?", (f.get("uuid"),)).fetchone()
                    _give_back(f["path"], f, row[0] if row else None)
            os.remove(file)


def _free_name(path: str) -> str:
    while os.path.lexists(path):
        stem, ext = os.path.splitext(path)
        path = f"{stem} (2){ext}"
    return path


def _back_to_ingest(e: _Aside, about: Dict[str, dict], books: List[int]) -> None:
    """``books``: those of the file that are in the library, damaged."""
    path = _free_name(e.original)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    os.rename(e.file, path)
    os.utime(path)                    # the watcher passes over a file that looks like the one it had
    shutil.rmtree(e.folder, ignore_errors=True)
    print(f"[import-safety] {os.path.basename(path)} is imported again: its book didn't reach the disk", flush=True)
    _give_back(path, about.get(e.original) or {}, books[0] if len(books) == 1 else None)


def _give_back(path: str, about: dict, book_id: Optional[int]) -> None:
    """The manifest beside the file again, and a note of the book that it already is."""
    if about.get("manifest") and not os.path.exists(path + _MANIFEST):
        with open(path + _MANIFEST, "w", encoding="utf-8") as f:
            f.write(about["manifest"])
    if book_id is not None:
        _write(_note_file(path), {**_about(path), "book": book_id})
    else:
        forget(path)


def service(worker, root: str, metadata_db: Callable[[], str], books_dir: Callable[[], str]) -> None:
    """The worker's thread that deletes imported files. Two functions, as the library can move
    while the worker runs."""
    os.environ[_SETTLER] = "1"        # also for the processes that import single files
    wait = 5.0
    while not worker.stop_event.wait(wait):
        wait = 5.0 if settle(root, metadata_db(), books_dir()) else 60.0
