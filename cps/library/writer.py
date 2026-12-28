# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The single way to write to the calibre library.

Today eight places change metadata.db: the web app through SQLAlchemy and seven scripts
through calibredb. They fight over SQLite's lock ("database is locked", failed exports,
#1082, #1256) and each re-implements part of calibre's rules. Everything that writes goes
through a LibraryWriter instead:

* CalibredbWriter (this file) runs calibredb, one command at a time per library across
  every process (an flock on a lock file), with a deadline that kills calibredb's whole
  process group, and errors that say whether a retry makes sense.
* CacheWriter keeps calibre's own library engine open in a long-lived helper process
  (calibre_helper.py) and adds books in batches, one transaction each.

Callers depend only on LibraryWriter, so swapping the implementation changes no caller.
Standard library only: the background worker imports this without loading Flask.
"""

from __future__ import annotations

import contextlib
import fcntl
import functools
import hashlib
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Protocol, Sequence

AUTOMERGE_MODES = ("ignore", "overwrite", "new_record")

DEFAULT_TIMEOUT = 300.0      # seconds for one calibredb command
DEFAULT_LOCK_WAIT = 600.0    # seconds to wait for another writer to finish
# The web app saves edits straight to metadata.db, outside the lock below, so calibredb can
# still find it locked. Commands that only read try again after these waits (seconds).
READ_RETRY_WAITS = (1.0, 3.0, 6.0)

_BUSY_PATTERNS = ("database is locked", "database table is locked", "another calibre program",
                  "is being used by another")
_IDS_PATTERN = re.compile(r"(?:Added|Merged|Updated) book ids?:\s*([0-9,\s]+)", re.IGNORECASE)


class WriterError(Exception):
    """A write did not happen.

    busy: the library was locked by someone else; retrying later is reasonable.
    timed_out: the command ran past its deadline and was killed.
    """

    def __init__(self, message: str, *, busy: bool = False, timed_out: bool = False,
                 returncode: Optional[int] = None, output: str = ""):
        super().__init__(message)
        self.busy = busy
        self.timed_out = timed_out
        self.returncode = returncode
        self.output = output

    @property
    def retryable(self) -> bool:
        return self.busy or self.timed_out


@dataclass
class AddResult:
    book_ids: List[int] = field(default_factory=list)
    output: str = ""


class LibraryWriter(Protocol):
    """Every change to the calibre library goes through one of these."""

    def add_book(self, path: os.PathLike | str, *, automerge: str = "ignore",
                 title: Optional[str] = None, authors: Optional[str] = None,
                 tags: Optional[str] = None, series: Optional[str] = None,
                 series_index: Optional[str] = None, languages: Optional[str] = None,
                 cover: Optional[str] = None, identifiers: Sequence[str] = (),
                 timeout: float = DEFAULT_TIMEOUT) -> AddResult:
        """Add a book file as a new record (or merge it, per automerge). Returns the ids.
        identifiers are "type:value" strings."""

    def add_folder(self, path: os.PathLike | str, *, timeout: float = DEFAULT_TIMEOUT) -> AddResult:
        """Add a folder holding one book (its files, cover and metadata.opf) as a new record,
        also when the library already has the title."""

    def add_format(self, book_id: int, path: os.PathLike | str, *, replace: bool = True,
                   timeout: float = DEFAULT_TIMEOUT) -> None:
        """Attach a format file to an existing book."""

    def set_metadata(self, book_id: int, fields: Dict[str, str], *,
                     timeout: float = DEFAULT_TIMEOUT) -> None:
        """Set metadata fields by calibre field name, e.g. {"title": "Dune", "tags": "a,b"}."""

    def remove_books(self, book_ids: Sequence[int], *, permanent: bool = False,
                     timeout: float = DEFAULT_TIMEOUT,
                     before: Optional[Callable[[], None]] = None) -> None:
        """Remove books (to calibre's trash unless permanent). ``before`` runs with the library
        lock held already; when it raises, nothing is removed."""

    def export_opf(self, book_id: int, to_dir: os.PathLike | str, *,
                   timeout: float = DEFAULT_TIMEOUT) -> Path:
        """Write the book's metadata.opf (and files) into to_dir and return the .opf path."""

    def list_formats(self, *, paths: bool = False,
                     timeout: float = DEFAULT_TIMEOUT) -> Dict[int, List[str]]:
        """Map every book id to its format names (upper case), or with paths, its files."""

    def show_metadata_opf(self, book_id: int, *, timeout: float = DEFAULT_TIMEOUT) -> bytes:
        """The book's metadata as an OPF document."""

    def exclusive(self):
        """Context manager: hold the library lock for a raw write outside this interface."""

    def add_books(self, items: Sequence[dict], *, automerge: str = "ignore",
                  timeout: float = DEFAULT_TIMEOUT, stamp_now: bool = True) -> List[dict]:
        """Add many books. New records get timestamp = now (UTC); with stamp_now, so do
        existing books that automerge merged a format into. items are dicts: path, fmt, title, authors (list), tags (list),
        series, series_index, publisher, pubdate (ISO), languages, identifiers (dict),
        comments, cover_path. One result per item, in order: {"book_id": n}, with
        "merged": True or "duplicate": True when automerge matched an existing book, or
        {"error": "..."} for an item that could not be added (the others still are)."""


def library_db_path(library_dir: os.PathLike | str, env: Optional[Dict[str, str]] = None) -> Path:
    """The metadata.db calibre opens for library_dir: CALIBRE_OVERRIDE_DATABASE_PATH when
    set (split library: books in one folder, metadata.db in another), else the folder's own."""
    override = (os.environ if env is None else env).get("CALIBRE_OVERRIDE_DATABASE_PATH")
    return Path(override) if override else Path(library_dir) / "metadata.db"


def _library_lock_path(db_path: Path, lock_dir: Optional[Path]) -> Path:
    # One lock per metadata.db, shared by every process on this machine. Keyed on the
    # database, not the books folder: with a split library the ingest scripts name the
    # books folder and the worker names the database folder, and both must meet here.
    digest = hashlib.sha1(str(db_path.resolve()).encode("utf-8")).hexdigest()[:16]
    base = Path(lock_dir) if lock_dir else Path(tempfile.gettempdir())
    return base / f"cwa-library-writer-{digest}.lock"


# -- a metadata.db swapped for another file while CWA runs -----------------------------------
# A sync tool writes a new metadata.db and renames it over the old one. The old file's -wal
# stays behind, and SQLite finds that by name: the next connection lays the old file's last
# changes over the new file and later writes them into it, which damages it. So every process
# checks before it opens the library, and removes the -wal that belongs to the old file.
def _file_id(path: str) -> Optional[List[int]]:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return [st.st_dev, st.st_ino]


def _db_files_note(db_path: str) -> str:
    digest = hashlib.sha1(db_path.encode("utf-8")).hexdigest()[:16]
    return os.path.join(tempfile.gettempdir(), f"cwa-library-files-{digest}.json")


def _read_note(note: str) -> dict:
    try:
        with open(note, encoding="ascii") as f:
            found = json.load(f)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_note(note: str, files: dict) -> None:
    partial = f"{note}.{os.getpid()}.{threading.get_ident()}"
    with open(partial, "w", encoding="ascii") as f:
        json.dump(files, f)
    os.replace(partial, note)


def remember_db_files(db_path: os.PathLike | str) -> None:
    """Note which metadata.db and -wal belong together. The web app calls this while it has
    the library open."""
    db_path = os.path.realpath(db_path)
    files = {"db": _file_id(db_path), "wal": _file_id(db_path + "-wal")}
    note = _db_files_note(db_path)
    if files["db"] and files["wal"] and _read_note(note) != files:
        with contextlib.suppress(OSError):
            _write_note(note, files)


def _open_somewhere_but_deleted(path: str) -> bool:
    """Whether a process still has the file open that used to have this name."""
    gone = path + " (deleted)"
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            continue
        for fd in fds:
            with contextlib.suppress(OSError):
                if os.readlink(f"/proc/{pid}/fd/{fd}") == gone:
                    return True
    return False


def drop_wal_of_replaced_db(db_path: os.PathLike | str) -> bool:
    """Remove the -wal and -shm of a metadata.db that is gone, before the file now in its place
    is opened. Only the very -wal that was noted with the old file goes, and only when the old
    file is seen to be deleted: inode numbers alone can change on some network shares."""
    db_path = os.path.realpath(db_path)
    note = _db_files_note(db_path)

    def left_behind() -> bool:
        noted, db = _read_note(note), _file_id(db_path)
        return bool(noted.get("wal") and db and noted.get("db") != db
                    and noted["wal"] == _file_id(db_path + "-wal"))

    try:
        if not left_behind() or not _open_somewhere_but_deleted(db_path):
            return False
        with open(note + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not left_behind():  # another process was first
                return False
            for suffix in ("-wal", "-shm"):
                with contextlib.suppress(FileNotFoundError):
                    os.remove(db_path + suffix)
            _write_note(note, {})  # a new -wal may get the old one's inode number
        _warn("metadata.db was replaced by another file; removed the old file's -wal")
        return True
    except OSError as ex:
        _warn(f"could not check whether metadata.db was replaced: {ex}")
        return False


class CalibredbWriter:
    """LibraryWriter that runs calibredb, serialised per library across processes."""

    def __init__(self, library_dir: os.PathLike | str, *, calibredb: Optional[str] = None,
                 env: Optional[Dict[str, str]] = None, lock_dir: Optional[os.PathLike | str] = None,
                 lock_wait: float = DEFAULT_LOCK_WAIT):
        self.library_dir = Path(library_dir)
        self.calibredb = calibredb or _calibre_tool("calibredb")
        self.env = _calibre_env(os.environ if env is None else env)
        self.lock_path = _library_lock_path(library_db_path(self.library_dir, self.env),
                                            Path(lock_dir) if lock_dir else None)
        self.lock_wait = lock_wait
        self._thread_lock = threading.Lock()  # flock is per process; this covers threads

    # -- serialisation -------------------------------------------------------------------
    @contextlib.contextmanager
    def _exclusive(self) -> Iterator[None]:
        deadline = time.monotonic() + self.lock_wait
        if not self._thread_lock.acquire(timeout=self.lock_wait):
            raise WriterError("Another write to this library is still running", busy=True)
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.lock_path, "a+") as handle:
                while True:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise WriterError("Another process is still writing to this library",
                                              busy=True)
                        time.sleep(0.05)
                try:
                    drop_wal_of_replaced_db(library_db_path(self.library_dir, self.env))
                    yield
                finally:
                    fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            self._thread_lock.release()

    def exclusive(self):
        """Hold the library lock for a write that does not go through this class (a raw
        SQL fix-up on metadata.db). Raises WriterError(busy=True) after lock_wait."""
        return self._exclusive()

    # -- running calibredb ----------------------------------------------------------------
    def _run(self, args: Sequence[str], timeout: float, before: Optional[Callable[[], None]] = None) -> str:
        """Run calibredb. ``before`` is called first, with the library lock held already."""
        command = [self.calibredb, *args, "--with-library", str(self.library_dir)]
        with self._exclusive():
            if before:
                before()
            try:
                process = subprocess.Popen(command, env=self.env, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, text=True,
                                           encoding="utf-8", errors="replace",
                                           start_new_session=True)
            except OSError as ex:
                raise WriterError(f"Could not start calibredb: {ex}") from ex
            try:
                output, _ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_group(process)
                output, _ = process.communicate()
                raise WriterError(f"calibredb {args[0]} ran past {timeout:g}s and was stopped",
                                  timed_out=True, output=output or "")
        output = output or ""
        if process.returncode != 0:
            busy = any(p in output.lower() for p in _BUSY_PATTERNS)
            raise WriterError(f"calibredb {args[0]} failed (exit {process.returncode})",
                              busy=busy, returncode=process.returncode, output=output)
        return output

    def _run_read(self, args: Sequence[str], timeout: float) -> str:
        """_run for a command that changes nothing in the library, so it is safe to repeat."""
        for wait in READ_RETRY_WAITS:
            try:
                return self._run(args, timeout)
            except WriterError as ex:
                if not ex.busy or ex.returncode is None:  # returncode None: the lock wait ran out
                    raise
            time.sleep(wait)
        return self._run(args, timeout)

    # -- LibraryWriter --------------------------------------------------------------------
    def add_book(self, path, *, automerge="ignore", title=None, authors=None, tags=None,
                 series=None, series_index=None, languages=None, cover=None,
                 identifiers=(), timeout=DEFAULT_TIMEOUT) -> AddResult:
        if automerge not in AUTOMERGE_MODES:
            raise ValueError(f"automerge must be one of {AUTOMERGE_MODES}")
        args = ["add", str(path), "--automerge", automerge]
        for flag, value in (("--title", title), ("--authors", authors), ("--tags", tags),
                            ("--series", series), ("--languages", languages)):
            if value:
                args += [flag, str(value)]
        if series_index not in (None, ""):
            args += ["--series-index", str(series_index)]
        if cover and os.path.exists(cover):
            args += ["--cover", str(cover)]
        for ident in identifiers or ():
            if isinstance(ident, str) and ":" in ident and ident.strip():
                args += ["--identifier", ident.strip()]
        separate = None
        fmt = Path(path).suffix[1:]
        if automerge == "overwrite" and self._hard_linked(fmt):
            # calibre would write the new file into the one the original shares. Add it without
            # replacing first: only when that says the book is here, is there one to separate.
            first = self._run([*args[:3], "ignore", *args[4:]], timeout)
            if parse_book_ids(first):
                return AddResult(book_ids=parse_book_ids(first), output=first)
            separate = functools.partial(self._separate_named, fmt, first)
        output = self._run(args, timeout, separate)
        return AddResult(book_ids=parse_book_ids(output), output=output)

    # -- books that are hard links to their original (scripts/shared_originals.py) ------------
    def _hard_linked(self, fmt: str, book_id: Optional[int] = None) -> List[tuple]:
        """[(title, file)] of the books whose file of this format has another name somewhere."""
        database = library_db_path(self.library_dir, self.env)
        if not database.is_file():
            return []  # calibredb says so itself
        with contextlib.closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=30)) as con:
            rows = con.execute("SELECT b.title, b.path, d.name FROM data d JOIN books b ON b.id = d.book "
                               "WHERE d.format = ?" + (" AND b.id = ?" if book_id is not None else ""),
                               (fmt.upper(), *([int(book_id)] if book_id is not None else []))).fetchall()
        found = []
        for title, folder, name in rows:
            file = self.library_dir / folder / f"{name}.{fmt.lower()}"
            try:
                if file.stat().st_nlink > 1:
                    found.append((title, file))
            except OSError:
                pass
        return found

    def _separate_named(self, fmt: str, output: str) -> None:
        """Separate the books calibredb listed as here already, or all of them if it named none."""
        from_calibre = [line.strip() for line in output.splitlines()
                        if line.startswith("  ") and not line.startswith("    ")]
        rules = _native_writer_module().Rules(ui_lang="en")
        titles = {rules.fuzzy_title(title) for title in from_calibre}
        for title, file in self._hard_linked(fmt):
            if not titles or rules.fuzzy_title(title) in titles:
                self._separate(file)

    @staticmethod
    def _separate(file: Path) -> None:
        """Give a hard-linked book bytes of its own, so that writing into it leaves the original alone."""
        temp = file.with_name(file.name + ".cwa-part")
        try:
            shutil.copy2(file, temp)
            os.replace(temp, file)
        finally:
            temp.unlink(missing_ok=True)

    def add_folder(self, path, *, timeout=DEFAULT_TIMEOUT) -> AddResult:
        output = self._run(["add", "--one-book-per-directory", "--duplicates", str(path)], timeout)
        return AddResult(book_ids=parse_book_ids(output), output=output)

    def add_format(self, book_id, path, *, replace=True, timeout=DEFAULT_TIMEOUT) -> None:
        args = ["add_format", str(int(book_id)), str(path)]
        if not replace:
            args.append("--dont-replace")

        def separate():
            for _title, file in self._hard_linked(Path(path).suffix[1:], book_id):
                self._separate(file)
        self._run(args, timeout, separate if replace else None)

    def set_metadata(self, book_id, fields, *, timeout=DEFAULT_TIMEOUT) -> None:
        if not fields:
            return
        args = ["set_metadata", str(int(book_id))]
        for name, value in fields.items():
            if not re.fullmatch(r"#?[a-z_][a-z0-9_]*", name):
                raise ValueError(f"Not a calibre field name: {name!r}")
            args += ["--field", f"{name}:{value}"]
        self._run(args, timeout)

    def remove_books(self, book_ids, *, permanent=False, timeout=DEFAULT_TIMEOUT, before=None) -> None:
        ids = ",".join(str(int(i)) for i in book_ids)
        if not ids:
            return
        args = ["remove", ids]
        if permanent:
            args.append("--permanent")
        self._run(args, timeout, before)

    def export_opf(self, book_id, to_dir, *, timeout=DEFAULT_TIMEOUT) -> Path:
        to_dir = Path(to_dir)
        to_dir.mkdir(parents=True, exist_ok=True)
        self._run_read(["export", "--to-dir", str(to_dir), str(int(book_id))], timeout)
        found = sorted(to_dir.rglob("*.opf"))
        if not found:
            raise WriterError(f"calibredb export wrote no .opf for book {book_id}")
        return found[0]

    def export_format(self, book_id, book_format, to_dir, name, *, timeout=DEFAULT_TIMEOUT) -> None:
        """Write one format into to_dir, named `name`, with the library's metadata in it."""
        self._run_read(["export", "--dont-write-opf", "--dont-save-cover", "--to-dir", str(to_dir), "--formats", str(book_format),
                        "--template", str(name), str(int(book_id))], timeout)

    def list_formats(self, *, paths=False, timeout=DEFAULT_TIMEOUT) -> Dict[int, List[str]]:
        import json
        output = self._run_read(["list", "--fields", "id,formats", "--for-machine"], timeout)
        start = output.find("[")
        try:
            # calibre prints "Upgrading database..." behind the list the first time it opens a library
            rows = json.JSONDecoder().raw_decode(output[start:])[0] if start >= 0 else []
        except ValueError as ex:
            raise WriterError("calibredb list returned output that is not JSON", output=output) from ex
        formats: Dict[int, List[str]] = {}
        for row in rows:
            if not isinstance(row, dict) or "id" not in row:
                continue
            files = [p for p in (row.get("formats") or []) if isinstance(p, str) and p]
            formats[int(row["id"])] = (files if paths else
                                       sorted({Path(p).suffix.lstrip(".").upper() for p in files}))
        return formats

    def show_metadata_opf(self, book_id, *, timeout=DEFAULT_TIMEOUT) -> bytes:
        """The book's metadata as OPF (calibredb show_metadata --as-opf)."""
        output = self._run_read(["show_metadata", "--as-opf", str(int(book_id))], timeout)
        start = output.find("<?xml")
        if start < 0:
            raise WriterError(f"calibredb show_metadata returned no OPF for book {book_id}",
                              output=output)
        end = output.rfind("</package>")
        opf = output[start:end + len("</package>")] if end > start else output[start:]
        return opf.encode("utf-8")

    def add_books(self, items, *, automerge="ignore", timeout=DEFAULT_TIMEOUT,
                  stamp_now=True) -> List[dict]:
        # One calibredb call per book: slow, but the same contract as CacheWriter.
        results = []
        for item in items:
            try:
                # CalibredbWriter's own add_book, also when CacheWriter falls back here.
                added = CalibredbWriter.add_book(self, item["path"], automerge=automerge,
                                                 title=item.get("title"),
                                                 authors=" & ".join(item.get("authors") or []) or None,
                                                 tags=",".join(item.get("tags") or []) or None,
                                                 timeout=timeout)
                results.append({"book_id": added.book_ids[0]} if added.book_ids
                               else {"error": "calibredb reported no book id", "duplicate": True})
            except WriterError as ex:
                if ex.retryable:
                    raise
                results.append({"error": str(ex)})
        return results


