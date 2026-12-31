# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Book ingest on the cwa worker, replacing the bash cwa-ingest-service.

Load it into the worker with ``--handlers cwa_ingest_jobs``. It adds:

* the ``ingest-watcher`` service: watches the ingest folder (inotify through
  ctypes, or polling on network shares, Docker Desktop, ``CWA_WATCH_MODE=poll``
  or when inotify runs out of watches), filters and de-duplicates events, and
  queues one ``ingest_file`` job per book. At start it queues the books that
  were already waiting, oldest first. It also deletes stale partial downloads
  and keeps the retry-queue file the UI reads.
* ``ingest_file`` (writer lane): waits until the file stops growing, then runs
  ``ingest_processor.py <file>`` under the safety timeout (3x the configured
  ingest timeout). Exit 2 (processor busy) retries; a safety timeout moves the
  file to ``processed_books/failed``.
* ``ingest_followup`` (light lane): once the batch is quiet, runs
  ``ingest_processor.py --post-batch-follow-up`` (library refresh, duplicate
  scan) exactly once per batch.

Behaviour, tunables and status-file format match the bash service, so the UI
and existing settings keep working either way.
"""

import ctypes
import ctypes.util
import errno
import json
import logging
import os
import select
import shutil
import sqlite3
import struct
import sys
import threading
import time
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import cwa_ingest_batch
import cwa_jobs
from cwa_child import ChildDied, JsonChild
import hardcover_id_match
import ingest_files
import import_safety
import kept_originals
import book_review
import original_uploads
import shared_originals
import library_books
from cwa_jobs import JobError, LANE_LIGHT, LANE_WRITER
from cwa_paths import paths
from cwa_worker import CommandTimeout, handler, service

log = logging.getLogger("cwa-ingest")

INGEST_KIND = "ingest_file"
FOLLOWUP_KIND = "ingest_followup"
POST_IMPORT_KIND = "ingest_post_import"

# Must cover IngestProcessor.supported_book_formats: chm, djvu and azw4 were
# missing, so those files sat in the ingest folder forever (#1626).
SUPPORTED_EXTENSIONS = frozenset(
    "epub mobi azw4 azw3 azw chm djvu djv pdf txt text md markdown textile rtf cbz cbr cb7 cbc fb2 fbz docx docm "
    "html htm xhtml xhtm shtml shtm htmlz lit lrf odt prc pdb pml pmlz rb snb "
    "tcr txtz kepub m4b m4a mp4 acsm kfx kfx-zip".split())
TEMP_SUFFIXES = ("crdownload", "download", "part", "uploading")
SIDECAR_SUFFIXES = (".cwa.json", ".cwa.failed.json")

BUSY_EXIT = 2
BUSY_BACKOFF_SECONDS = 15.0
BUSY_MAX_ATTEMPTS = 40           # ~10 minutes of "processor busy" before giving up
FOLLOWUP_MAX_ATTEMPTS = 10 ** 9  # it re-checks every few seconds while a batch runs


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def poll_interval_for(name: str) -> float:
    """Seconds between polls: the service's own variable, else CWA_POLL_INTERVAL, else 5.
    Anything that is not a positive number falls back to 5."""
    for key in (name, "CWA_POLL_INTERVAL"):
        value = _env_float(key, 0.0)
        if value > 0:
            return value
    return 5.0


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


# ── where things live ─────────────────────────────────────────────────────
def watch_folder() -> str:
    return paths.ingest_dir()


def status_file() -> str:
    return os.environ.get("CWA_INGEST_STATUS_FILE") or paths.config_path("cwa_ingest_status")


def retry_queue_file() -> str:
    return os.environ.get("CWA_INGEST_RETRY_QUEUE") or paths.config_path("cwa_ingest_retry_queue")


def dirty_file() -> str:
    return os.environ.get("CWA_INGEST_BATCH_DIRTY_FILE") or paths.config_path("cwa_ingest_batch_dirty")


def last_success_file() -> str:
    return os.environ.get("CWA_INGEST_BATCH_LAST_SUCCESS_FILE") or paths.runtime_path("cwa_ingest_batch_last_success")


def failed_dir() -> str:
    return paths.processed_books_dir("failed")


# ── settings (cwa.db cwa_settings, same defaults as the bash service) ─────
def _setting(column: str, default: int) -> int:
    try:
        con = sqlite3.connect(paths.cwa_db_path(), timeout=5)
        try:
            row = con.execute(f"SELECT {column} FROM cwa_settings LIMIT 1").fetchone()
        finally:
            con.close()
        if row and row[0] is not None:
            return int(row[0])
    except (sqlite3.Error, ValueError, TypeError):
        pass
    return default


def safety_timeout_seconds() -> float:
    override = os.environ.get("CWA_INGEST_SAFETY_TIMEOUT")
    if override:
        return _env_float("CWA_INGEST_SAFETY_TIMEOUT", 2700.0)
    return max(60, _setting("ingest_timeout_minutes", 15) * 60) * 3


def stale_temp_minutes() -> int:
    return _setting("ingest_stale_temp_minutes", 120)


def stale_temp_interval() -> int:
    return _setting("ingest_stale_temp_interval", 600)


# ── filters ───────────────────────────────────────────────────────────────
def is_temp_file(path: str) -> bool:
    return any(path.endswith("." + suf) for suf in TEMP_SUFFIXES)


# NAS bookkeeping, never books: Synology @eaDir folders and @SynoEAStream/@SynoResource
# sidecars, recycle bins and snapshots (#431), plus macOS __MACOSX folders.
NAS_METADATA_DIRS = frozenset({"@eadir", "#recycle", "#snapshot", "@recycle", ".@__thumb", "__macosx"})
NAS_METADATA_SUFFIXES = ("@synoeastream", "@synoresource")


def is_nas_metadata(path: str) -> bool:
    parts = [part.lower() for part in os.path.normpath(path).split(os.sep)]
    return any(part in NAS_METADATA_DIRS for part in parts) or parts[-1].endswith(NAS_METADATA_SUFFIXES)


def is_macos_metadata(path: str) -> bool:
    """AppleDouble "._book.epub" resource forks and .DS_Store (#1242): never books."""
    name = os.path.basename(path)
    return name.startswith("._") or name == ".DS_Store"


def is_supported(path: str) -> bool:
    if is_temp_file(path) or path.endswith(SIDECAR_SUFFIXES) or is_nas_metadata(path) \
            or is_macos_metadata(path):
        return False
    name = os.path.basename(path).lower()
    if name.endswith((".kfx-zip", ".fb2.zip")):
        return True
    _, ext = os.path.splitext(name)
    return ext[1:] in SUPPORTED_EXTENSIONS


def _stat(path: str) -> Optional[Tuple[int, int]]:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _walk(root: str):
    """os.walk() without the imported files that wait there to be deleted (import_safety):
    each has a folder of its own, thousands of them during a big import."""
    for dirpath, dirs, files in os.walk(root):
        if import_safety.ASIDE in dirs:
            dirs.remove(import_safety.ASIDE)
        yield dirpath, dirs, files


def existing_files(root: str) -> List[str]:
    """Supported files under ``root``, oldest first."""
    found = []
    for dirpath, _dirs, files in _walk(root):
        for name in files:
            fp = os.path.join(dirpath, name)
            if is_supported(fp):
                try:
                    found.append((os.stat(fp).st_mtime, fp))
                except OSError:
                    continue
    found.sort()
    return [fp for _, fp in found]


def has_pending_files(root: str) -> bool:
    """Whether a book just arrived that may have no job yet. Older files don't count: a file
    of an ignored format, or one CWA can't delete, stays here for good."""
    since = time.time() - max(60.0, 3 * poll_interval_for("CWA_INGEST_POLL_INTERVAL"))
    ignored = cwa_ingest_batch.read_settings()["ignored_formats"]
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(dirpath, name)
            if not is_supported(path) or os.path.splitext(name)[1][1:].lower() in ignored:
                continue
            try:
                if os.stat(path).st_ctime >= since:
                    return True
            except OSError:
                continue
    return False


def cleanup_stale_temps(root: str, minutes: int, now: Optional[float] = None) -> int:
    """Delete partial downloads older than ``minutes``. Returns how many."""
    if minutes <= 0 or not os.path.isdir(root):
        return 0
    cutoff = (now or time.time()) - minutes * 60
    removed = 0
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            fp = os.path.join(dirpath, name)
            if not is_temp_file(fp):
                continue
            try:
                if os.stat(fp).st_mtime < cutoff:
                    os.remove(fp)
                    removed += 1
            except OSError:
                continue
    if removed:
        log.info("deleted %s stale temp file(s) older than %s minutes", removed, minutes)
    return removed


# ── status files the UI reads ─────────────────────────────────────────────
def _now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write(path: str, text: str) -> None:
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError as e:
        log.warning("could not write %s: %s", path, e)


def write_status(state: str, filename: str = "", detail: Optional[str] = None) -> None:
    """Same lines as the bash service: ``processing:<file>:<time>``,
    ``error:<file>:<code>:<time>``, ``idle``..."""
    if state == "idle":
        line = "idle"
    elif detail is not None:
        line = f"{state}:{filename}:{detail}:{_now_text()}"
    else:
        line = f"{state}:{filename}:{_now_text()}"
    _atomic_write(status_file(), line + "\n")


def _touch(path: str) -> None:
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a"):
            os.utime(path, None)
    except OSError as e:
        log.warning("could not touch %s: %s", path, e)


def _age(path: str) -> Optional[float]:
    try:
        return max(0.0, time.time() - os.stat(path).st_mtime)
    except OSError:
        return None


# ── queueing ──────────────────────────────────────────────────────────────
class Submitter:
    """Turns watcher events into jobs, dropping repeats.

    A path already queued or running is folded into that job (dedupe key).
    A path queued in the last ``ttl`` seconds with the same size and mtime is
    skipped, as the bash service's "recent" markers did, so inotify's
    close_write + moved_to pairs and the startup sweep do not import twice.
    Unless its job is over and the file arrived after that: then somebody put
    the same file in the folder again.
    """

    def __init__(self, store: cwa_jobs.JobStore, ttl: Optional[float] = None):
        self.store = store
        self.ttl = _env_float("CWA_INGEST_RECENT_EVENT_TTL", 120.0) if ttl is None else ttl
        self._recent: Dict[str, Tuple[Optional[Tuple[int, int]], float, int]] = {}  # stat, when, job id
        self._pruned = 0.0

    def _prune(self, now: float) -> None:
        # Now and then only: it reads the whole list, and a big folder copied in is thousands of events.
        if len(self._recent) > 512 and not 0 <= now - self._pruned < 10:
            self._pruned = now
            for p in [p for p, (_s, t, _j) in self._recent.items() if now - t >= self.ttl]:
                self._recent.pop(p, None)

    def _is_repeat(self, path: str, st: Tuple[int, int], now: float) -> bool:
        seen = self._recent.get(path)
        if not seen or now - seen[1] >= self.ttl or seen[0] != st:
            return False
        job = self.store.get(seen[2])
        if job is None or not job.finished_at:
            return True
        # Copying or moving a file in sets its ctime, also when the mtime is kept. A file the
        # job left in the folder has an older one, so events for it start no second import.
        try:
            return os.stat(path).st_ctime <= job.finished_at
        except OSError:
            return True

    def submit(self, path: str, source: str = "watch") -> Optional[int]:
        if not is_supported(path):
            return None
        now = time.time()
        self._prune(now)
        st = _stat(path)
        if st is None:
            return None  # stale event for a file that is gone
        if self._is_repeat(path, st, now):
            return None
        job_id = self.store.enqueue(INGEST_KIND, {"path": path, "source": source}, lane=LANE_WRITER,
                                    dedupe_key=f"ingest:{path}", max_attempts=BUSY_MAX_ATTEMPTS,
                                    created_by="ingest-watcher")
        self._recent[path] = (st, now, job_id)
        log.info("queued %s (job %s, %s)", path, job_id, source)
        return job_id

    def submit_many(self, paths_in: List[str], source: str = "rescan") -> List[int]:
        """submit() for a folder's worth of files, committed in chunks, not per file."""
        now = time.time()
        self._prune(now)
        todo = []
        for path in paths_in:
            if not is_supported(path):
                continue
            st = _stat(path)
            if st is None:
                continue
            if self._is_repeat(path, st, now):
                continue
            todo.append((path, st))
        ids = self.store.enqueue_many(INGEST_KIND, [({"path": p, "source": source}, f"ingest:{p}") for p, _st in todo],
                                      lane=LANE_WRITER, max_attempts=BUSY_MAX_ATTEMPTS,
                                      created_by="ingest-watcher")
        for (p, st), job_id in zip(todo, ids):
            self._recent[p] = (st, now, job_id)
            log.info("queued %s (job %s, %s)", p, job_id, source)
        return ids


def write_retry_queue(store: cwa_jobs.JobStore, last: Optional[str] = None) -> str:
    """Files waiting because the processor was busy, one per line (the UI
    counts the lines). Returns the text written."""
    rows = store.con.execute(
        "SELECT payload FROM cwa_jobs WHERE kind = ? AND state = ? AND attempts > 0 ORDER BY id",
        (INGEST_KIND, cwa_jobs.QUEUED)).fetchall()
    lines = []
    for row in rows:
        payload = cwa_jobs._loads(row["payload"]) or {}
        if payload.get("path"):
            lines.append(payload["path"])
    text = "".join(p + "\n" for p in lines)
    if text != last:
        _atomic_write(retry_queue_file(), text)
    return text


# ── watchers ──────────────────────────────────────────────────────────────
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE_SELF = 0x00000400
IN_MOVE_SELF = 0x00000800
IN_Q_OVERFLOW = 0x00004000
IN_IGNORED = 0x00008000
IN_ONLYDIR = 0x01000000
IN_ISDIR = 0x40000000
IN_NONBLOCK = 0o4000
IN_CLOEXEC = 0o2000000
_EVENT = struct.Struct("iIII")
_WATCH_MASK = IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE | IN_DELETE_SELF | IN_MOVE_SELF | IN_ONLYDIR


class InotifyUnavailable(Exception):
    pass


class InotifyWatcher:
    """Recursive inotify on ``root`` through libc, no extra package.

    Calls ``on_file(path)`` for files closed after writing or moved in, and
    ``on_rescan(dir)`` for directories that appeared (their files may predate
    the watch) or when the kernel queue overflowed.
    Raises InotifyUnavailable when inotify cannot be used (ENOSPC included),
    so the caller can fall back to polling.
    """

    def __init__(self, root: str):
        self.root = root
        libc_name = ctypes.util.find_library("c") or "libc.so.6"
        try:
            self._libc = ctypes.CDLL(libc_name, use_errno=True)
            self._libc.inotify_init1.argtypes = [ctypes.c_int]
            self._libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        except (OSError, AttributeError) as e:
            raise InotifyUnavailable(f"no inotify in libc: {e}")
        self.fd = self._libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
        if self.fd < 0:
            raise InotifyUnavailable(f"inotify_init1 failed: {os.strerror(ctypes.get_errno())}")
        self._wd: Dict[int, str] = {}
        try:
            self._add_tree(root)
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1

    def _add(self, path: str) -> None:
        wd = self._libc.inotify_add_watch(self.fd, os.fsencode(path), _WATCH_MASK)
        if wd < 0:
            err = ctypes.get_errno()
            if err == errno.ENOSPC:
                raise InotifyUnavailable("out of inotify watches (fs.inotify.max_user_watches)")
            if err in (errno.ENOENT, errno.ENOTDIR):
                return  # vanished meanwhile
            raise InotifyUnavailable(f"inotify_add_watch({path}): {os.strerror(err)}")
        self._wd[wd] = path

    def _add_tree(self, top: str) -> None:
        self._add(top)
        for dirpath, dirs, _files in _walk(top):
            for d in dirs:
                self._add(os.path.join(dirpath, d))

    def read(self, timeout: float, on_file: Callable[[str], None], on_rescan: Callable[[str], None]) -> None:
        # poll(), not select(): select() cannot take a descriptor above 1023
        poller = select.poll()
        poller.register(self.fd, select.POLLIN)
        if not poller.poll(max(0, int(timeout * 1000))):
            return
        try:
            data = os.read(self.fd, 64 * 1024)
        except BlockingIOError:
            return
        offset = 0
        while offset + _EVENT.size <= len(data):
            wd, mask, _cookie, length = _EVENT.unpack_from(data, offset)
            raw = data[offset + _EVENT.size: offset + _EVENT.size + length]
            offset += _EVENT.size + length
            name = os.fsdecode(raw.split(b"\0", 1)[0]) if length else ""
            if mask & IN_Q_OVERFLOW:
                log.warning("inotify queue overflowed; rescanning %s", self.root)
                on_rescan(self.root)
                continue
            base = self._wd.get(wd)
            if mask & IN_IGNORED:
                self._wd.pop(wd, None)
                continue
            if base is None or not name:
                continue
            path = os.path.join(base, name)
            if mask & IN_ISDIR:
                if name != import_safety.ASIDE and mask & (IN_CREATE | IN_MOVED_TO):
                    self._add_tree(path)
                    on_rescan(path)
                continue
            if mask & (IN_CLOSE_WRITE | IN_MOVED_TO):
                on_file(path)
            elif mask & IN_CREATE and _is_hardlink(path):
                # A hardlink (Readarr, *arr "use hardlinks") arrives complete with
                # only IN_CREATE, never IN_CLOSE_WRITE (#1396). A new file written in
                # place has one link and waits for its close_write as before.
                on_file(path)


def _is_hardlink(path: str) -> bool:
    try:
        st = os.stat(path)
    except OSError:
        return False
    return st.st_nlink > 1 and st.st_size > 0


class PollWatcher:
    """The polling fallback (same rules as scripts/watch_fallback.py): a file
    is reported once per size/mtime, after two equal scans or once it is older
    than ``stabilize`` seconds. Files already present are reported on the
    first scan, so the startup sweep is built in."""

    def __init__(self, root: str, stabilize: float = 1.5):
        self.root = root
        self.stabilize = stabilize
        self._index: Dict[str, list] = {}
        for fp in self._files():
            st = _stat(fp)
            if st:
                self._index[fp] = [st, 1, False]

    def _files(self) -> Iterable[str]:
        for dirpath, _dirs, files in _walk(self.root):
            for name in files:
                yield os.path.join(dirpath, name)

    def scan(self, on_file: Callable[[str], None]) -> None:
        seen = set()
        ready = []
        for fp in self._files():
            seen.add(fp)
            st = _stat(fp)
            if st is None:
                continue
            entry = self._index.get(fp)
            if entry is None:
                self._index[fp] = [st, 0, False]
                continue
            if entry[0] == st:
                entry[1] = min(entry[1] + 1, 2)
            else:
                entry[0], entry[1], entry[2] = st, 0, False
            if not entry[2] and (entry[1] >= 2 or time.time() - st[1] / 1e9 >= self.stabilize):
                entry[2] = True
                ready.append((st[1], fp))
        for fp in [p for p in self._index if p not in seen]:
            self._index.pop(fp, None)
        for _mtime, fp in sorted(ready):
            on_file(fp)


def _truthy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def is_docker_desktop() -> bool:
    try:
        with open("/proc/sys/kernel/osrelease") as f:
            osr = f.read().lower()
        if "microsoft" in osr or "linuxkit" in osr:
            return True
    except OSError:
        pass
    try:
        with open("/proc/self/mountinfo") as f:
            mounts = f.read()
    except OSError:
        return False
    import re
    return bool(re.search(r"/host_mnt/|/Users/|osxfs|virtiofs.*docker", mounts, re.IGNORECASE))


def watch_mode() -> Tuple[str, str]:
    """('inotify' | 'poll', why). CWA_WATCH_MODE=poll or =inotify wins over the automatic
    choice: inotify suits a library on SMB/NFS whose ingest folder is on local disk."""
    forced = os.environ.get("CWA_WATCH_MODE", "").strip().lower()
    if forced in ("poll", "inotify"):
        return forced, "CWA_WATCH_MODE=" + forced
    if _truthy(os.environ.get("NETWORK_SHARE_MODE")):
        return "poll", "NETWORK_SHARE_MODE=true"
    if is_docker_desktop():
        return "poll", "Docker Desktop detected"
    return "inotify", "default"


def recover_on_start() -> None:
    """Undo what a crash mid-batch leaves behind."""
    write_status("idle")
    try:
        cwa_ingest_batch.settle_import()
    except Exception as e:  # noqa: BLE001 - the next import tries again; its books stay hidden
        log.warning("could not list the books of an interrupted import for review: %s", e)
    running = dirty_file() + ".running"
    if os.path.exists(running) and not os.path.exists(dirty_file()):
        try:
            os.replace(running, dirty_file())
            log.info("follow-up was interrupted last time; it will run again")
        except OSError:
            pass


@service("ingest-watcher")
def ingest_watcher(worker) -> None:
    stop = worker.stop_event
    root = watch_folder()
    store = cwa_jobs.JobStore(worker.db_path)
    try:
        recover_on_start()
        submitter = Submitter(store)
        while not os.path.isdir(root):
            log.warning("ingest folder %s does not exist; checking again in 30 s", root)
            if stop.wait(30):
                return
        os.makedirs(failed_dir(), exist_ok=True)
        try:
            import_safety.recover(root, cwa_ingest_batch.metadata_db(), shared_originals.books_dir())
        except Exception as e:  # noqa: BLE001 - what is set aside stays there until the next start
            log.warning("could not check the last imports before the restart: %s", e)

        mode, why = watch_mode()
        inotify = None
        if mode == "inotify":
            try:
                inotify = InotifyWatcher(root)
            except InotifyUnavailable as e:
                mode, why = "poll", str(e)
        poller = PollWatcher(root) if mode == "poll" else None
        log.info("watching %s (%s: %s)", root, mode, why)

        # The watches are already in place, so books that were waiting can be
        # queued now (oldest first); anything arriving meanwhile is folded in by
        # the dedupe. bash waited 2 s for inotifywait to arm; no need here.
        sweep_at = time.monotonic() + _env_float("CWA_INGEST_STARTUP_SWEEP_DELAY", 0.0)
        poll_interval = poll_interval_for("CWA_INGEST_POLL_INTERVAL")
        next_poll = 0.0
        next_cleanup = 0.0
        next_queue_file = 0.0
        queue_text = None

        def rescan(top: str) -> None:
            submitter.submit_many(existing_files(top), "rescan")

        while not stop.is_set():
            now = time.monotonic()
            if inotify is not None:
                if sweep_at is not None and now >= sweep_at:
                    rescan(root)
                    sweep_at = None
                wait = 1.0 if sweep_at is None else max(0.0, min(1.0, sweep_at - now))
                try:
                    inotify.read(wait, submitter.submit, rescan)
                except InotifyUnavailable as e:
                    log.warning("%s; switching to polling", e)
                    inotify.close()
                    inotify = None
                    poller = PollWatcher(root)
                    poller._index.clear()  # report everything present on the next scan
            else:
                if now >= next_poll:
                    poller.scan(lambda fp: submitter.submit(fp, "poll"))
                    next_poll = now + poll_interval
                stop.wait(min(1.0, max(0.05, next_poll - time.monotonic())))
            if now >= next_cleanup:
                cleanup_stale_temps(root, stale_temp_minutes())
                interval = stale_temp_interval()
                next_cleanup = now + (interval if interval > 0 else 60)
            if now >= next_queue_file:
                queue_text = write_retry_queue(store, queue_text)
                # A book imported while the last follow-up was running leaves the
                # dirty marker behind with no follow-up queued: queue one.
                if os.path.exists(dirty_file()):
                    enqueue_followup(store)
                next_queue_file = now + 2.0
        if inotify is not None:
            inotify.close()
    finally:
        store.close()


@service("import-settler")
def import_settler(worker) -> None:
    """Deletes imported files once their books are on the disk."""
    import_safety.service(worker, watch_folder(), cwa_ingest_batch.metadata_db, shared_originals.books_dir)


@service("originals-watcher")
def originals_watcher(worker) -> None:
    """Copies new books from the originals folder into the ingest folder."""
    kept_originals.run(worker.stop_event, is_supported)


# ── jobs ──────────────────────────────────────────────────────────────────
def enqueue_followup(store: cwa_jobs.JobStore) -> int:
    return store.enqueue(FOLLOWUP_KIND, {}, lane=LANE_LIGHT, dedupe_key=FOLLOWUP_KIND,
                         delay=_env_float("CWA_INGEST_BATCH_QUIET_SECONDS", 5.0),
                         max_attempts=FOLLOWUP_MAX_ATTEMPTS, created_by="ingest")


def _at_rest_before(interval: float) -> int:
    """mtime (ns) before which a file counts as finished: AT_REST_SECONDS ago, or ten
    check intervals for a slow setting."""
    return time.time_ns() - int(max(AT_REST_SECONDS, 10 * interval) * 1e9)


def _stable_checks(source: str) -> int:
    """How many equal looks in a row say a file is complete. The watcher queues a "watch" file
    when its writer closed it. One found in a new folder, by polling or at start may be halfway
    through a copy that is only pausing, so it takes all ``CHECKS`` of them."""
    if source == "watch":
        return max(2, _env_int("CWA_INGEST_STABLE_CONSEC_MATCH", 2))
    return max(2, _env_int("CWA_INGEST_STABLE_CHECKS", 6))


def wait_for_stable_file(path: str, ctx=None, source: str = "watch") -> bool:
    """False if the file disappears; True once its size and date held still for
    ``_stable_checks()``. Raises a retryable JobError while it is still being written:
    importing it then would cut the book short and delete the rest."""
    checks = _env_int("CWA_INGEST_STABLE_CHECKS", 6)
    consec = _stable_checks(source)
    interval = _env_float("CWA_INGEST_STABLE_INTERVAL", 0.5)
    try:
        if os.stat(path).st_mtime_ns < _at_rest_before(interval):
            return True     # not written to for a while: no copy is still running
    except OSError:
        return False
    last, same = None, 0
    for _ in range(max(checks, consec + 2)):
        if ctx is not None:
            ctx.check_cancelled()
        seen = _stat(path)
        if seen is None:
            return False
        if seen == last:
            same += 1
            if same >= consec - 1:
                return True
        else:
            same, last = 0, seen
        time.sleep(interval)
    attempts = getattr(getattr(ctx, "job", None), "attempts", 1) or 1
    raise JobError("the file is still being copied", retryable=True, backoff=min(120.0, 5.0 * attempts))


def processor_command(*args: str) -> List[str]:
    custom = os.environ.get("CWA_INGEST_PROCESSOR_CMD")
    if custom:
        return [custom, *args]
    return [sys.executable, os.path.join(paths.scripts_dir(), "ingest_processor.py"), *args]


# ── the warm ingest runner ────────────────────────────────────────────────
# One scripts/ingest_runner.py child per worker imports files one by one, so a
# file no longer pays ingest_processor's start-up (~0.5 s, ~2 s with the web
# app's modules) each time. CWA_INGEST_RUNNER=0, or a custom
# CWA_INGEST_PROCESSOR_CMD, starts ingest_processor.py per file as before.
RUNNER_START_TIMEOUT = 60.0


class IngestRunner(JsonChild):
    name = "ingest runner"

    def __init__(self):
        super().__init__()
        self.jobs = 0

    @staticmethod
    def command() -> List[str]:
        custom = os.environ.get("CWA_INGEST_RUNNER_CMD")
        if custom:
            return custom.split()
        return [sys.executable, os.path.join(paths.scripts_dir(), "ingest_runner.py")]

    def start(self) -> None:
        self.spawn(self.command(), env=dict(os.environ), cwd=None, start_timeout=RUNNER_START_TIMEOUT)
        self.jobs = 0
        log.info("ingest runner started (pid %s)", self.proc.pid)


_runner: Optional[IngestRunner] = None
_runner_lock = threading.Lock()


def runner_enabled() -> bool:
    if os.environ.get("CWA_INGEST_PROCESSOR_CMD"):
        return False
    return os.environ.get("CWA_INGEST_RUNNER", "1").strip().lower() not in ("0", "false", "no", "off")


def _runner_max_jobs() -> int:
    try:
        return max(1, int(os.environ.get("CWA_INGEST_RUNNER_MAX_JOBS", "200")))
    except ValueError:
        return 200


def _warm_runner() -> IngestRunner:
    global _runner
    with _runner_lock:
        if _runner is None:
            _runner = IngestRunner()
        runner = _runner
    if runner.alive() and runner.jobs >= _runner_max_jobs():
        runner.stop()          # recycle: fresh memory, fresh module state
    if not runner.alive():
        runner.start()
    return runner


def stop_runner() -> None:
    with _runner_lock:
        runner = _runner
    if runner is not None:
        runner.stop()


def _import_in_runner(ctx, path: str, timeout: float) -> Optional[Tuple[int, dict]]:
    """ingest_processor's exit code for ``path``, imported by the warm runner, and what became
    of the file (ingest_processor.last_outcome). None when the runner cannot start (the caller
    then runs the script)."""
    try:
        runner = _warm_runner()
    except ChildDied as e:
        log.warning("%s; importing with a separate process instead", e)
        return None
    deadline = time.monotonic() + timeout
    with ctx.adopt(runner.proc):
        try:
            runner.send({"op": "run", "job": ctx.job.id, "path": path})
            while True:
                if ctx.cancel_event.is_set() or ctx.lost_event.is_set():
                    runner.stop()
                    ctx.check_cancelled()
                if time.monotonic() > deadline:
                    runner.stop()
                    raise CommandTimeout(f"ingest runner timed out after {timeout:.0f} s", timeout)
                msg = runner.read(0.5)
                if msg is None or msg.get("op") != "done" or msg.get("job") != ctx.job.id:
                    continue
                runner.jobs += 1
                if msg.get("error"):
                    log.error("importing %s failed: %s", path, msg["error"])
                return int(msg.get("exit") or 0), msg.get("outcome") or {}
        except ChildDied as e:
            runner.stop()
            ctx.check_cancelled()  # a cancel kills the runner too; report it as the cancel
            raise JobError(f"ingest runner died while importing: {e}", retryable=False)


def _import_file(ctx, path: str, timeout: float) -> Tuple[int, dict]:
    if runner_enabled():
        done = _import_in_runner(ctx, path, timeout)
        if done is not None:
            return done
    return ctx.run(processor_command(path), timeout=timeout, check=False, capture=False).returncode, {}


def followup_command() -> List[str]:
    custom = os.environ.get("CWA_INGEST_POST_BATCH_CMD")
    if custom:
        return [custom]
    return processor_command("--post-batch-follow-up")


def move_to_failed(path: str, reason: str) -> Optional[str]:
    """The copy's path, or None when there is no room for one: then the file stays put."""
    try:
        target = ingest_files.keep_copy(
            path, failed_dir(), f"{time.strftime('%Y%m%d_%H%M%S')}_{reason}_{ingest_files.book_name(path)}")
    except OSError as e:
        log.warning("could not copy %s to failed/, so it stays where it is: %s", path, e)
        return None
    try:
        os.remove(path)
    except OSError:
        pass
    return target


def _process_one(ctx, path: str) -> dict:
    """Import one file with ingest_processor.py. Returns the job result, or
    raises JobError."""
    name = os.path.basename(path)
    timeout = safety_timeout_seconds()
    ctx.progress(message=f"importing {name}")
    write_status("processing", name)
    try:
        try:
            code, outcome = _import_file(ctx, path, timeout)
        except CommandTimeout:
            log.error("SAFETY TIMEOUT: %s took longer than %.0f s; moving it to failed/", path, timeout)
            write_status("safety_timeout", name)
            backup = move_to_failed(path, "safety_timeout")
            raise JobError(f"safety timeout after {timeout:.0f} s; "
                           + (f"file moved to {backup}" if backup else "the file stays in the ingest folder"),
                           retryable=False)
        if code == 0:
            write_status("completed", name)
            _touch(last_success_file())
            enqueue_followup(ctx.store)
            return {"path": path, "exit": 0, **outcome}
        if code == BUSY_EXIT:
            write_status("queued", name)
            raise JobError("ingest processor busy", retryable=True,
                           backoff=_env_float("CWA_INGEST_BUSY_BACKOFF", BUSY_BACKOFF_SECONDS))
        write_status("error", name, str(code))
        raise JobError(f"ingest processor exited with {code}", retryable=False)
    finally:
        write_status("idle")


@handler(INGEST_KIND, lane=LANE_WRITER, lease_seconds=60.0)
def ingest_file(ctx, payload):
    path = payload.get("path") or ""
    if not os.path.exists(path):
        return {"skipped": "missing"}
    # "ready": CWA itself wrote the file and renamed it into place (a web upload), so
    # it is complete; only files copied in by other programs need the size check.
    if not payload.get("ready") and not wait_for_stable_file(path, ctx, payload.get("source") or "watch"):
        return {"skipped": "vanished"}
    if cwa_ingest_batch.enabled():
        settings = cwa_ingest_batch.read_settings()
        if cwa_ingest_batch.eligible(path, settings):
            return run_batch(ctx, path, settings)
    return _process_one(ctx, path)


# ── batched EPUB import ───────────────────────────────────────────────────
class _Outcome:
    __slots__ = ("result", "error", "retryable", "backoff")

    def __init__(self, result=None, error=None, retryable=False, backoff=None):
        self.result, self.error, self.retryable, self.backoff = result, error, retryable, backoff


def _settle_one(ctx, path: str) -> _Outcome:
    try:
        return _Outcome(result=_process_one(ctx, path))
    except JobError as e:
        return _Outcome(error=str(e), retryable=e.retryable, backoff=e.backoff)


def _changed_since(snapshot: Dict[str, Optional[Tuple[int, int]]]) -> set:
    return {p for p, st in snapshot.items() if _stat(p) != st}


def write_progress(data: dict) -> None:
    path = os.environ.get("CWA_INGEST_PROGRESS_FILE") or paths.config_path("cwa_ingest_progress.json")
    _atomic_write(path, json.dumps(data) + "\n")


def _queued_ingest_jobs(store: cwa_jobs.JobStore) -> int:
    row = store.con.execute("SELECT COUNT(*) FROM cwa_jobs WHERE kind = ? AND state = ?",
                            (INGEST_KIND, cwa_jobs.QUEUED)).fetchone()
    return int(row[0])


def run_batch(ctx, lead_path: str, settings: dict) -> dict:
    """Import the lead job's EPUB together with up to CWA_INGEST_BATCH_LIMIT-1
    other waiting ones. Each job still ends on its own: done, failed or retry."""
    batch_mod = cwa_ingest_batch
    members = [(None, lead_path)]          # (extra job or None for the lead, path)
    for job in ctx.claim_more(batch_mod.batch_limit() - 1):
        p = job.payload.get("path") or ""
        if not os.path.exists(p):
            ctx.complete_extra(job.id, {"skipped": "missing"})
        elif batch_mod.eligible(p, settings):
            members.append((job, p))
        else:
            ctx.release_extra(job.id)      # its own turn, through ingest_processor
    # The lead waited for a stable size; the rest get one shared check.
    if len(members) > 1:
        snapshot = {p: _stat(p) for job, p in members if job is not None and not job.payload.get("ready")}
        interval = _env_float("CWA_INGEST_STABLE_INTERVAL", 0.5)
        # Files untouched for a while (a folder dropped in earlier, a backlog) need no
        # second look; only a recently written one can still be growing.
        at_rest = _at_rest_before(interval)
        if snapshot and any(st is None or st[1] >= at_rest for st in snapshot.values()):
            time.sleep(interval * max(_stable_checks(job.payload.get("source") or "watch") - 1
                                      for job, p in members if p in snapshot))
        moving = _changed_since(snapshot)
        if moving:
            kept = []
            for job, p in members:
                if job is not None and p in moving:
                    ctx.release_extra(job.id)
                else:
                    kept.append((job, p))
            members = kept

    n = len(members)
    started = time.time()
    outcomes: Dict[int, _Outcome] = {}
    # "import" manifests (download requests, web uploads naming their uploader);
    # eligible() already sent every other kind the per-file way.
    manifests = {i: m for i, (_job, p) in enumerate(members) if (m := batch_mod.import_manifest(p))}
    imported_refs: List[str] = []
    write_status("processing", batch_mod.summary_line(n))
    write_progress({"state": "importing", "batch": n, "done": 0,
                    "queued": _queued_ingest_jobs(ctx.store), "started_at": started})
    ctx.progress(message=f"importing {batch_mod.summary_line(n)}")
    workdir = batch_mod.new_workdir()
    added_ids: List[int] = []
    places: Dict[tuple, library_books.Place] = {}
    libraries = library_books.Lookup(paths.app_db_path())   # read once for the whole batch
    recovered = 0
    per_file: List[int] = []
    try:
        # "Prevent exact duplicate imports": set aside files imported before, byte for byte.
        # "Skip books with the same Hardcover ID": also those of a book the library has.
        repeats, hashes, waits = {}, {}, set()
        by_id = hardcover_id_match.enabled(settings, settings["automerge"])
        if settings.get("prevent_exact_duplicates") or by_id:
            exact, same_id, later = {}, {}, set()
            if settings.get("prevent_exact_duplicates"):
                exact, hashes = batch_mod.find_repeats([p for _, p in members])
            if by_id:
                same_id, later = batch_mod.find_same_hardcover_id(
                    [(p, batch_mod.ingest_uuid(getattr(job or ctx.job, "id", None), p)) for job, p in members])
            repeats = {**same_id, **exact}
            for i in list(repeats):
                path = members[i][1]
                kept = bool((manifests.get(i) or {}).get("kept_original"))
                if not kept and not original_uploads.quarantine(path):
                    del repeats[i]          # no copy kept: import it as usual instead
            # Into the libraries before the files go: after a crash nothing says which ones they were for.
            batch_mod.add_to_libraries([{"book_id": book_id, "existing": True,
                                         "place": _place(members[i][1], manifests.get(i), places, libraries)}
                                        for i, book_id in repeats.items()])
            for i in repeats:
                path = members[i][1]
                kept = bool((manifests.get(i) or {}).get("kept_original"))
                log.info("%s %s book id %s; %s", os.path.basename(path),
                         "is an exact copy of a file already imported as" if i in exact else "has the Hardcover ID of",
                         repeats[i],
                         "the original stays where it is" if kept else "kept in processed_books/duplicates")
                ref = batch_mod.finish_manifest(path, manifests.get(i), repeats[i])
                if ref:
                    imported_refs.append(ref)
                batch_mod.remove_source(path, libraries)
                outcomes[i] = _Outcome(result={"path": path, "duplicate": True, "repeat": True,
                                               "book_id": repeats[i]})
            # Copies of another file in this batch wait for the next one: it finds the book then.
            first: Dict[str, int] = {}
            waits = {i for i in range(n) if i in hashes and i not in repeats and first.setdefault(hashes[i][0], i) != i}
            waits |= later - repeats.keys()
        todo = [i for i in range(n) if i not in repeats and i not in waits]
        prepared: List[dict] = [{"error": "repeat upload", "repeat": True} for _ in members]
        try:
            for i, item in zip(todo, batch_mod.prepare_all([members[i][1] for i in todo], workdir,
                                                           settings["kindle_epub_fixer"])):
                prepared[i] = item
        except Exception as e:  # e.g. the fixer's child process could not start
            log.error("preparing the batch failed (%s: %s); importing these %s book(s) one by one",
                      type(e).__name__, e, len(todo))
            for i in todo:
                prepared[i] = {"error": f"batch preparation failed: {e}", "per_file": True}
        ready = [i for i, item in enumerate(prepared) if "error" not in item]
        for i, item in enumerate(prepared):
            if item.get("repeat"):
                continue
            if item.get("busy"):
                outcomes[i] = _Outcome(error=item["error"], retryable=True,
                                       backoff=_env_float("CWA_INGEST_BUSY_BACKOFF", BUSY_BACKOFF_SECONDS))
            elif "error" in item:
                log.info("%s goes the per-file way: %s", os.path.basename(members[i][1]), item["error"])
                per_file.append(i)
        results: List[Optional[dict]] = [None] * n
        if ready:
            for i in ready:
                job = members[i][0] or ctx.job
                marker = batch_mod.ingest_uuid(getattr(job, "id", None), members[i][1])
                if marker:
                    prepared[i]["uuid"] = marker
            import_safety.note_batch({members[i][1]: prepared[i].get("uuid") for i in ready})
            try:
                writer = batch_mod.writer_module().get_writer(paths.library_dir())
                batch_mod.begin_import()
                got = batch_mod.import_batch(writer, [prepared[i] for i in ready], settings["automerge"],
                                             timeout=safety_timeout_seconds())
                for i, res in zip(ready, got):
                    results[i] = res
            except Exception as e:
                retryable = bool(getattr(e, "retryable", False))
                if retryable:
                    log.warning("library not ready (%s); %s book(s) will retry", e, len(ready))
                    for i in ready:
                        outcomes[i] = _Outcome(error=f"library writer: {e}", retryable=True, backoff=30.0)
                else:
                    log.error("batched import failed (%s); importing these %s book(s) one by one", e, len(ready))
                    per_file.extend(ready)
        good = {i: res for i, res in enumerate(results)
                if res and "error" not in res and res.get("book_id") is not None}
        batch_mod.add_to_libraries([{"book_id": int(res["book_id"]),
                                     "existing": bool(res.get("duplicate") or res.get("merged")),
                                     "place": _place(members[i][1], manifests.get(i), places, libraries)}
                                    for i, res in good.items()])
        stay = set(batch_mod.set_aside({members[i][1]: res["book_id"] for i, res in good.items()}))
        # remembered by file name for every import (download sources look it up);
        # the hash only when "Prevent exact duplicate imports" took one
        batch_mod.record_hashes([(*(hashes.get(i) or ("", _file_size(prepared[i]["staged"]))), int(res["book_id"]),
                                  os.path.basename(members[i][1])) for i, res in good.items()
                                 if not res.get("duplicate") and members[i][1] not in stay])
        for i in ready:
            if members[i][1] in stay:    # a retry finds its book by the uuid
                outcomes[i], results[i] = _Outcome(error="the disk could not store the book", retryable=True, backoff=30.0), None
        imported_names: List[str] = []
        for_review: List[dict] = []
        for i in ready:
            res = results[i]
            if res is None:
                continue
            path = members[i][1]
            staged = prepared[i]["staged"]
            if "error" in res:
                if batch_mod.backup(staged, "failed"):
                    batch_mod.finish_manifest(path, manifests.get(i), None, f"Import failed: {res['error']}")
                    batch_mod.remove_source(path, libraries)
                else:
                    log.error("%s could not be copied to processed_books/failed, so it stays in the ingest folder", path)
                outcomes[i] = _Outcome(error=f"calibre: {res['error']}")
            elif res.get("duplicate"):
                # as ingest_processor: a duplicate request maps to the book already there
                ref = batch_mod.finish_manifest(path, manifests.get(i), res.get("book_id"))
                if ref:
                    imported_refs.append(ref)
                batch_mod.remove_source(path, libraries)
                outcomes[i] = _Outcome(result={"path": path, "duplicate": True, "book_id": res.get("book_id")})
            else:
                # the originals folder still has the file: no second copy of it
                if settings["backup_imports"] and not (manifests.get(i) or {}).get("kept_original"):
                    batch_mod.backup(staged, "imported")
                imported_names.append(os.path.splitext(os.path.basename(staged))[0])
                ref = batch_mod.finish_manifest(path, manifests.get(i), int(res["book_id"]))
                if ref:
                    imported_refs.append(ref)
                batch_mod.remove_source(path, libraries)
                if res.get("recovered"):
                    recovered += 1   # committed by a batch whose worker died; no new row
                added_ids.append(int(res["book_id"]))
                manifest = manifests.get(i) or {}
                for_review.append({**book_review.origin(path, paths.ingest_dir(), manifest.get("uploaded_by"),
                                                        manifest.get("client_ref")),
                                   "book_id": int(res["book_id"]), "merged": bool(res.get("merged"))})
                outcomes[i] = _Outcome(result={"path": path, "book_id": res["book_id"],
                                               "merged": bool(res.get("merged"))})
        merged_ids = [o.result["book_id"] for o in outcomes.values()
                      if o.result and o.result.get("merged") and o.result.get("book_id") is not None]
        batch_mod.clear_overwritten_origins([int(b) for b in merged_ids], settings["automerge"])
        batch_mod.record_for_review(for_review)
        if ready:
            batch_mod.settle_import()
        if imported_names:
            batch_mod.log_imports(imported_names, settings["backup_imports"])
            _touch(dirty_file())
            _touch(last_success_file())
        log.info("batch: %s added%s, %s duplicate, %s failed, %s per-file, %.1f s",
                 len(added_ids) - recovered,
                 f" ({recovered} already in from an interrupted batch)" if recovered else "",
                 sum(1 for o in outcomes.values() if o.result and o.result.get("duplicate")),
                 sum(1 for o in outcomes.values() if o.error and not o.retryable), len(per_file),
                 time.time() - started)
    finally:
        libraries.close()
        shutil.rmtree(workdir, ignore_errors=True)
        write_status("idle")

    # Steps that need the web app's modules run as their own job on the light
    # lane, so the next batch can start; and only when one of them is on.
    if added_ids and batch_mod.post_import_needed(added_ids):
        payload = {"book_ids": added_ids}
        if fetch_lane() and _setting("auto_metadata_fetch_enabled", 0):
            queue_fetch(ctx.store, payload)
        else:
            ctx.store.enqueue(POST_IMPORT_KIND, payload, lane=LANE_LIGHT,
                              max_attempts=POST_IMPORT_MAX_ATTEMPTS, created_by="ingest")
    if imported_refs:
        notify_imported_requests(imported_refs)
    if any(i not in manifests or not manifests[i].get("client_ref")
           for i, o in outcomes.items() if o.result and not o.result.get("duplicate")):
        notify_open_requests()   # a book with no request manifest: match open requests by title
    for i in per_file:
        outcomes[i] = _settle_one(ctx, members[i][1])
    if added_ids or per_file:
        enqueue_followup(ctx.store)
    write_progress({"state": "idle", "last_batch": n, "added": len(added_ids),
                    "seconds": round(time.time() - started, 2), "finished_at": time.time(),
                    "queued": _queued_ingest_jobs(ctx.store)})

    done = []
    for i, (job, _p) in enumerate(members):
        if job is None:
            continue
        if i in waits:
            ctx.release_extra(job.id)
            continue
        o = outcomes.get(i) or _Outcome(error="not processed", retryable=True, backoff=5.0)
        if o.error is None:
            done.append((job.id, o.result))
        else:
            ctx.fail_extra(job.id, o.error, retryable=o.retryable, backoff=o.backoff)
    if done:  # one commit for the batch, not one per job
        ctx.complete_extras(done)
    lead = outcomes.get(0) or _Outcome(error="not processed", retryable=True, backoff=5.0)
    if lead.error is not None:
        raise JobError(lead.error, retryable=lead.retryable, backoff=lead.backoff)
    return dict(lead.result, batch=n)


def _place(path: str, manifest: Optional[dict], cache: Dict[tuple, library_books.Place],
           libraries: library_books.Lookup) -> library_books.Place:
    """Where this file goes (library_books.place), read once per uploader, choice and folder."""
    manifest = manifest or {}
    uploaded_by, chosen = manifest.get("uploaded_by"), manifest.get("libraries")
    key = (library_books.subfolder(path, paths.ingest_dir()), uploaded_by, tuple(chosen) if chosen is not None else None)
    if key not in cache:
        cache[key] = library_books.place(paths.app_db_path(), path, paths.ingest_dir(),
                                         uploaded_by=uploaded_by, libraries=chosen, lookup=libraries)
    return cache[key]


def _file_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def notify_imported_requests(refs: List[str]) -> None:
    """Tell the web app which download requests are now in the library (Requested shelf,
    send to e-reader), off this thread so the next batch need not wait for it."""
    def run():
        try:
            import ingest_processor
            for ref in refs:
                ingest_processor.notify_request_imported(ref)
        except Exception as e:  # noqa: BLE001 - best effort; the web app catches up on its own
            log.debug("Could not tell the web app about imported download requests: %s", e)
    threading.Thread(target=run, name="cwa-imported-requests", daemon=True).start()


def notify_open_requests() -> None:
    """Books a batch added carry no import manifest (those go per file), so a download source
    that writes none (Shelfmark) relies on the web app matching open requests by title. Ask it
    to check now, off this thread: the batch doesn't wait for the web app."""
    def run():
        try:
            import ingest_processor
            ingest_processor.notify_requests_waiting()
        except Exception as e:  # noqa: BLE001 - best effort; the Tasks page catches up too
            log.debug("Could not ask the web app to check open download requests: %s", e)
    threading.Thread(target=run, name="cwa-open-requests", daemon=True).start()


AT_REST_SECONDS = 5.0          # a file unmodified this long is not being copied any more
POST_IMPORT_MAX_ATTEMPTS = 20  # it retries while a per-file import holds ingest_processor's lock


FETCH_CHUNK = 25   # books per fetch job, so the first of a big batch are sent on without waiting for the last


def fetch_lane() -> bool:
    """Whether this worker looks metadata up on a lane of its own (cwa_metadata_jobs)."""
    return os.environ.get(cwa_jobs.FETCH_LANE_ENV) == "1"


def queue_fetch(store: cwa_jobs.JobStore, payload: dict) -> None:
    """Look the imported books up first, then run their post-import steps: auto-send
    needs the final metadata."""
    ids = payload["book_ids"]
    for start in range(0, len(ids), FETCH_CHUNK):
        chunk = ids[start:start + FETCH_CHUNK]
        store.enqueue(cwa_jobs.METADATA_FETCH_KIND, {"book_ids": chunk, "post_import": {"book_ids": chunk}},
                      lane=cwa_jobs.LANE_FETCH, created_by="ingest")


@handler(POST_IMPORT_KIND, lane=LANE_LIGHT, lease_seconds=60.0)
def ingest_post_import(ctx, payload):
    """Metadata fetch, auto-send, checksums for books a batch added."""
    ids = [int(i) for i in payload.get("book_ids") or []]
    if not ids:
        return {"skipped": "no books"}
    ctx.progress(message=f"post-import steps for {len(ids)} book(s)")
    args = ["--post-import", ",".join(map(str, ids))]
    if payload.get("fetched"):
        args.append("no-fetch")
    try:
        proc = ctx.run(processor_command(*args),
                       timeout=safety_timeout_seconds(), check=False, capture=False)
    except CommandTimeout as e:
        raise JobError(f"post-import steps: {e}", retryable=False)
    if proc.returncode == BUSY_EXIT:
        raise JobError("ingest processor busy", retryable=True,
                       backoff=_env_float("CWA_INGEST_BUSY_BACKOFF", BUSY_BACKOFF_SECONDS))
    if proc.returncode != 0:
        raise JobError(f"post-import steps exited with {proc.returncode}", retryable=False)
    return {"books": len(ids)}


def _active_ingest_jobs(store: cwa_jobs.JobStore) -> int:
    """Imports and their post-import steps still to run: the batch is not over."""
    row = store.con.execute(
        "SELECT COUNT(*) FROM cwa_jobs WHERE kind IN (?, ?) AND state IN (?, ?, ?)",
        (INGEST_KIND, POST_IMPORT_KIND, *cwa_jobs.ACTIVE_STATES)).fetchone()
    return int(row[0])


@handler(FOLLOWUP_KIND, lane=LANE_LIGHT, lease_seconds=60.0)
def ingest_followup(ctx, payload):
    dirty = dirty_file()
    if not os.path.exists(dirty):
        return {"skipped": "nothing imported"}
    quiet = _env_float("CWA_INGEST_BATCH_QUIET_SECONDS", 5.0)
    if _active_ingest_jobs(ctx.store):
        raise JobError("batch still importing", retryable=True, backoff=quiet)
    root = watch_folder()
    if os.path.isdir(root) and has_pending_files(root):
        raise JobError("books still waiting in the ingest folder", retryable=True, backoff=quiet)
    ages = [a for a in (_age(dirty), _age(last_success_file())) if a is not None]
    age = min(ages) if ages else quiet
    if age < quiet:
        raise JobError("batch not quiet yet", retryable=True, backoff=max(0.5, quiet - age))
    running = dirty + ".running"
    try:
        os.replace(dirty, running)
    except OSError:
        return {"skipped": "already taken"}
    log.info("post-batch follow-up triggered")
    try:
        proc = ctx.run(followup_command(), timeout=safety_timeout_seconds(), check=False, capture=False)
        ok = proc.returncode == 0
        detail = f"exited with {proc.returncode}"
    except CommandTimeout as e:
        ok, detail = False, str(e)
    except BaseException:
        _restore_dirty(running, dirty)
        raise
    if not ok:
        _restore_dirty(running, dirty)
        raise JobError(f"post-batch follow-up {detail}; will retry", retryable=True, backoff=30.0)
    try:
        os.remove(running)
    except OSError:
        pass
    log.info("post-batch follow-up completed")
    return {"ok": True}


def _restore_dirty(running: str, dirty: str) -> None:
    try:
        os.replace(running, dirty)
    except OSError:
        _touch(dirty)
