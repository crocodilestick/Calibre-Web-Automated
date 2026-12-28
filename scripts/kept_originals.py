# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Import books from a folder whose files are never moved, renamed or changed.

CWA creates "originals" in the config folder. To use another folder, mount it at
/cwa-originals (or set CWA_ORIGINALS_DIR); read-only is fine. The
worker's ``originals-watcher`` copies each new book into the ingest folder, keeping
subfolders, and the normal import runs on the copy. The copy's ``.cwa.json`` says
``kept_original``, so ingest makes no backup of it.

The originals stay, so cwa.db remembers every one (cwa_kept_originals):

* seen before: skipped, also when its book was deleted from the library since
* moved or renamed: recognised by its SHA-256
* changed in place: listed as changed and left alone
* failed to import: listed as failed; ingest left a copy in processed_books/failed
* "again": an admin asked for it to be imported once more

Nothing is imported from a folder that already holds books until an admin says
whether to import them or only what comes later (mode "ask"). An empty folder starts
in mode "on".

The folder is polled: the events a watcher needs do not arrive from network shares or
other containers' mounts on every host. Standard library plus cwa_paths, since the web
app imports this for its settings page.
"""

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import time
from typing import Callable, Dict, List, Optional, Tuple

from cwa_paths import paths
import library_books
import shared_originals

log = logging.getLogger("cwa-originals")

ASK, ON, PAUSED, BASELINE = "ask", "on", "paused", "baseline"
MODES = (ASK, ON, PAUSED, BASELINE)
IMPORTED, FAILED, SKIPPED, SAME, CHANGED, AGAIN = "imported", "failed", "skipped", "same", "changed", "again"
STATUSES = (IMPORTED, FAILED, SKIPPED, SAME, CHANGED, AGAIN)

TEMP_SUFFIX = ".uploading"        # ingest leaves these alone until they are renamed
MANIFEST_SUFFIX = ".cwa.json"
MAX_WAITING = 200                 # copies in the ingest folder at once, so a big folder is not doubled on disk
FREE_SPACE_RESERVE = 512 << 20
MAX_STEM_BYTES = 150              # ingest shortens longer names; doing it here keeps copy_path right
HASH_SECONDS_PER_SCAN = 20.0
CLOCK_TICK = 0.1                  # file times can lag the clock behind seen_at by a few ms


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def scan_interval() -> float:
    return _env_float("CWA_ORIGINALS_INTERVAL", 60.0)


def settle_seconds() -> float:
    """How long a file must have been left alone before it counts as complete."""
    return _env_float("CWA_ORIGINALS_SETTLE", 30.0)


def status_file() -> str:
    return paths.runtime_path("cwa_originals_status.json")


# ── the folder ────────────────────────────────────────────────────────────
def _inside(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([path, folder]) == folder
    except ValueError:
        return False


def folder_problem(root: Optional[str] = None) -> Optional[str]:
    """Why the folder can't be used: "missing", "unreadable", or "overlaps:<folder>" when
    it shares files with a folder CWA writes to. None when it is fine."""
    root = root or paths.originals_dir()
    if not os.path.isdir(root):
        return "missing"
    if not os.access(root, os.R_OK | os.X_OK):
        return "unreadable"
    real = os.path.realpath(root)
    others = [paths.ingest_dir(), paths.library_dir()]
    # CWA's own originals folder is in the config folder, where nothing else uses it.
    if real != os.path.realpath(paths.default_originals_dir()):
        others.append(paths.config_dir())
    for other in others:
        other_real = os.path.realpath(other)
        if _inside(real, other_real) or _inside(other_real, real):
            return f"overlaps:{other}"
        try:
            if os.path.samefile(real, other_real):   # one folder mounted twice
                return f"overlaps:{other}"
        except OSError:
            pass
    return None


def create_default(root: str) -> None:
    """Create CWA's own originals folder when it is the one in use."""
    if root == paths.default_originals_dir() and not os.path.isdir(root):
        try:
            os.mkdir(root)
            log.info("created %s: CWA imports copies of the books in it and never changes them", root)
        except OSError as e:
            log.warning("could not create the originals folder %s: %s", root, e)