def parse_book_ids(output: str) -> List[int]:
    """Ids from calibredb's 'Added book ids: 3, 4' (or Merged/Updated) line."""
    match = _IDS_PATTERN.search(output or "")
    if not match:
        return []
    return [int(x) for x in re.split(r"[,\s]+", match.group(1)) if x.isdigit()]


def _kill_group(process: subprocess.Popen) -> None:
    # calibredb starts helpers of its own; take the whole session down, not just the parent.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)


HELPER_SCRIPT = Path(__file__).with_name("calibre_helper.py")
HELPER_START_TIMEOUT = 120.0   # opening a big library reads all of it into memory
HELPER_IDLE_SECONDS = 300.0    # stop an idle helper so it gives its memory back
HELPER_MAX_REQUESTS = 500      # then start a fresh one
HELPER_RETRY_SECONDS = 120.0   # after a failed start, use calibredb this long
HELPER_START_ATTEMPTS = 3      # a helper that died while starting is tried again first
BATCH_TARGET_SECONDS = 1.0     # web edits wait on the write lock while a batch runs
BATCH_MIN, BATCH_MAX = 5, 500


class HelperStartError(WriterError):
    """The calibre helper could not be started (CacheWriter then falls back to calibredb).

    died: the helper process exited while starting (killed, crashed), as opposed to
    hanging past the start timeout or never launching; trying again is worth it."""

    def __init__(self, message: str, *, died: bool = False, **kw):
        super().__init__(message, **kw)
        self.died = died


def _warn(message: str) -> None:
    import sys
    sys.stderr.write(f"[library-writer] {message}\n")
    sys.stderr.flush()


def _calibre_env(env) -> Dict[str, str]:
    """calibre writes its settings under $HOME. In the container the worker runs as abc
    with HOME=/root; every other calibre caller in CWA points HOME at the config dir."""
    env = dict(env)
    home = env.get("HOME") or ""
    config = _config_dir()
    usable = bool(config) and os.path.isdir(config) and os.access(config, os.W_OK)
    if usable and (not home or not os.access(home, os.W_OK)):
        env["HOME"] = config
    # Plugins live in the config dir whatever HOME is (a root container's /root is writable).
    if usable and not env.get("CALIBRE_CONFIG_DIRECTORY"):
        env["CALIBRE_CONFIG_DIRECTORY"] = os.path.join(config, ".config", "calibre")
    return env


def _config_dir() -> Optional[str]:
    # cps/paths.py is stdlib only; load the file directly so the worker, which imports
    # this module without the cps package, gets the same answer as the web app.
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_cwa_paths_for_writer", Path(__file__).resolve().parent.parent / "paths.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.config_dir()
    except Exception:
        return os.environ.get("CWA_CONFIG_DIR") or os.environ.get("CALIBRE_DBPATH")