def find_books(root: str, supported: Callable[[str], bool]) -> Tuple[Dict[str, os.stat_result], int]:
    """({relative path: stat} of every book, how many files or folders could not be read).
    Hidden files and folders are left out (.stversions, .Trash-1000, .caltrash)."""
    errors: List[OSError] = []
    found: Dict[str, os.stat_result] = {}
    for dirpath, dirs, files in os.walk(root, onerror=errors.append):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            full = os.path.join(dirpath, name)
            if name.startswith(".") or not supported(full):
                continue
            rel = os.path.relpath(full, root)
            try:
                rel.encode("utf-8")   # cwa.db can't hold a name that isn't valid UTF-8
                st = os.stat(full)
            except (OSError, UnicodeEncodeError) as e:
                errors.append(e)
                continue
            if stat.S_ISREG(st.st_mode) and st.st_size > 0:
                found[rel] = st
    return found, len(errors)


def _format(path: str) -> str:
    name = path.lower()
    return "fbz" if name.endswith(".fb2.zip") else os.path.splitext(name)[1][1:]


def _stem(name: str) -> str:
    return name[:-len(".fb2.zip")] if name.lower().endswith(".fb2.zip") else os.path.splitext(name)[0]


def _sha256(path: str) -> str:
    import original_uploads
    return original_uploads.sha256_file(path)