class CacheWriter(CalibredbWriter):
    """LibraryWriter that keeps calibre's library engine (Cache) open in a helper process.

    add_book/add_books go through the helper: the library is opened once and each batch
    is one SQLite transaction (calibredb takes ~2.5 s a book and commits ~26 times). The
    other operations still run calibredb for now. Requests hold the same library lock as
    CalibredbWriter, so the two never write at the same time, and a request past its
    deadline kills the helper (WriterError timed_out); the next call starts a new one.
    Use it from the background worker, not from web requests.
    """

    def __init__(self, library_dir, *, calibre_debug: Optional[str] = None, **options):
        super().__init__(library_dir, **options)
        self.calibre_debug = calibre_debug or _find_calibre_debug(self.calibredb)
        self._proc: Optional[subprocess.Popen] = None
        self._requests = 0
        self._next_id = 0
        self._last_used = 0.0
        self._reaper: Optional[threading.Thread] = None
        self._helper_broken_until = 0.0
        self._outbuf = b""

    # -- helper process -------------------------------------------------------------------
    def _start(self) -> None:
        try:
            self._proc = subprocess.Popen(
                [self.calibre_debug, "-e", str(HELPER_SCRIPT), str(self.library_dir)],
                env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                start_new_session=True)
        except OSError as ex:
            self._proc = None
            raise HelperStartError(f"Could not start the calibre helper: {ex}") from ex
        self._requests = 0
        self._outbuf = b""
        proc = self._proc
        try:
            ready = self._read_reply(HELPER_START_TIMEOUT, "start")
        except WriterError as ex:
            died = not ex.timed_out and proc.poll() is not None
            raise HelperStartError(str(ex), timed_out=ex.timed_out, died=died) from ex
        if not ready.get("ready"):
            self._stop()
            raise HelperStartError(f"calibre helper did not start: {ready}")
        if self._reaper is None or not self._reaper.is_alive():
            self._reaper = threading.Thread(target=self._reap_idle, name="calibre-helper-reaper",
                                            daemon=True)
            self._reaper.start()

    def _stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        if proc.poll() is None:
            with contextlib.suppress(OSError, ValueError):
                proc.stdin.write('{"id": -1, "op": "quit"}\n')
                proc.stdin.flush()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_group(proc)
        for stream in (proc.stdin, proc.stdout):
            with contextlib.suppress(OSError, ValueError):
                stream.close()

    def close(self) -> None:
        with self._exclusive():
            self._stop()

    def _reap_idle(self) -> None:
        while True:
            time.sleep(min(30.0, HELPER_IDLE_SECONDS))
            if self._proc is None:
                return
            if time.monotonic() - self._last_used < HELPER_IDLE_SECONDS:
                continue
            if self._thread_lock.acquire(blocking=False):
                try:
                    if self._proc is not None and time.monotonic() - self._last_used >= HELPER_IDLE_SECONDS:
                        self._stop()
                        return
                finally:
                    self._thread_lock.release()

    def _read_reply(self, timeout: float, what: str) -> dict:
        # Read the pipe's fd ourselves, with our own line buffer. select() on the fd plus
        # readline() on the buffered text stream lost replies: calibre printed a line
        # first ("No write access to ..."), readline() pulled the ready line into Python's
        # buffer along with it, and select() then waited for bytes that had already come.
        import json
        import select
        proc = self._proc
        fd = proc.stdout.fileno()
        # poll(), not select(): select() raises "filedescriptor out of range" once the
        # pipe's fd number passes 1023, which a busy worker process can reach.
        poller = select.poll()
        poller.register(fd, select.POLLIN | select.POLLHUP | select.POLLERR)
        deadline = time.monotonic() + timeout
        while True:
            while b"\n" in self._outbuf:
                raw, self._outbuf = self._outbuf.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("{"):
                    try:
                        return json.loads(line)
                    except ValueError:
                        pass
            left = deadline - time.monotonic()
            if left <= 0:
                _kill_group(proc)
                self._proc = None
                raise WriterError(f"calibre helper {what} ran past {timeout:g}s and was stopped",
                                  timed_out=True)
            ready = poller.poll(int(min(left, 1.0) * 1000) or 1)
            if not ready:
                if proc.poll() is not None:
                    self._proc = None
                    raise WriterError(f"calibre helper exited (code {proc.returncode}) during {what}",
                                      busy=True)
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                proc.wait()
                self._proc = None
                raise WriterError(f"calibre helper exited (code {proc.returncode}) during {what}",
                                  busy=True)
            self._outbuf += chunk

    def _request(self, op: str, timeout: float, **payload) -> dict:
        import json
        with self._exclusive():
            if self._proc is not None and (self._proc.poll() is not None
                                           or self._requests >= HELPER_MAX_REQUESTS):
                self._stop()
            if self._proc is None:
                self._start()
            self._next_id += 1
            req_id = self._next_id
            try:
                self._proc.stdin.write(json.dumps({"id": req_id, "op": op, **payload}) + "\n")
                self._proc.stdin.flush()
            except (OSError, ValueError) as ex:
                self._stop()
                raise WriterError(f"calibre helper is gone: {ex}", busy=True) from ex
            reply = self._read_reply(timeout, op)
            self._requests += 1
            self._last_used = time.monotonic()
        if reply.get("id") != req_id:
            with self._exclusive():
                self._stop()
            raise WriterError(f"calibre helper answered request {reply.get('id')} instead of {req_id}")
        if not reply.get("ok"):
            raise WriterError(f"calibre helper {op} failed: {reply.get('error')}",
                              busy=bool(reply.get("busy")))
        return reply

    # -- LibraryWriter --------------------------------------------------------------------
    def add_books(self, items, *, automerge="ignore", timeout=DEFAULT_TIMEOUT,
                  stamp_now=True) -> List[dict]:
        if automerge not in AUTOMERGE_MODES:
            raise ValueError(f"automerge must be one of {AUTOMERGE_MODES}")
        items = [dict(item, path=str(item["path"])) for item in items]
        if time.monotonic() < self._helper_broken_until:
            return super().add_books(items, automerge=automerge, timeout=timeout,
                                     stamp_now=stamp_now)
        results: List[dict] = []
        size = min(BATCH_MAX, max(BATCH_MIN, 50))
        i = 0
        start_failures = 0
        while i < len(items):
            batch = items[i:i + size]
            started = time.monotonic()
            try:
                reply = self._request("add_books", timeout, items=batch, automerge=automerge,
                                      stamp_now=stamp_now)
            except HelperStartError as ex:
                start_failures += 1
                if ex.died and start_failures < HELPER_START_ATTEMPTS:
                    # Killed or crashed while opening the library (seen with kill -9 in
                    # the container test): start a fresh one rather than spend minutes
                    # on calibredb.
                    _warn(f"calibre helper died while starting ({ex}); starting it again")
                    continue
                # The helper can't start here (seen in a container: calibre-debug hung
                # opening the library). Don't retry it per batch; use calibredb, slower
                # but working, and try the helper again later.
                self._helper_broken_until = time.monotonic() + HELPER_RETRY_SECONDS
                _warn(f"calibre helper unavailable ({ex}); using calibredb for "
                      f"{HELPER_RETRY_SECONDS:g}s")
                results.extend(super().add_books(items[i:], automerge=automerge,
                                                 timeout=timeout, stamp_now=stamp_now))
                return results
            elapsed = max(time.monotonic() - started, 1e-3)
            got = reply.get("results") or []
            if len(got) != len(batch):
                raise WriterError(f"calibre helper returned {len(got)} results for {len(batch)} books")
            results.extend(got)
            i += len(batch)
            # Keep each batch (and so each hold on the write lock) near the target.
            size = int(min(BATCH_MAX, max(BATCH_MIN, len(batch) * BATCH_TARGET_SECONDS / elapsed)))
        return results

    def copy_columns(self, source, *, timeout=DEFAULT_TIMEOUT) -> List[str]:
        """Create the custom columns another library has and this one doesn't."""
        return self._request("copy_columns", timeout, source=str(source))["columns"]

    def copy_books(self, source, ids, *, below, keep_both=False, timeout=DEFAULT_TIMEOUT) -> List[dict]:
        """Copy books from another library (a folder library_merge.open_library made), all in one
        transaction. One result per id: {"book_id"}, with "existing" and the "formats" it got when
        the book was here, "lost" for formats without a file, "no_cover" when its cover couldn't be copied; or {"error"}."""
        return self._request("copy_books", timeout, source=str(source), ids=list(ids), below=below,
                             keep_both=keep_both)["results"]

    def add_book(self, path, *, automerge="ignore", title=None, authors=None, tags=None,
                 timeout=DEFAULT_TIMEOUT, **extra) -> AddResult:
        if any(v not in (None, "", (), []) for v in extra.values()):
            # Series, cover, identifiers...: calibredb add already handles every flag.
            return CalibredbWriter.add_book(self, path, automerge=automerge, title=title,
                                            authors=authors, tags=tags, timeout=timeout, **extra)
        item = {"path": str(path), "title": title,
                "authors": [a.strip() for a in (authors or "").split("&") if a.strip()],
                "tags": [t.strip() for t in (tags or "").split(",") if t.strip()]}
        if not title:
            item.update(_read_file_metadata(Path(path)))
        result = self.add_books([item], automerge=automerge, timeout=timeout)[0]
        if "error" in result:
            raise WriterError(f"Could not add {path}: {result['error']}")
        return AddResult(book_ids=[] if result.get("duplicate") else [result["book_id"]],
                         output=str(result))


def _read_file_metadata(path: Path) -> dict:
    """Title/authors from the file name when the caller gave none ("Author - Title.epub")."""
    stem = path.stem
    if " - " in stem:
        author, title = stem.split(" - ", 1)
        return {"title": title.strip(), "authors": [author.strip()]}
    return {"title": stem}


def _calibre_tool(name: str) -> str:
    """Full path of a calibre tool, found as cps/paths.calibre_bin finds it (this file is
    also loaded by path, without the cps package): CWA_CALIBRE_DIR, then PATH, then the
    image's /app/calibre or /opt/calibre, else the bare name so the error names it."""
    env = os.environ.get("CWA_CALIBRE_DIR", "").strip()
    if env:
        return os.path.join(env, name)
    found = shutil.which(name)
    if found:
        return found
    for base in ("/app/calibre", "/opt/calibre"):
        candidate = os.path.join(base, name)
        if os.access(candidate, os.X_OK):
            return candidate
    return name


def _find_calibre_debug(calibredb: str) -> str:
    sibling = Path(calibredb).with_name("calibre-debug")
    if sibling.is_file():
        return str(sibling)
    return _calibre_tool("calibre-debug")


def _native_writer_class():
    return _native_writer_module().NativeWriter


def _native_writer_module():
    if __package__:
        from . import native_writer
        return native_writer
    # Loaded by file path (scripts, job worker): load the sibling file the same way.
    import importlib.util
    import sys
    sys.modules["cwa_library_writer_base"] = sys.modules[__name__]
    name = "cwa_library_native_writer"
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(
            name, os.path.join(os.path.dirname(os.path.abspath(__file__)), "native_writer.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


_writers: Dict[str, LibraryWriter] = {}
_writers_lock = threading.Lock()


def get_writer(library_dir: os.PathLike | str, **options) -> LibraryWriter:
    """The process's writer for a library. One instance per library, so its locks apply."""
    key = str(Path(library_dir).resolve())
    with _writers_lock:
        writer = _writers.get(key)
        if writer is None:
            # CWA_LIBRARY_WRITER=cache opts into the long-lived calibre helper.
            # CWA_LIBRARY_WRITER=native adds books with plain SQL (native_writer.py).
            kind = options.pop("kind", None) or os.environ.get("CWA_LIBRARY_WRITER", "calibredb")
            if kind == "native":
                cls = _native_writer_class()
            else:
                cls = CacheWriter if kind == "cache" else CalibredbWriter
            writer = cls(library_dir, **options)
            _writers[key] = writer
        return writer