# ── cwa.db ────────────────────────────────────────────────────────────────
class Store:
    def __init__(self, db_path: Optional[str] = None):
        self.con = sqlite3.connect(db_path or paths.cwa_db_path(), timeout=30, isolation_level=None)
        self.con.row_factory = sqlite3.Row

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *_exc) -> None:
        self.con.close()

    def mode(self) -> Optional[str]:
        """None until the folder has been looked at once."""
        row = self.con.execute("SELECT value FROM cwa_kept_originals_state WHERE key = 'mode'").fetchone()
        return row[0] if row and row[0] in MODES else None

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(mode)
        self.con.execute("INSERT OR REPLACE INTO cwa_kept_originals_state(key, value) VALUES ('mode', ?)", (mode,))

    def use_folder(self, root: str) -> None:
        """Another folder than last time counts as new: books already in it wait for an answer."""
        row = self.con.execute("SELECT value FROM cwa_kept_originals_state WHERE key = 'folder'").fetchone()
        if row and row[0] != root and self.mode() != PAUSED:
            self.con.execute("DELETE FROM cwa_kept_originals_state WHERE key = 'mode'")
        self.con.execute("INSERT OR REPLACE INTO cwa_kept_originals_state(key, value) VALUES ('folder', ?)", (root,))

    def rows(self) -> Dict[str, dict]:
        return {r["path"]: dict(r) for r in self.con.execute("SELECT * FROM cwa_kept_originals")}

    def put(self, path: str, size: int, mtime_ns: int, sha256: str, status: str, copy_path: str = "") -> dict:
        self.con.execute("INSERT OR REPLACE INTO cwa_kept_originals(path, size, mtime_ns, sha256, status, copy_path) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (path, size, mtime_ns, sha256, status, copy_path))
        return {"path": path, "size": size, "mtime_ns": mtime_ns, "sha256": sha256, "status": status,
                "copy_path": copy_path}

    def update(self, path: str, **values) -> None:
        cols = ", ".join(f"{c} = ?" for c in values)
        self.con.execute(f"UPDATE cwa_kept_originals SET {cols} WHERE path = ?", (*values.values(), path))

    def rename(self, old: str, new: str, st: os.stat_result) -> None:
        self.con.execute("UPDATE cwa_kept_originals SET path = ?, size = ?, mtime_ns = ? WHERE path = ?",
                         (new, st.st_size, st.st_mtime_ns, old))

    def skip_all(self, found: Dict[str, os.stat_result]) -> int:
        """Remember these files as seen without importing them."""
        self.con.execute("BEGIN IMMEDIATE")
        try:
            before = self.con.total_changes
            self.con.executemany("INSERT OR IGNORE INTO cwa_kept_originals(path, size, mtime_ns, status) "
                                 "VALUES (?, ?, ?, ?)",
                                 [(p, st.st_size, st.st_mtime_ns, SKIPPED) for p, st in found.items()])
            added = self.con.total_changes - before
            self.con.execute("COMMIT")
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        return added

    def waiting(self) -> List[Tuple[str, str]]:
        return [(r[0], r[1]) for r in self.con.execute(
            "SELECT path, copy_path FROM cwa_kept_originals WHERE copy_path != ''")]

    def again_count(self) -> int:
        return self.con.execute("SELECT COUNT(*) FROM cwa_kept_originals WHERE status = ?", (AGAIN,)).fetchone()[0]

    def counts(self) -> Dict[str, int]:
        out = dict.fromkeys(STATUSES, 0)
        out.update(self.con.execute("SELECT status, COUNT(*) FROM cwa_kept_originals GROUP BY status").fetchall())
        return out

    def listing(self, status: Optional[str], query: str, limit: int, offset: int) -> Tuple[List[dict], int]:
        where, args = ["1"], []
        if status:
            where.append("status = ?")
            args.append(status)
        if query:
            escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("path LIKE ? ESCAPE '\\'")
            args.append(f"%{escaped}%")
        cond = " AND ".join(where)
        total = self.con.execute(f"SELECT COUNT(*) FROM cwa_kept_originals WHERE {cond}", args).fetchone()[0]
        rows = self.con.execute(f"SELECT path, size, status, seen_at FROM cwa_kept_originals WHERE {cond} "
                                "ORDER BY seen_at DESC, path LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()
        return [dict(r) for r in rows], total

    def has(self, path: str) -> bool:
        return self.con.execute("SELECT 1 FROM cwa_kept_originals WHERE path = ?", (path,)).fetchone() is not None

    def request_again(self, path: str) -> bool:
        return self.con.execute("UPDATE cwa_kept_originals SET status = ? WHERE path = ?", (AGAIN, path)).rowcount > 0


# ── the watcher ───────────────────────────────────────────────────────────
class Unstable(Exception):
    """The original changed while it was being read; the next scan tries again."""


class NoSpace(Exception):
    pass


class Copier:
    def __init__(self, store: Store, root: str, ingest: str, supported: Callable[[str], bool],
                 ignored: Callable[[], List[str]]):
        self.store = store
        self.root = root
        self.ingest = ingest
        self.supported = supported
        self.ignored = ignored
        self._last: Dict[str, Tuple[Tuple[int, int], float]] = {}   # files still being written
        self.unreadable = 0
        self.found = 0

    # -- finding what to do -------------------------------------------------
    def _settled(self, rel: str, st: os.stat_result) -> bool:
        """Left alone for settle_seconds(): by its own clock, or by ours when a share's
        clock runs ahead."""
        quiet = settle_seconds()
        if time.time() - max(st.st_mtime, st.st_ctime) >= quiet:
            self._last.pop(rel, None)
            return True
        key = (st.st_size, st.st_mtime_ns)
        seen = self._last.get(rel)
        if seen is None or seen[0] != key:
            self._last[rel] = (key, time.monotonic())
            return False
        if time.monotonic() - seen[1] >= quiet:
            self._last.pop(rel, None)
            return True
        return False

    def scan(self) -> List[str]:
        """Bring the records up to date and return the files to copy, oldest first."""
        found, self.unreadable = find_books(self.root, self.supported)
        self.found = len(found)
        mode = self.store.mode()
        if mode is None:
            mode = ASK if found else ON
            self.store.set_mode(mode)
        if mode == BASELINE:
            log.info("%s book(s) already in %s are left out; new ones will be imported",
                     self.store.skip_all(found), self.root)
            # an admin may have paused it meanwhile: only finish what is still asked for
            self.store.con.execute("UPDATE cwa_kept_originals_state SET value = ? WHERE key = 'mode' AND value = ?",
                                   (ON, BASELINE))
            return []
        if mode != ON:
            return []
        self._last = {p: v for p, v in self._last.items() if p in found}
        ignored = {f.lower() for f in self.ignored()}
        rows = self.store.rows()
        todo, unhashed = [], []
        for rel, st in found.items():
            row = rows.get(rel)
            if row is not None and row["status"] != AGAIN:
                if (row["size"], row["mtime_ns"]) == (st.st_size, st.st_mtime_ns):
                    if not row["sha256"] and row["status"] == SKIPPED:
                        unhashed.append(rel)
                elif self._settled(rel, st):
                    self._recheck(rel, st, row)
                continue
            if _format(rel) not in ignored and self._settled(rel, st):
                todo.append((st.st_mtime_ns, rel))
        self._hash_skipped(unhashed)
        return [rel for _mtime, rel in sorted(todo)]

    def _recheck(self, rel: str, st: os.stat_result, row: dict) -> None:
        """A known file has a new size or date: only touched, or really different?"""
        same = False
        if row["sha256"] and st.st_size > 0:
            try:
                same = _sha256(os.path.join(self.root, rel)) == row["sha256"]
            except OSError as e:
                log.warning("could not read %s: %s", rel, e)
                return
        status = row["status"]
        if not same:
            status = CHANGED
            log.info("%s changed since it was imported; left alone (Settings > Libraries > Folders and files lists it)", rel)
        elif status == CHANGED:
            status = IMPORTED
        self.store.update(rel, size=st.st_size, mtime_ns=st.st_mtime_ns, status=status)

    def _hash_skipped(self, rels: List[str]) -> None:
        """Files skipped at the start are hashed a few at a time, so a later rename is recognised."""
        end = time.monotonic() + HASH_SECONDS_PER_SCAN
        for rel in rels:
            if time.monotonic() >= end:
                return
            try:
                self.store.update(rel, sha256=_sha256(os.path.join(self.root, rel)))
            except OSError as e:
                log.warning("could not read %s: %s", rel, e)

    # -- copying ------------------------------------------------------------
    def _destination(self, rel: str) -> str:
        folder, name = os.path.split(rel)
        stem = _stem(name)
        short = stem.encode("utf-8")[:MAX_STEM_BYTES].decode("utf-8", "ignore").rstrip()
        return os.path.join(self.ingest, folder, short + name[len(stem):])

    def _known(self, rel: str, sha: str) -> bool:
        """True when these bytes were seen under another name: that record moves here if
        its file is gone, else this one is noted as the same book."""
        rows = self.store.con.execute("SELECT path FROM cwa_kept_originals WHERE sha256 = ? AND path != ?",
                                      (sha, rel)).fetchall()
        if not rows:
            return False
        st = os.stat(os.path.join(self.root, rel))
        for (old,) in rows:
            if not os.path.lexists(os.path.join(self.root, old)):
                self.store.rename(old, rel, st)
                log.info("%s is %s under a new name; not imported again", rel, old)
                return True
        self.store.put(rel, st.st_size, st.st_mtime_ns, sha, SAME)
        log.info("%s is the same file as %s; not imported again", rel, rows[0][0])
        return True

    def take(self, rel: str) -> bool:
        """Copy one original into the ingest folder, unless it is known already.
        False when it has to wait for a later scan."""
        source = os.path.join(self.root, rel)
        dest = self._destination(rel)
        if os.path.lexists(dest) or os.path.lexists(dest + MANIFEST_SUFFIX):
            return False    # a file of that name is being imported
        row = self.store.con.execute("SELECT status, sha256 FROM cwa_kept_originals WHERE path = ?", (rel,)).fetchone()
        if row is not None and row["status"] != AGAIN:
            return True
        before = os.stat(source)
        if row is None and self.store.con.execute("SELECT 1 FROM cwa_kept_originals WHERE size = ? LIMIT 1",
                                                  (before.st_size,)).fetchone():
            sha = _sha256(source)
            self._unchanged(source, before)
            if self._known(rel, sha):
                return True
        if shutil.disk_usage(self.ingest).free < before.st_size + FREE_SPACE_RESERVE:
            raise NoSpace()
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        temp = dest + TEMP_SUFFIX
        committed = False
        try:
            digest = hashlib.sha256()
            with open(source, "rb") as src, open(temp, "wb") as out:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    digest.update(chunk)
                    out.write(chunk)
                # On disk before it counts as imported: a power cut must not leave an empty copy.
                out.flush()
                os.fsync(out.fileno())
            self._unchanged(source, before)
            with open(dest + MANIFEST_SUFFIX, "w", encoding="utf-8") as mf:
                json.dump({"action": "import", "kept_original": True}, mf)
            # Recorded before the rename makes it visible to ingest: a crash in between
            # leaves the temporary file, and finish_interrupted() renames it.
            self.store.put(rel, before.st_size, before.st_mtime_ns, digest.hexdigest(), IMPORTED, dest)
            self.store.con.execute("DELETE FROM cwa_shared_originals WHERE sha256 = ?", (digest.hexdigest(),))
            committed = True
            os.rename(temp, dest)
        except OSError as e:
            if e.errno in (errno.ENOSPC, errno.EDQUOT):
                raise NoSpace() from e
            raise
        finally:
            if not committed:
                for leftover in (temp, dest + MANIFEST_SUFFIX):
                    _remove(leftover)
                self._prune(os.path.dirname(dest))
        log.info("copied %s into the ingest folder", rel)
        return True

    @staticmethod
    def _unchanged(source: str, before: os.stat_result) -> None:
        after = os.stat(source)
        if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            raise Unstable(source)

    def finish_interrupted(self) -> None:
        """After a crash between recording a copy and renaming it into place."""
        for _rel, dest in self.store.waiting():
            if os.path.exists(dest + TEMP_SUFFIX) and not os.path.lexists(dest):
                os.rename(dest + TEMP_SUFFIX, dest)

    def settle_waiting(self) -> int:
        """Forget copies ingest has taken; returns how many are still there."""
        left = 0
        for rel, dest in self.store.waiting():
            if os.path.lexists(dest) or os.path.lexists(dest + TEMP_SUFFIX):
                left += 1
                continue
            _remove(dest + MANIFEST_SUFFIX)
            self._prune(os.path.dirname(dest))
            self.store.update(rel, copy_path="", **({"status": FAILED} if self._failed(rel, dest) else {}))
        return left

    def _failed(self, rel: str, dest: str) -> bool:
        """Whether ingest put this copy (or what it was converted to) in processed_books/failed.
        That is the one trace every way of failing leaves."""
        row = self.store.con.execute("SELECT CAST(strftime('%s', seen_at) AS INTEGER) FROM cwa_kept_originals "
                                     "WHERE path = ?", (rel,)).fetchone()
        stem = _stem(os.path.basename(dest))
        try:
            with os.scandir(paths.processed_books_dir("failed")) as entries:
                for entry in entries:
                    # a second file of the same name is kept as "name (2)"
                    name = re.sub(r" \(\d+\)$", "", _stem(entry.name)) if _stem(entry.name) != stem else stem
                    # a time-out adds "<date>_<time>_safety_timeout_" in front
                    if (name == stem or name.endswith("_safety_timeout_" + stem)) \
                            and entry.stat().st_mtime + CLOCK_TICK >= row[0]:
                        return True
        except OSError:
            pass
        return False

    def _prune(self, folder: str) -> None:
        """Remove the subfolders a copy needed, once they are empty."""
        ingest = os.path.normpath(self.ingest)
        folder = os.path.normpath(folder)
        while folder != ingest and _inside(folder, ingest) \
                and not library_books.is_library_folder(paths.app_db_path(), folder, ingest):
            try:
                os.rmdir(folder)
            except FileNotFoundError:
                pass
            except OSError:
                return
            folder = os.path.dirname(folder)


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def _write_status(**status) -> None:
    path = status_file()
    temp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(status, f)
        os.replace(temp, path)
    except OSError as e:
        log.debug("could not write %s: %s", path, e)


def read_status() -> dict:
    try:
        with open(status_file(), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _ignored_formats() -> List[str]:
    import cwa_ingest_batch
    return cwa_ingest_batch.read_settings()["ignored_formats"]


def run(stop, supported: Callable[[str], bool]) -> None:
    """The watcher's loop, until ``stop`` is set."""
    from cwa_db import CWA_DB
    db = CWA_DB()     # creates the tables on a database from an older version
    db.close()
    root, ingest = paths.originals_dir(), paths.ingest_dir()
    tick = min(2.0, scan_interval())
    with Store() as store:
        copier = Copier(store, root, ingest, supported, _ignored_formats)
        problem, next_scan, scanned_mode, again_left, folder_noted = "", 0.0, None, 0, False
        copier.finish_interrupted()
        while not stop.is_set():
            copier.settle_waiting()
            now = time.monotonic()
            # An answer or "Import again" in Settings should not wait for the next scan.
            asked = store.mode() != scanned_mode or store.again_count() != again_left
            if now < next_scan and not asked:
                stop.wait(tick)
                continue
            create_default(root)
            found_problem = folder_problem(root) or (None if os.path.isdir(ingest) else "no_ingest")
            if found_problem != problem:
                problem = found_problem
                if problem is None:
                    log.info("importing copies of new books in %s; the files there are never changed", root)
                elif problem != "missing":
                    log.error("%s can't be used as the originals folder: %s", root, problem)
            if problem:
                next_scan, scanned_mode, again_left = now + scan_interval(), store.mode(), store.again_count()
                _write_status(problem=problem, scanned_at=time.time())
                stop.wait(tick)
                continue
            if not folder_noted:
                store.use_folder(root)
                folder_noted = True
            started = time.monotonic()
            todo = copier.scan()
            scanned_mode = store.mode()
            blocked = _drain(stop, store, copier, todo)
            took = time.monotonic() - started
            if scanned_mode == ON:
                shared_originals.share_imported(store.con, root, stop.is_set)
            again_left = store.again_count()
            # A scan that takes long (a big folder on a slow share) runs less often.
            next_scan = time.monotonic() + max(scan_interval(), 10 * took if not todo else 0.0)
            _write_status(problem=None, scanned_at=time.time(), found=copier.found,
                          unreadable=copier.unreadable, blocked=blocked, to_copy=0)
            stop.wait(tick)


def _drain(stop, store: Store, copier: Copier, todo: List[str]) -> Optional[str]:
    """Copy the files, never more than MAX_WAITING ahead of ingest. Returns "no_space"
    when the disk is too full to go on."""
    last_status = 0.0
    waiting = copier.settle_waiting()
    for i, rel in enumerate(todo):
        while True:
            if stop.is_set() or store.mode() != ON:
                return None
            if time.monotonic() - last_status >= 2.0:
                last_status = time.monotonic()
                _write_status(problem=None, scanned_at=time.time(), found=copier.found,
                              unreadable=copier.unreadable, blocked=None, to_copy=len(todo) - i)
            if waiting < MAX_WAITING:
                break
            waiting = copier.settle_waiting()
            if waiting >= MAX_WAITING:
                stop.wait(1.0)
        try:
            copier.take(rel)
            waiting += 1    # an upper bound; settle_waiting() counts them when it matters
        except NoSpace:
            log.error("not enough free space in the ingest folder to copy %s; trying again later", rel)
            return "no_space"
        except (Unstable, FileNotFoundError):
            continue        # still being written, or gone: the next scan decides
        except OSError as e:
            copier.unreadable += 1
            log.warning("could not copy %s: %s", rel, e)
    return None
