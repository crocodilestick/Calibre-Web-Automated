# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import atexit
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
import re
import shutil
import sqlite3
import fcntl
import threading
from datetime import datetime, timezone
from pathlib import Path

from cwa_plugin_store import plugin_store
from cwa_paths import paths  # standard library only; does not import cps
from cwa_kepub_names import kepub_names
from cwa_writer import AddResult, WriterError, library_writer  # the one way to change metadata.db
import ingest_files
import import_safety
import original_uploads
import book_review
import hardcover_id_match
import page_covers
import library_books
import series_volumes
import value_rules

# ── Lazy-initialization sentinels ──────────────────────────────────────────
# Heavy modules (GDrive sync, auto-send, metadata fetch, audiobook support,
# EPUB fixing) are NOT imported at module level.  All globals below start as
# None / empty.  initialize_runtime() loads cwa_db, the EPUB fixer, audiobook
# and requests; the web app's own modules (cps.*, about 1.5 s and 100 MB to
# import) load only when a step needs them: GDrive sync, metadata fetch, or the
# auto-send fallback (_ensure_cps()).  This lets process() fast-exit on
# missing/stale ingest targets and import a plain book without importing cps.
#
# process() can run many times in one process (scripts/ingest_runner.py keeps
# one warm for the job worker), so it holds the ingest lock only for the length
# of one import and keeps no per-file state in module globals.
#
# IMPORTANT:  Any code path that uses these globals MUST be reachable only
# AFTER initialize_runtime() has returned True.  If you add a new function
# that touches cwa_db, epub_fixer, audiobook, or requests, ensure it is only
# called from add_book_to_library(), add_format_to_book(), or another path
# gated by initialize_runtime().  Code that needs cps.* calls _ensure_cps()
# first and copes with it returning False.
# ───────────────────────────────────────────────────────────────────────────
_GDRIVE_AVAILABLE = False
_CPS_AVAILABLE = False
_gdriveutils = None
_cps_config = None
fetch_and_apply_metadata = None
TaskAutoSend = None
WorkerThread = None
_ub = None
CWA_DB = None
EPUBFixer = None
audiobook = None
requests = None
backup_destinations = {}
process_lock = None
_lock_depth = 0
_cps_loaded = False
_runtime_initialized = False

# Debounced duplicate scan timer
_duplicate_scan_timer = None
_duplicate_scan_lock = threading.Lock()

class ProcessLock:
    """Process lock based on flock(); the PID in the file is informational only.

    The kernel releases a flock() when its holder's descriptors close, including
    when the process dies, so a lock left behind by a crashed process is never
    held and needs no cleanup. The lock file is therefore never truncated before
    the lock is held and never unlinked: removing or replacing the path while
    another process holds (or waits on) the lock would let a third caller lock a
    different inode and run concurrently.
    """

    def __init__(self, lock_name="ingest_processor"):
        self.lock_name = lock_name
        self.lock_path = os.path.join(tempfile.gettempdir(), f"{lock_name}.lock")
        self.lock_file = None
        self.acquired = False

    def acquire(self, timeout=5):
        """Acquire the lock with timeout. Returns True if successful, False if another process has it."""
        try:
            # Open (or create) the lock file without truncating it, so a
            # contender never erases the PID written by the current owner.
            fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o666)
            self.lock_file = os.fdopen(fd, 'r+')

            # Try to acquire an exclusive lock with timeout
            start_time = time.time()
            while time.time() - start_time < timeout:
                try:
                    fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except (IOError, OSError):
                    # Lock is held by another live process (a dead holder's
                    # flock is released by the kernel), so wait and retry.
                    time.sleep(0.1)
                    continue

                # Successfully acquired lock, replace any old content with our PID
                self.lock_file.seek(0)
                self.lock_file.truncate()
                self.lock_file.write(str(os.getpid()))
                self.lock_file.flush()

                self.acquired = True
                print(f"[ingest-processor] Lock acquired successfully (PID: {os.getpid()})")
                return True

            # Timeout reached
            holding_pid = self._get_holding_pid()
            print(f"[ingest-processor] CANCELLING... ingest-processor initiated but is already running (PID: {holding_pid})")
            self.release()
            return False

        except Exception as e:
            print(f"[ingest-processor] Error acquiring lock: {e}")
            self.release()
            return False

    def _get_holding_pid(self):
        """Get the PID of the process holding the lock"""
        try:
            if self.lock_file:
                self.lock_file.seek(0)
                pid_str = self.lock_file.read().strip()
                return int(pid_str) if pid_str.isdigit() else "unknown"
        except:
            pass
        return "unknown"

    def release(self):
        """Release the lock"""
        if self.acquired and self.lock_file:
            try:
                # Clear our PID while we still hold the lock. The file itself
                # stays in place (see the class docstring).
                self.lock_file.seek(0)
                self.lock_file.truncate()
                self.lock_file.flush()
                fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_UN)
                self.lock_file.close()
                self.lock_file = None

                self.acquired = False
                print(f"[ingest-processor] Lock released (PID: {os.getpid()})")
            except Exception as e:
                print(f"[ingest-processor] Error releasing lock: {e}")
        elif self.lock_file:
            # Clean up even if we didn't successfully acquire
            try:
                self.lock_file.close()
                self.lock_file = None
            except:
                pass

def cleanup_lock():
    """Cleanup function for atexit"""
    if process_lock:
        process_lock.release()


def _acquire_ingest_lock(timeout: float = 10) -> bool:
    """Hold the ingest lock (re-entrant within this process). False when another
    process holds it past the timeout."""
    global process_lock, _lock_depth
    if _lock_depth:
        _lock_depth += 1
        return True
    lock = ProcessLock()
    if not lock.acquire(timeout=timeout):
        return False
    process_lock = lock
    _lock_depth = 1
    return True


def _release_ingest_lock() -> None:
    global process_lock, _lock_depth
    if not _lock_depth:
        return
    _lock_depth -= 1
    if _lock_depth == 0 and process_lock is not None:
        process_lock.release()
        process_lock = None

# Register cleanup function
atexit.register(cleanup_lock)


def get_app_db_path() -> str:
    """Resolve app.db path consistently with the main app config."""
    app_db_path = os.environ.get("CWA_APP_DB_PATH")
    if app_db_path:
        return app_db_path
    base_path = paths.config_dir()
    if base_path.endswith(".db"):
        if os.path.basename(base_path) != "app.db":
            return os.path.join(os.path.dirname(base_path), "app.db")
        return base_path
    return os.path.join(base_path, "app.db")


def _load_cps_settings_from_app_db() -> None:
    """Load minimal CPS settings needed for GDrive + internal HTTPS handling."""
    if not _cps_config:
        return
    try:
        app_db_path = get_app_db_path()
        with sqlite3.connect(app_db_path, timeout=30) as con:
            cur = con.cursor()
            row = cur.execute(
                "SELECT config_use_google_drive, config_google_drive_folder, "
                "config_calibre_dir, config_certfile, config_keyfile "
                "FROM settings LIMIT 1"
            ).fetchone()
            if not row:
                return

            _cps_config.config_use_google_drive = bool(row[0]) if row[0] is not None else False
            _cps_config.config_google_drive_folder = row[1]
            if row[2]:
                _cps_config.config_calibre_dir = row[2]
            if row[3]:
                _cps_config.config_certfile = row[3]
            if row[4]:
                _cps_config.config_keyfile = row[4]
    except Exception as e:
        print(f"[ingest-processor] WARN: Could not read CPS settings from app.db ({app_db_path}): {e}", flush=True)
        return
    # Automatic fetching needs these: the Hardcover provider reads its token from the config
    # object, saving a cover asks it for the library folder, and renaming a book's folder
    # for the file name rule. Read one by one, so an app.db that lacks a column still loads
    # the rest.
    for name, convert in (("config_hardcover_token", None), ("config_calibre_split", bool),
                          ("config_calibre_split_dir", None), ("config_unicode_filename", bool)):
        try:
            with sqlite3.connect(app_db_path, timeout=30) as con:
                row = con.execute(f"SELECT {name} FROM settings LIMIT 1").fetchone()
        except sqlite3.Error as e:
            print(f"[ingest-processor] WARN: Could not read {name} from app.db: {e}", flush=True)
            row = None
        value = row[0] if row else None
        setattr(_cps_config, name, convert(value) if convert else value)

def _ensure_project_root_on_path() -> None:
    cps_path = os.path.dirname(os.path.dirname(__file__))
    if cps_path not in sys.path:
        sys.path.append(cps_path)


def _load_runtime_dependencies() -> None:
    global CWA_DB, EPUBFixer, audiobook, requests
    if CWA_DB and EPUBFixer and audiobook and requests:
        return

    from cwa_db import CWA_DB as _CWA_DB
    from kindle_epub_fixer import EPUBFixer as _EPUBFixer
    import audiobook as _audiobook
    import requests as _requests

    CWA_DB = _CWA_DB
    EPUBFixer = _EPUBFixer
    audiobook = _audiobook
    requests = _requests


def _load_optional_cps_modules() -> None:
    global _GDRIVE_AVAILABLE, _CPS_AVAILABLE
    global _gdriveutils, _cps_config, fetch_and_apply_metadata, TaskAutoSend, WorkerThread, _ub

    if _GDRIVE_AVAILABLE and _CPS_AVAILABLE:
        return

    try:
        _ensure_project_root_on_path()

        # Import GDrive functionality
        try:
            from cps import gdriveutils as loaded_gdriveutils, config as loaded_cps_config
            _gdriveutils = loaded_gdriveutils
            _cps_config = loaded_cps_config
            _GDRIVE_AVAILABLE = True
            print("[ingest-processor] GDrive functionality available", flush=True)
            _load_cps_settings_from_app_db()
        except (ImportError, TypeError, AttributeError) as e:
            print(f"[ingest-processor] GDrive functionality not available: {e}", flush=True)
            _gdriveutils = None
            _cps_config = None
            _GDRIVE_AVAILABLE = False

        # Import auto-send and metadata functionality
        try:
            from cps.metadata_helper import fetch_and_apply_metadata as loaded_fetch_and_apply_metadata
            from cps.tasks.auto_send import TaskAutoSend as LoadedTaskAutoSend
            from cps.services.worker import WorkerThread as LoadedWorkerThread
            from cps import ub as loaded_ub
            from cps.calibre_init import init_calibre_db_from_app_db
            init_calibre_db_from_app_db(get_app_db_path())
            fetch_and_apply_metadata = loaded_fetch_and_apply_metadata
            TaskAutoSend = LoadedTaskAutoSend
            WorkerThread = LoadedWorkerThread
            _ub = loaded_ub
            _CPS_AVAILABLE = True
            print("[ingest-processor] Auto-send and metadata functionality available", flush=True)
        except ImportError as e:
            print(f"[ingest-processor] Auto-send/metadata functionality not available: {e}", flush=True)
            fetch_and_apply_metadata = None
            TaskAutoSend = None
            WorkerThread = None
            _ub = None
            _CPS_AVAILABLE = False

    except Exception as e:
        print(f"[ingest-processor] WARN: Unexpected error during CPS path setup: {e}", flush=True)
        _GDRIVE_AVAILABLE = False
        _CPS_AVAILABLE = False


def _ensure_processed_books_dirs() -> None:
    """Ensure processed backups directory structure exists so backups never crash on missing folders."""
    try:
        processed_root = paths.processed_books_dir()
        os.makedirs(processed_root, exist_ok=True)
        for name in ("converted", "imported", "fixed_originals", "failed"):
            os.makedirs(os.path.join(processed_root, name), exist_ok=True)
    except Exception as e:
        print(f"[ingest-processor] WARN: Could not ensure processed_books directories: {e}", flush=True)


def _load_backup_destinations() -> None:
    global backup_destinations
    try:
        backup_destinations = {
            entry.name: entry.path
            for entry in os.scandir(paths.processed_books_dir())
            if entry.is_dir()
        }
    except FileNotFoundError:
        # Fallback for test environments where /config might not exist
        backup_destinations = {}
    except Exception as e:
        print(f"[ingest-processor] WARN: Could not scan processed_books: {e}", flush=True)
        backup_destinations = {}


def initialize_runtime() -> bool:
    """Load the ingest runtime (not cps) after the target path has passed cheap
    validation. The caller holds the ingest lock (_acquire_ingest_lock)."""
    global _runtime_initialized

    if not _runtime_initialized:
        _ensure_project_root_on_path()
        _load_runtime_dependencies()
        _runtime_initialized = True
    # Cheap, and a warm runner must see folders made or removed since the last book
    _ensure_processed_books_dirs()
    _load_backup_destinations()
    return True


def _ensure_cps() -> bool:
    """Import the web app's modules (GDrive, metadata fetch, auto-send) the first
    time a step needs them. True when the auto-send/metadata part loaded."""
    global _cps_loaded
    if not _cps_loaded:
        _cps_loaded = True
        _load_optional_cps_modules()
    elif _cps_config is not None:
        _load_cps_settings_from_app_db()   # a warm runner picks up changed settings
    return _CPS_AVAILABLE


def _file_size(path) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _koreader_sync_maybe_on() -> bool:
    """False only when cwa.db says KOReader sync is off; True when it is on or the
    setting cannot be read here (cps's own check then decides)."""
    try:
        con = sqlite3.connect(f"file:{paths.cwa_db_path()}?mode=ro", uri=True, timeout=5)
        try:
            row = con.execute("SELECT koreader_sync_enabled FROM cwa_settings LIMIT 1").fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return True
    return bool(row and row[0])


def _gdrive_enabled_in_app_db() -> bool:
    try:
        with sqlite3.connect(f"file:{get_app_db_path()}?mode=ro", uri=True, timeout=30) as con:
            row = con.execute("SELECT config_use_google_drive FROM settings LIMIT 1").fetchone()
        return bool(row and row[0])
    except Exception:
        return False


def _is_missing_ingest_target(filepath: str) -> bool:
    return not os.path.isfile(filepath) and not os.path.isdir(filepath)

def gdrive_sync_if_enabled():
    """Sync Calibre library to Google Drive if enabled in app config."""
    if not _gdrive_enabled_in_app_db():
        return
    _ensure_cps()
    if _GDRIVE_AVAILABLE and getattr(_cps_config, "config_use_google_drive", False):
        try:
            _gdriveutils.updateGdriveCalibreFromLocal()
            print("[ingest-processor] GDrive sync completed.", flush=True)
        except Exception as e:
            print(f"[ingest-processor] WARN: GDrive sync failed: {e}", flush=True)

def get_internal_api_url(path):
    """Construct internal API URL, respecting SSL configuration"""
    port = os.getenv('CWA_PORT_OVERRIDE', '8083').strip()
    if not port.isdigit():
        port = '8083'
    
    protocol = "http"
    certfile = None
    keyfile = None
    if _cps_config:
        certfile = getattr(_cps_config, "config_certfile", None)
        keyfile = getattr(_cps_config, "config_keyfile", None)
    if not certfile and not keyfile:
        try:
            app_db_path = get_app_db_path()
            with sqlite3.connect(app_db_path, timeout=30) as con:
                cur = con.cursor()
                row = cur.execute(
                    "SELECT config_certfile, config_keyfile FROM settings LIMIT 1"
                ).fetchone()
                if row:
                    certfile, keyfile = row[0], row[1]
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not read TLS settings from app.db ({app_db_path}): {e}", flush=True)

    if certfile and keyfile and os.path.isfile(certfile) and os.path.isfile(keyfile):
        protocol = "https"
            
    if not path.startswith("/"):
        path = "/" + path
        
    return f"{protocol}://127.0.0.1:{port}{path}"


def get_internal_api_headers():
    """Headers that authenticate this process to the web app's internal endpoints."""
    from cwa_internal_auth import internal_headers
    return internal_headers()


def get_ingest_batch_dirty_file() -> str:
    return os.environ.get("CWA_INGEST_BATCH_DIRTY_FILE") or paths.config_path("cwa_ingest_batch_dirty")


def mark_ingest_batch_dirty() -> None:
    dirty_file = get_ingest_batch_dirty_file()
    try:
        dirty_dir = os.path.dirname(dirty_file)
        if dirty_dir:
            os.makedirs(dirty_dir, exist_ok=True)
        with open(dirty_file, "w", encoding="utf-8") as marker:
            marker.write(f"dirty_at={int(time.time())}\n")
        print(f"[ingest-processor] Marked ingest batch follow-up dirty: {dirty_file}", flush=True)
    except Exception as e:
        print(f"[ingest-processor] WARN: Failed to mark ingest batch follow-up dirty: {e}", flush=True)


def _post_internal_endpoint(path: str, payload: dict | None = None) -> bool:
    global requests
    if requests is None:
        import requests as loaded_requests
        requests = loaded_requests

    retryable_statuses = (500, 503)
    retryable_exceptions = (requests.exceptions.Timeout, requests.exceptions.ConnectionError)
    max_attempts = 2 if path == "/cwa-internal/reconnect-db" else 1

    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(
                get_internal_api_url(path),
                json=payload,
                headers=get_internal_api_headers(),
                timeout=5,
                verify=False,
            )
            if resp.status_code == 200:
                return True
            if resp.status_code in retryable_statuses and attempt < max_attempts:
                print(
                    f"[ingest-processor] WARN: Batch follow-up endpoint {path} returned "
                    f"{resp.status_code}; retrying once",
                    flush=True,
                )
                time.sleep(1)
                continue
            print(
                f"[ingest-processor] WARN: Batch follow-up endpoint {path} returned {resp.status_code}",
                flush=True,
            )
            return False
        except retryable_exceptions as e:
            if attempt < max_attempts:
                print(
                    f"[ingest-processor] WARN: Batch follow-up endpoint {path} failed transiently: "
                    f"{e}; retrying once",
                    flush=True,
                )
                time.sleep(1)
                continue
            print(f"[ingest-processor] WARN: Batch follow-up endpoint {path} failed: {e}", flush=True)
            return False
        except Exception as e:
            print(f"[ingest-processor] WARN: Batch follow-up endpoint {path} failed: {e}", flush=True)
            return False
    return False


def _invalidate_duplicate_cache() -> bool:
    try:
        from cwa_db import CWA_DB as _CWA_DB
        return bool(_CWA_DB().invalidate_duplicate_cache())
    except Exception as e:
        print(f"[ingest-processor] WARN: Could not mark the duplicate list as out of date: {e}", flush=True)
        return False


def run_post_batch_follow_up() -> int:
    """Run follow-up work once the ingest service observes a quiet dirty batch."""
    print("[ingest-processor] Running post-batch follow-up", flush=True)
    checks = [
        _post_internal_endpoint("/cwa-internal/reconnect-db"),
        _invalidate_duplicate_cache(),
        _post_internal_endpoint("/cwa-internal/queue-duplicate-scan"),
    ]
    if all(checks):
        print("[ingest-processor] Post-batch follow-up completed", flush=True)
        return 0
    print("[ingest-processor] WARN: Post-batch follow-up incomplete", flush=True)
    return 1


class NewBookProcessor:
    def __init__(self, filepath: str):
        def _normalize_format(value: str) -> str:
            if value is None:
                return ""
            value = str(value).strip()
            if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            return value.strip().lower()

        def _normalize_format_list(values):
            if values is None:
                return []
            if isinstance(values, str):
                values = values.split(',') if values else []
            return [
                _normalize_format(v) for v in values
                if v is not None and str(v).strip() != ""
            ]

        # Settings / DB
        self.db = CWA_DB()
        self.cwa_settings = self.db.cwa_settings

        # Core ingest settings
        self.auto_convert_on = self.cwa_settings['auto_convert']
        self.target_format = _normalize_format(self.cwa_settings['auto_convert_target_format'])
        self.ingest_ignored_formats = _normalize_format_list(self.cwa_settings['auto_ingest_ignored_formats'])

        # Add known temporary / partial extensions
        for tmp_ext in ("crdownload", "download", "part", "uploading", "temp"):
            if tmp_ext not in self.ingest_ignored_formats:
                self.ingest_ignored_formats.append(tmp_ext)

        self.convert_ignored_formats = _normalize_format_list(self.cwa_settings['auto_convert_ignored_formats'])
        self.convert_retained_formats = _normalize_format_list(self.cwa_settings.get('auto_convert_retained_formats', []))
        self.is_kindle_epub_fixer = self.cwa_settings['kindle_epub_fixer']

        # Formats
        self.supported_book_formats = {
            'acsm','azw','azw3','azw4','cbz','cbr','cb7','cbc','chm','djv','djvu','docm','docx','epub','fb2','fbz','htm','html','htmlz','kepub','kfx','kfx-zip','lit','lrf','markdown','md','mobi','odt','pdf','prc','pdb','pml','pmlz','rb','rtf','shtm','shtml','snb','tcr','text','textile','txtz','txt','xhtm','xhtml'
        }
        self.hierarchy_of_success = {
            'epub','kepub','lit','mobi','azw','azw3','fb2','fbz','azw4','prc','odt','lrf','pdb','cbz','pml','rb','cbr','cb7','cbc','chm','djvu','djv','snb','tcr','pdf','docx','docm','rtf','html','htm','xhtml','xhtm','shtml','shtm','htmlz','pmlz','txtz','md','markdown','textile','txt','text'
        }
        self.supported_audiobook_formats = {'m4b', 'm4a', 'mp4'}

        # Directories
        self.ingest_folder, self.library_dir, self.tmp_conversion_dir = self.get_dirs()
        self.ingest_folder = os.path.normpath(self.ingest_folder)
        # Ensure library_dir is consistent with the main app's config
        app_db_path = get_app_db_path()
        with sqlite3.connect(app_db_path, timeout=30) as con:
            cur = con.cursor()
            try:
                db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
                if db_path:
                    self.library_dir = db_path
            except Exception as e:
                print(f"[ingest-processor] WARN: Could not read config_calibre_dir from app.db ({app_db_path}), using default. Error: {e}", flush=True)

        Path(self.tmp_conversion_dir).mkdir(exist_ok=True)
        self.staging_dir = os.path.join(self.tmp_conversion_dir, "staging")
        Path(self.staging_dir).mkdir(exist_ok=True)

        # Current file
        self.filepath = filepath
        self.filename = os.path.basename(filepath)
        # The same file under the name its uploader gave it, once _process() has looked at it
        self._named_file: str | None = None
        # True once processed_books/failed has a copy of the file, or once the file became
        # another format of a book: only then may it leave the ingest folder without a book.
        self.failed_copy = False
        self.format_added = False
        self.can_convert, self.input_format = self.can_convert_check()
        # Determine if the file is already in the desired target format using normalized extensions
        self.is_target_format = (self.input_format.lower() == str(self.target_format).lower())

        # Calibre environment
        # HOME under the config dir (plugins); --no-sandbox when running as root
        self.calibre_env = paths.calibre_env()

        self.metadata_db = os.path.join(self.library_dir, "metadata.db")
        # Split library support
        self.split_library = self.get_split_library()
        if self.split_library:
            self.calibre_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = self.metadata_db
            self.library_dir = self.split_library["split_path"]

        # Track the last added Calibre book id(s) from calibredb output
        self.last_added_book_id: int | None = None
        # Set when the library writer was busy or timed out: main() then exits 2 and
        # keeps the file, so the ingest service (or job worker) tries it again.
        self.import_busy = False
        self.last_added_book_ids: list[int] = []
        self.format_book_id: int | None = None  # the book a format was added to
        # Set when calibredb merged the file into a book already in the library
        self.last_import_was_merge = False
        # User id from a web upload's manifest, to record who added the book
        self.uploaded_by: int | None = None
        # A copy from the originals folder, which still has the file (kept_originals.py)
        self.kept_original = False
        # The library ids chosen for a web upload; None when it didn't say
        self.libraries: list | None = None
        # client_ref of the download request this file answers, for the Review list
        self.request_ref: str | None = None
        # SHA-256 and size of the incoming file, set when original_uploads.enabled()
        self.original_sha256: str | None = None
        self.original_size = 0
        self.last_import_was_duplicate: bool = False
        self.duplicate_of: int | None = None  # the book the library already had, when known
        self._title_sort_regex = self._get_title_sort_regex()

    @staticmethod
    def _get_title_sort_regex() -> str:
        default_regex = (
            r'^(A|The|An|Der|Die|Das|Den|Ein|Eine|Einen|Dem|Des|Einem|Eines|Le|La|Les|L\'|Un|Une)\s+'
        )
        try:
            app_db_path = get_app_db_path()
            with sqlite3.connect(app_db_path, timeout=30) as con:
                cur = con.cursor()
                row = cur.execute(
                    "SELECT config_title_regex FROM settings LIMIT 1"
                ).fetchone()
                if row and row[0]:
                    return row[0]
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not read config_title_regex from app.db ({app_db_path}): {e}", flush=True)
        return default_regex

    def library_writer(self):
        """The library writer for this file's library (split library: books folder plus
        CALIBRE_OVERRIDE_DATABASE_PATH), so this process waits its turn instead of failing
        with "Another calibre program is running"."""
        return library_writer(self.library_dir, self.calibre_env)

    @staticmethod
    def _parse_added_book_ids(output: str) -> list[int]:
        """Parse calibredb stdout for the 'Added/Merged/Updated book ids: X[, Y, ...]' line and return IDs.

        Handles variations like 'Added book id: 4' or 'Merged book ids: 4, 5'.
        """
        try:
            import re
            m = re.search(r"(?:Added|Merged|Updated) book id[s]?:\s*([0-9,\s]+)", output, flags=re.IGNORECASE)
            if not m:
                return []
            nums = m.group(1)
            ids = [int(x.strip()) for x in nums.split(',') if x.strip().isdigit()]
            return ids
        except Exception:
            return []

    @staticmethod
    def _calibredb_ignored_duplicate(output: str) -> bool:
        """Return True when calibredb added nothing because the book exists.

        With automerge set to "ignore", a duplicate prints only the
        "not added as they already exist" notice and no Added/Merged ids.
        That is a successful no-op, not output that failed to parse, so
        the most-recently-modified fallback must not run for it.
        """
        normalized = " ".join((output or "").lower().split())
        return (
            "not added as they already exist" in normalized
            or "not added as it already exists" in normalized
        )

    def _fallback_last_added_book_id(self) -> None:
        """Fallback to the most recently modified book when calibredb output lacks IDs."""
        if self.last_added_book_id is not None:
            return
        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                cur = con.cursor()
                row = cur.execute(
                    "SELECT id FROM books ORDER BY last_modified DESC LIMIT 1"
                ).fetchone()
                if row:
                    self.last_added_book_id = int(row[0])
                    self.last_added_book_ids = [self.last_added_book_id]
                    print(
                        "[ingest-processor] WARN: Could not parse calibredb output; using most recently modified book ID.",
                        flush=True,
                    )
        except Exception as e:
            print(f"[ingest-processor] WARN: Failed to infer book ID after import: {e}", flush=True)

    def _register_title_sort_function(self, connection: sqlite3.Connection) -> bool:
        """Register title_sort SQL function on a raw SQLite connection."""
        try:
            import re
            title_pat = re.compile(self._title_sort_regex, re.IGNORECASE)

            def _title_sort(title):
                if title is None:
                    title = ""
                match = title_pat.search(title)
                if match:
                    prep = match.group(1)
                    title = title[len(prep):] + ', ' + prep
                return " ".join(str(title).split())

            connection.create_function("title_sort", 1, _title_sort)
            return True
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not register title_sort function: {e}", flush=True)
            return False

    def _apply_value_rules(self) -> None:
        """Tidy the new book's tags, series, publisher and language by the Metadata manager's
        rules. calibredb read them from the file itself, so this comes right after it."""
        rules = value_rules.load()
        if not rules.active() or not self.last_added_book_ids:
            return
        try:
            with self.library_writer().exclusive(), contextlib.closing(sqlite3.connect(self.metadata_db, timeout=30)) as con:
                if not self._register_title_sort_function(con):
                    return
                with con:
                    changed = value_rules.settle(con, self.last_added_book_ids, rules)
            value_rules.save_use(rules)
            if changed:
                print("[ingest-processor] Tidied the new book's tags by your rules", flush=True)
        except Exception as e:  # noqa: BLE001 - the book is in, with the values from its file
            print(f"[ingest-processor] WARN: Could not apply the tag rules: {e}", flush=True)

    def _drop_page_cover(self, book_file) -> None:
        """calibre makes a picture of the first page the cover of a book that has none. When
        that page is only text, leave the book without one: the web app draws a cover, and the
        metadata lookup may bring the real one."""
        if len(self.last_added_book_ids) != 1 or not page_covers.may_be_page(book_file):
            return
        try:
            with self.library_writer().exclusive(), contextlib.closing(sqlite3.connect(self.metadata_db, timeout=30)) as con:
                if not self._register_title_sort_function(con):
                    return
                if page_covers.drop(con, self.library_dir, self.last_added_book_ids[0], book_file):
                    print("[ingest-processor] This book has no cover of its own, only a first page of text. "
                          "Left without one.", flush=True)
        except Exception as e:  # noqa: BLE001 - the book is in; it keeps the page as its cover
            print(f"[ingest-processor] WARN: Could not check the new book's cover: {e}", flush=True)

    def _fix_unicode_path(self, book_id: int) -> None:
        """Rename the path calibredb add generated with ascii_filename() to the
        CWA-canonical form produced by get_valid_filename_shared().

        calibredb always uses its internal ascii_filename() UDF when constructing
        on-disk paths, which transliterates Unicode (e.g. CJK characters) to
        romanized ASCII regardless of any preference. For example, a book by
        小野不由美 lands at Xiao Ye Bu You Mei/... on disk even when the library
        is configured for Unicode filenames.

        CWA's web-UI edit/save path already calls get_valid_filename_shared() and
        preserves Unicode. This method applies the same logic immediately after
        calibredb add so ingest and the web UI produce consistent paths.
        """
        # Cheap check first: importing cps costs about a second, and only a book with a
        # non-ASCII title or author in a library that allows Unicode names needs it.
        try:
            con = sqlite3.connect(f"file:{self.metadata_db}?mode=ro", uri=True, timeout=30)
            try:
                names = con.execute(
                    "SELECT b.title, (SELECT a.name FROM authors a JOIN books_authors_link l ON a.id = l.author"
                    " WHERE l.book = b.id ORDER BY l.id LIMIT 1) FROM books b WHERE b.id = ?",
                    (int(book_id),)).fetchone()
            finally:
                con.close()
            if names is not None and all((v or "").isascii() for v in names):
                return  # calibre's ASCII path is already the right one
        except (sqlite3.Error, TypeError, ValueError):
            pass  # the full check below decides
        try:
            _ensure_project_root_on_path()
            from cps.utils.filename_sanitizer import get_valid_filename_shared
        except ImportError as e:
            print(f"[ingest-processor] WARN: filename_sanitizer unavailable; skipping path fix: {e}", flush=True)
            return

        try:
            with sqlite3.connect(get_app_db_path(), timeout=30) as con:
                row = con.execute(
                    "SELECT config_unicode_filename FROM settings LIMIT 1"
                ).fetchone()
            unicode_filename = bool(row[0]) if row and row[0] is not None else False
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not read unicode_filename setting; skipping path fix: {e}", flush=True)
            return

        if unicode_filename:
            return  # user wants ASCII filenames; calibredb already produced them

        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                if not self._register_title_sort_function(con):
                    print(f"[ingest-processor] INFO: Skipping path fix for book {book_id} (title_sort unavailable).", flush=True)
                    return
                cur = con.cursor()
                row = cur.execute(
                    """SELECT b.title, b.path,
                              (SELECT a.name FROM authors a
                               JOIN books_authors_link l ON a.id = l.author
                               WHERE l.book = b.id ORDER BY l.id ASC LIMIT 1)
                       FROM books b WHERE b.id = ?""",
                    (book_id,),
                ).fetchone()
                if not row:
                    return
                title, old_path, first_author = row
                first_author = first_author or "Unknown"

                try:
                    author_dir = get_valid_filename_shared(first_author, chars=96)
                    title_dir  = get_valid_filename_shared(title, chars=96)
                    new_name   = (get_valid_filename_shared(title, chars=42)
                                  + " - "
                                  + get_valid_filename_shared(first_author, chars=42))
                except ValueError as e:
                    print(f"[ingest-processor] WARN: Skipping path fix for book {book_id}: invalid filename: {e}", flush=True)
                    return

                new_path = f"{author_dir}/{title_dir} ({book_id})"
                if old_path == new_path:
                    return  # already correct (ASCII-only title/author, or already fixed)

                data_rows = cur.execute(
                    "SELECT id, name, format FROM data WHERE book = ?", (book_id,)
                ).fetchall()

                old_abs = os.path.join(self.library_dir, old_path)
                new_abs = os.path.join(self.library_dir, new_path)

                if os.path.exists(old_abs):
                    os.makedirs(os.path.dirname(new_abs), exist_ok=True)
                    shutil.move(old_abs, new_abs)
                elif not os.path.exists(new_abs):
                    print(f"[ingest-processor] WARN: Path fix skipped for book {book_id}: directory not found at {old_abs!r}", flush=True)
                    return

                for data_id, old_name, fmt in data_rows:
                    ext = fmt.lower()
                    src = os.path.join(new_abs, f"{old_name}.{ext}")
                    dst = os.path.join(new_abs, f"{new_name}.{ext}")
                    if src != dst and os.path.exists(src):
                        shutil.move(src, dst)
                    cur.execute("UPDATE data SET name = ? WHERE id = ?", (new_name, data_id))

                cur.execute("UPDATE books SET path = ? WHERE id = ?", (new_path, book_id))
                print(
                    f"[ingest-processor] INFO: Fixed path for book {book_id}: "
                    f"{old_path!r} → {new_path!r}",
                    flush=True,
                )
        except Exception as e:
            print(f"[ingest-processor] WARN: Failed to fix path for book {book_id}: {e}", flush=True)

    def get_split_library(self) -> dict[str, str] | None:
        """Checks whether or not the user has split library enabled. Returns None if they don't and the path of the Split Library location if True."""
        app_db_path = get_app_db_path()
        with sqlite3.connect(app_db_path, timeout=30) as con:
            cur = con.cursor()
            split_library = cur.execute('SELECT config_calibre_split FROM settings;').fetchone()[0]

            if split_library:
                split_path = cur.execute('SELECT config_calibre_split_dir FROM settings;').fetchone()[0]
                db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
                return {
                    "split_path": split_path,
                    "db_path": db_path,
                }
            else:
                return None


    def get_dirs(self) -> tuple[str, str, str]:
        ingest_folder = f"{paths.ingest_dir()}/"
        library_dir = f"{paths.library_dir()}/"
        tmp_conversion_dir = f"{paths.conversion_tmp_dir()}/"

        return ingest_folder, library_dir, tmp_conversion_dir


    def can_convert_check(self) -> tuple[bool, str]:
        """When the current filepath isn't of the target format, this function will check if the file is able to be converted to the target format,
        returning a can_convert bool with the answer"""
        can_convert = False
        input_format = Path(self.book_file).suffix[1:].lower()
        if input_format in self.supported_book_formats:
            can_convert = True
        return can_convert, input_format

    def is_supported_audiobook(self) -> bool:
        input_format = Path(self.book_file).suffix[1:].lower()
        if input_format in self.supported_audiobook_formats:
            return True
        else:
            return False

    def is_ignored(self) -> bool:
        """The admin set this format to be left alone, or it is a partial download."""
        return Path(self.filename).suffix[1:].lower() in self.ingest_ignored_formats

    def use_book_name(self) -> None:
        """Import a web upload under its own name, not the ingest folder's
        "new_1_20261224_225458_816234_" one, which became the title of books without any."""
        try:
            named = ingest_files.named_copy(self.filepath, os.path.join(self.tmp_conversion_dir, "named"))
        except OSError as e:
            print(f"[ingest-processor] WARN: Importing {self.filename} under its ingest name: {e}", flush=True)
            return
        self._named_file = named if named != self.filepath else None

    def may_leave_ingest(self) -> bool:
        """Whether the file's story is over: it became a book or a format of one, or a copy of it
        is in processed_books/failed. Makes that copy when nothing else accounts for the file."""
        if self.last_added_book_id is not None or self.last_import_was_duplicate or self.format_added \
                or self.failed_copy or not os.path.exists(self.filepath):
            return True
        return self.backup(self.filepath, backup_type="failed")

    def backup(self, input_file, backup_type) -> bool:
        """Copy a file into processed_books/<backup_type>. False when there is no copy."""
        if self.kept_original and backup_type in ("imported", "converted"):
            return False
        output_path = None
        try:
            output_path = backup_destinations.get(backup_type)
            if not output_path:
                raise KeyError(f"No backup destination for type '{backup_type}'")
            copy = ingest_files.keep_copy(input_file, output_path, ingest_files.book_name(input_file))
            if backup_type == "failed":
                import_safety.fsync(copy)   # soon the only one
                self.failed_copy = True
            return True
        except Exception as e:
            # Never let backups crash ingest; just log the problem
            print(f"[ingest-processor]: ERROR - Failed to backup '{input_file}' to '{output_path}': {e}")
            return False


    @property
    def book_file(self) -> str:
        """The file to import or convert: what an import plugin made, else the ingested file."""
        return getattr(self, "_plugin_file", None) or getattr(self, "_named_file", None) or self.filepath

    def run_import_plugins(self) -> None:
        """Run calibre's import plugins on the file first, as calibre does when it adds a
        book. The converter alone skips them, and a plugin that turns one format into
        another (ACSM into EPUB) then needs no conversion at all."""
        try:
            if not plugin_store.runs_on_import(self.input_format):
                return
            print(f"[ingest-processor] Running calibre import plugins on {self.filename}...", flush=True)
            reply = plugin_store.run_import(self.book_file, os.path.join(self.tmp_conversion_dir, "plugins"))
        except (plugin_store.PluginError, OSError) as e:
            print(f"[ingest-processor] WARN: calibre import plugins did not run on {self.filename}: {e}", flush=True)
            return
        if (reply.get("output") or "").strip():
            print(reply["output"].strip(), flush=True)
        made = reply["path"]
        changed = os.path.realpath(made) != os.path.realpath(self.filepath)
        print(f"[ingest-processor] {', '.join(reply['plugins'])}: "
              + (f"made {os.path.basename(made)}" if changed else "no new file"), flush=True)
        if not changed:
            return
        if self.cwa_settings['auto_backup_conversions']:
            self.backup(self.filepath, backup_type="converted")
        self._plugin_file = made
        self.can_convert, self.input_format = self.can_convert_check()
        self.is_target_format = (self.input_format.lower() == str(self.target_format).lower())

    def refuse_drm_locked(self) -> bool:
        """Say so when the book is still DRM-protected after calibre's import plugins ran.
        True when CWA_INGEST_REJECT_DRM keeps it out of the library."""
        if not self.book_file.lower().endswith((".epub", ".kepub")):
            return False
        scheme = plugin_store.epub_drm_scheme(self.book_file)
        if not scheme:
            return False
        try:
            plugins = plugin_store.runs_on_import("epub")
        except (plugin_store.PluginError, OSError):
            plugins = False
        why = ("no calibre plugin removed it. A plugin may need this book's key (for an ACSM loan, a "
               "working ACSM Input authorization)" if plugins else "no calibre plugin that runs on import is installed")
        if not plugin_store.reject_drm():
            print(f"[ingest-processor] WARN: {self.filename} is still DRM-protected ({scheme}): {why}. Importing "
                  "it anyway, though most readers can't open it. Set CWA_INGEST_REJECT_DRM=true to refuse such files.",
                  flush=True)
            return False
        print(f"[ingest-processor] {self.filename} is still DRM-protected ({scheme}): {why}. CWA_INGEST_REJECT_DRM "
              "is on, so it is not imported. A copy is in processed_books/failed.", flush=True)
        self.backup(self.filepath, backup_type="failed")
        return True

    # So often a file is tried when the system ends calibre each time.
    TRIES_WHEN_KILLED = 3

    def _killed(self, returncode: int | None) -> bool:
        """Whether a signal ended the tool, mostly because the memory ran out, and the file stays
        in the ingest folder for another try. A file that crashes calibre each time ends there
        after a few."""
        if returncode is None or returncode >= 0:
            return False
        times = import_safety.cut_off(self.filepath, self.metadata_db)
        if not 0 < times < self.TRIES_WHEN_KILLED:
            return False
        self.import_busy = True
        print(f"[ingest-processor] {self.filename} not added yet: calibre was ended by signal {-returncode}, "
              "often a sign of too little memory; will retry", flush=True)
        return True

    def needs_plugin(self) -> bool:
        """True for a format calibre reads only with a plugin, when none is installed."""
        return self.input_format in plugin_store.PLUGIN_FORMATS and not plugin_store.can_read(self.input_format)

    def convert_book(self, end_format=None) -> tuple[bool, str]:
        """Uses the following terminal command to convert the books provided using the calibre converter tool:\n\n--- ebook-convert myfile.input_format myfile.output_format\n\nAnd then saves the resulting files to the calibre-web import folder."""
        print(f"[ingest-processor]: Starting conversion process for {self.filename}...", flush=True)
        print(f"[ingest-processor]: Converting file from {self.input_format} to {self.target_format} format...\n", flush=True)
        print(f"\n[ingest-processor]: START_CON: Converting {self.filename}...\n", flush=True)

        if end_format == None:
            end_format = self.target_format # If end_format isn't given, the file is converted to the target format specified in the CWA Settings page

        original_filepath = Path(ingest_files.book_name(self.filepath))
        target_filepath = f"{self.tmp_conversion_dir}{original_filepath.stem}.{end_format}"
        try:
            t_convert_book_start = time.time()
            subprocess.run([paths.calibre_bin('ebook-convert'), self.book_file, target_filepath,
                            *self.untitled_format_args(), *paths.calibre_convert_args(target_filepath, self.book_file)],
                           env=self.calibre_env, check=True)
            t_convert_book_end = time.time()
            time_book_conversion = t_convert_book_end - t_convert_book_start
            print(f"\n[ingest-processor]: END_CON: Conversion of {self.filename} complete in {time_book_conversion:.2f} seconds.\n", flush=True)

            if self.cwa_settings['auto_backup_conversions']:
                self.backup(self.filepath, backup_type="converted")

            self.db.conversion_add_entry(original_filepath.stem,
                                        self.input_format,
                                        self.target_format,
                                        str(self.cwa_settings["auto_backup_conversions"]))

            return True, target_filepath

        except subprocess.CalledProcessError as e:
            if self._killed(e.returncode):
                return False, ""
            print(f"\n[ingest-processor]: CON_ERROR: {self.filename} could not be converted to {end_format} due to the following error:\nEXIT/ERROR CODE: {e.returncode}\n{e.stderr}", flush=True)
            self.backup(self.filepath, backup_type="failed")
            return False, ""


    # ebook-convert reads no metadata from these, so every such book came out titled "index".
    UNTITLED_FORMATS = frozenset({'md', 'markdown', 'text', 'textile', 'djvu', 'djv'})

    def untitled_format_args(self) -> list:
        """--title from the file name for formats calibre converts without a title."""
        name = Path(ingest_files.book_name(self.filepath))
        if name.suffix[1:].lower() not in self.UNTITLED_FORMATS:
            return []
        return ['--title', name.stem.replace('_', ' ').strip() or name.stem]

    # Kepubify can only convert EPUBs to Kepubs
    def convert_to_kepub(self) -> tuple[bool,str]:
        """Kepubify is limited in that it can only convert from epubs. To get around this, CWA will automatically convert other
        supported formats to epub using the Calibre's conversion tools & then use Kepubify to produce your desired kepubs. Obviously multi-step conversions aren't ideal
        so if you notice issues with your converted files, bare in mind starting with epubs will ensure the best possible results"""
        if self.book_file.lower().endswith(".kepub.epub"):
            # What Kobo calls a KEPUB. kepubify refuses it: there is nothing to convert.
            target_filepath = f"{self.tmp_conversion_dir}{os.path.basename(self.book_file)[:-len('.epub')]}"
            shutil.copy2(self.book_file, target_filepath)
            return True, target_filepath
        if self.input_format == "epub":
            print(f"[ingest-processor]: File in epub format, converting directly to kepub...", flush=True)
            converted_filepath = self.book_file
            convert_successful = True
        else:
            print("\n[ingest-processor]: *** NOTICE TO USER: Kepubify is limited in that it can only convert from epubs. To get around this, CWA will automatically convert other"
            "supported formats to epub using the Calibre's conversion tools & then use Kepubify to produce your desired kepubs. Obviously multi-step conversions aren't ideal"
            "so if you notice issues with your converted files, bare in mind starting with epubs will ensure the best possible results***\n", flush=True)
            convert_successful, converted_filepath = self.convert_book(end_format="epub") # type: ignore

        if convert_successful:
            converted_filepath = Path(converted_filepath)
            target_filepath = f"{self.tmp_conversion_dir}{converted_filepath.stem}.kepub"
            try:
                source = kepub_names.plain_names(converted_filepath, self.tmp_conversion_dir)
                subprocess.run([paths.tool_bin('kepubify', 'CWA_KEPUBIFY_PATH'), '--inplace', '--calibre', '--output', self.tmp_conversion_dir, source], check=True)
                kepub_names.encoded_names(target_filepath, converted_filepath)
                if self.cwa_settings['auto_backup_conversions']:
                    self.backup(self.filepath, backup_type="converted")

                self.db.conversion_add_entry(converted_filepath.stem,
                                            self.input_format,
                                            self.target_format,
                                            str(self.cwa_settings["auto_backup_conversions"]))

                return True, target_filepath

            except subprocess.CalledProcessError as e:
                if self._killed(e.returncode):
                    return False, ""
                print(f"[ingest-processor]: CON_ERROR: {self.filename} could not be converted to kepub due to the following error:\nEXIT/ERROR CODE: {e.returncode}\n{e.stderr}", flush=True)
                self.backup(self.filepath, backup_type="failed")
                return False, ""
            except Exception as e:
                print(f"[ingest-processor] ingest-processor ran into the following error:\n{e}", flush=True)
                return False, ""
        else:
            print(f"[ingest-processor]: An error occurred when converting the original {self.input_format} to epub. Cancelling kepub conversion...", flush=True)
            return False, ""


    def _title_of(self, book_file: Path, text: bool, audio_format: str) -> str:
        """The title that calibre gives the book, or the file name's."""
        try:
            if not text:
                return str(audiobook.get_audio_file_info(str(book_file), audio_format, book_file.name, False)[2] or book_file.stem)
            out = subprocess.run([paths.calibre_bin("ebook-meta"), str(book_file)], env=self.calibre_env,
                                 capture_output=True, text=True, timeout=120).stdout
            found = re.search(r"^Title\s*: (.*)$", out, re.M)
            return found[1].strip() if found else book_file.stem
        except Exception as e:  # noqa: BLE001 - only used to recognise a damaged book
            print(f"[ingest-processor] WARN: Could not read the title of {book_file.name}: {e}", flush=True)
            return book_file.stem

    def delete_current_file(self) -> None:
        """Deletes file just processed from ingest folder"""
        try:
            if self.is_ignored() or self.filename.endswith(".cwa.json") or self.filename.endswith(".cwa.failed.json"):
                print(f"[ingest-processor] Skipping delete for ignored/temporary file: {self.filename}", flush=True)
                return
            if os.path.exists(self.filepath):
                books = [*self.last_added_book_ids, self.last_added_book_id, self.format_book_id]
                if not import_safety.set_aside(self.filepath, books, self.ingest_folder):
                    if not import_safety.on_disk(books, self.metadata_db, self.library_dir):
                        print(f"[ingest-processor] {self.filename} stays in the ingest folder: the disk could not store its book", flush=True)
                        return
                    os.remove(self.filepath) # Removes processed file
                    import_safety.gone([self.filepath])
                    import_safety.forget(self.filepath)
            else:
                # Likely a transient/temporary file (.uploading) that was renamed before we processed cleanup
                print(f"[ingest-processor] Skipping delete; file already gone: {self.filepath}", flush=True)
                return

            parent_dir = os.path.dirname(self.filepath)
            # Only attempt folder cleanup if parent still exists and isn't the ingest root
            if os.path.isdir(parent_dir) and os.path.exists(parent_dir):
                try:
                    if os.path.exists(self.ingest_folder) and os.path.normpath(parent_dir) != self.ingest_folder:
                        # a library's own folder stays, only empty folders in it go
                        keep = library_books.is_library_folder(get_app_db_path(), parent_dir, self.ingest_folder)
                        subprocess.run(["find", parent_dir, *(["-mindepth", "1"] if keep else []),
                                        "-type", "d", "-empty", "-delete"], check=False)
                except Exception as e:
                    print(f"[ingest-processor] WARN: Failed pruning empty folders for {parent_dir}: {e}", flush=True)
        except Exception as e:
            print(f"[ingest-processor] WARN: Failed to delete processed file {self.filepath}: {e}", flush=True)

    def is_file_in_use(self, timeout: float = None) -> bool:
        """Wait until the file is no longer in use (write handle is closed) or timeout is reached.
        Returns True if file is ready, False if timed out or file vanished."""

        # Use configured timeout from CWA settings (default 15 minutes if not configured)
        if timeout is None:
            timeout_minutes = self.cwa_settings.get('ingest_timeout_minutes', 15)
            timeout = timeout_minutes * 60  # Convert to seconds

        start = time.time()
        while time.time() - start < timeout:
            if not os.path.exists(self.filepath):
                return False
            try:
                # lsof '-F a' prints each open's access mode: "ar", "aw" (write) or "au" (both).
                # Add timeout to prevent hanging (issue #654)
                result = subprocess.run(['lsof', '-F', 'a', '--', self.filepath],
                                      capture_output=True, text=True, timeout=10)
                if not {'aw', 'au'} & set(result.stdout.split()):
                    return True # Not in use for writing
            except subprocess.TimeoutExpired:
                print("[ingest-processor] WARN: lsof command timed out. Assuming file is not in use.", flush=True)
                return True  # If lsof hangs, assume file is ready to avoid indefinite wait
            except FileNotFoundError:
                print("[ingest-processor] WARN: 'lsof' command not found. Cannot reliably check if file is in use. Proceeding with caution.", flush=True)
                return True # Fallback for systems without lsof
            except Exception as e:
                print(f"[ingest-processor] WARN: Error checking file usage with lsof: {e}", flush=True)
                # On error, wait and retry to be safe
            time.sleep(1)
        return False # Timeout reached



    def _book_ids_with_format(self, book_format: str) -> set[int] | None:
        """Ids of the books that already have book_format, or None if the library can't be read."""
        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                rows = con.execute("SELECT book FROM data WHERE format = ?", (book_format.upper(),)).fetchall()
            return {int(row[0]) for row in rows}
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not read existing {book_format} formats: {e}", flush=True)
            return None

    def _record_format_origin(self, book_format: str, original_format: str, books_with_format_before: set[int] | None) -> None:
        """Remember that the format just imported was converted from original_format.

        With automerge 'ignore', calibredb can report an existing book whose format it kept,
        discarding ours, so only books that gained the format (or had it overwritten) are recorded.
        """
        if books_with_format_before is None:
            return
        overwrite = self.cwa_settings.get('auto_ingest_automerge') == 'overwrite'
        for book_id in self.last_added_book_ids:
            if book_id in books_with_format_before and not overwrite:
                continue
            try:
                self.db.format_origin_set(book_id, book_format, original_format, self.filename)
                print(f"[ingest-processor] Recorded {book_format.upper()} of book id {book_id} as converted from {original_format.upper()}", flush=True)
            except Exception as e:
                print(f"[ingest-processor] WARN: Failed to record format origin for book id {book_id}: {e}", flush=True)

    def add_book_to_library(self, book_path:str, text: bool=True, format: str="text", original_format: str | None = None) -> None:
        """Import book_path with calibredb. original_format is the ingested file's format when
        book_path is the result of converting it."""
        # Each import attempt starts clean, so a previous book's id can
        # never be mistaken for this one's.
        self.last_added_book_id = None
        self.last_added_book_ids = []
        self.last_import_was_duplicate = False
        self.last_import_was_merge = False
        # If kindle-epub-fixer is on, run it first and import the *fixed* file.
        if self.wants_epub_fixer(book_path):
            fixed_epub_path = Path(self.tmp_conversion_dir) / os.path.basename(book_path)
            self.run_kindle_epub_fixer(book_path, dest=self.tmp_conversion_dir)
            try:
                # Use the fixed path only if the fixer succeeded and created a non-empty file
                if fixed_epub_path.exists() and fixed_epub_path.stat().st_size > 0:
                    book_path = str(fixed_epub_path)
                else:
                    print(f"[ingest-processor] WARN: Kindle EPUB fixer did not produce a valid output file. Importing original.", flush=True)
            except OSError as e:
                if e.errno == 36: # Filename too long
                    print(f"[ingest-processor] Skipping file due to OS path length error: {book_path}", flush=True)
                    return
                else:
                    print(f"[ingest-processor] An error occurred while checking the fixed EPUB path on {book_path}:\n{e}", flush=True)
                    raise

        print("[ingest-processor]: Importing new book to CWA...")
        source_path = Path(book_path)
        if not source_path.exists() or source_path.stat().st_size == 0:
            print(f"[ingest-processor] ERROR: Import file is missing or empty, skipping: {book_path}", flush=True)
            self.backup(self.filepath, backup_type="failed") # Backup original file
            return

        # Stage file for import
        staged_path = Path(self.staging_dir) / source_path.name
        _title, _authors = None, None  # an audiobook's, read below
        try:
            shutil.copy2(source_path, staged_path)
        except Exception as e:
            print(f"[ingest-processor] ERROR: Failed to stage file for import: {e}", flush=True)
            self.backup(self.filepath, backup_type="failed")
            return

        imported_format = staged_path.suffix[1:]
        books_with_format_before = self._book_ids_with_format(imported_format) if original_format else None

        try:
            writer = self.library_writer()
            book_review.begin_import(self.metadata_db)
            unfinished = import_safety.unfinished(self.filepath, str(staged_path), imported_format,
                                                  self.metadata_db, self.library_dir,
                                                  lambda: self._title_of(staged_path, text, format))
            same_bytes = str(book_path) in (str(self.filepath), str(getattr(self, "_named_file", None)))
            import_safety.note(self.filepath, self.metadata_db, made=None if same_bytes else str(staged_path))
            if unfinished and unfinished.stub:
                try:
                    writer.remove_books([unfinished.book_id], permanent=True, before=lambda: import_safety.check_stub(
                        unfinished.book_id, self.metadata_db))
                    print(f"[ingest-processor] Removed the unfinished book id {unfinished.book_id} that an import cut "
                          f"off left behind; adding {staged_path.stem} again", flush=True)
                except import_safety.NotAStub:
                    pass
                unfinished = None
            if unfinished:
                print(f"[ingest-processor] {staged_path.stem} was already added as book id {unfinished.book_id} before "
                      "the import was cut off; finishing that import", flush=True)
                if unfinished.damaged:
                    writer.add_format(unfinished.book_id, staged_path)
                    import_safety.restore_cover(unfinished.book_id, str(staged_path), self.metadata_db,
                                                self.library_dir, self.calibre_env)
                result = AddResult(book_ids=[unfinished.book_id], output="")
            elif text:
                if self._skip_same_hardcover_id(imported_format):
                    return
                result = writer.add_book(staged_path, automerge=series_volumes.automerge_for(
                    self.cwa_settings['auto_ingest_automerge'], self.metadata_db, staged_path, env=self.calibre_env))
            else:  # audiobook path
                meta = audiobook.get_audio_file_info(str(staged_path), format, os.path.basename(str(staged_path)), False)

                # Coalesce metadata to safe strings
                _title = str(meta[2]) if meta[2] else Path(staged_path).stem
                _authors = str(meta[3]) if meta[3] else ""
                _tags = str(meta[6]) if meta[6] else ""
                _series = str(meta[7]) if meta[7] else ""
                _series_index = str(meta[8]) if meta[8] is not None and meta[8] != "" else None
                _languages = str(meta[9]) if meta[9] else ""
                _cover = meta[4] if meta[4] and isinstance(meta[4], str) else None

                # Identifiers if present; entries like "isbn:12345"
                try:
                    identifiers_list = meta[12] if isinstance(meta[12], (list, tuple)) else []
                except Exception:
                    identifiers_list = []

                result = writer.add_book(
                    staged_path, automerge=series_volumes.automerge_for(
                        self.cwa_settings['auto_ingest_automerge'], self.metadata_db, staged_path,
                        volume=(_title, _series, _series_index)),
                    title=_title or None, authors=_authors or None, tags=_tags or None,
                    series=_series or None, series_index=_series_index, languages=_languages or None,
                    cover=_cover, identifiers=identifiers_list)
            added_ids = result.book_ids or self._parse_added_book_ids(result.output)
            if added_ids:
                self.last_added_book_ids = added_ids
                self.last_added_book_id = added_ids[-1]
                self.last_import_was_merge = bool(re.search(r"\bMerged book id", result.output or "", re.IGNORECASE))
            elif self._calibredb_ignored_duplicate(result.output or ""):
                # calibredb imported nothing: the book is already in the
                # library. End here so no post-import step touches an
                # unrelated book via the fallback below.
                self.last_import_was_duplicate = True
                print(f"[ingest-processor] {staged_path.stem} is already in the Calibre database, skipping duplicate.", flush=True)
                self.duplicate_of = self._find_book(_title or staged_path.stem, _authors)
                self.add_to_libraries([self.duplicate_of], existing=True)
                return
            else:
                self._fallback_last_added_book_id()
            print(f"[ingest-processor] Added {staged_path.stem} to Calibre database", flush=True)
            if not self.last_import_was_merge:
                self._apply_value_rules()

            if self.cwa_settings['auto_backup_imports']:
                self.backup(str(staged_path), backup_type="imported")

            self.db.import_add_entry(staged_path.stem,
                                    str(self.cwa_settings["auto_backup_imports"]))

            if original_format:
                self._record_format_origin(imported_format, original_format, books_with_format_before)
            if self.last_added_book_ids:
                # Every import is remembered by its upload file name (download sources find
                # their book by it); the hash only when "Prevent exact duplicate imports"
                # computed one.
                try:
                    sha = getattr(self, "original_sha256", None) or ""
                    size = getattr(self, "original_size", 0) if sha else _file_size(staged_path)
                    original_uploads.record(sha, size, self.last_added_book_ids,
                                            imported_format, self.filename, self.metadata_db)
                except Exception as e:  # noqa: BLE001 - bookkeeping only; the book is in
                    print(f"[ingest-processor] WARN: Could not record the imported file name: {e}", flush=True)
                self.add_to_review()
                self.add_to_libraries(self.last_added_book_ids, existing=self.last_import_was_merge)
            if not getattr(self, "original_sha256", None) and text and self.cwa_settings.get('auto_ingest_automerge') == 'overwrite':
                # A native file overwrote this format; any converted-from record is stale
                for book_id in self.last_added_book_ids:
                    try:
                        self.db.format_origin_clear(book_id, imported_format)
                    except Exception as e:
                        print(f"[ingest-processor] WARN: Failed to clear format origin for book id {book_id}: {e}", flush=True)

            mark_ingest_batch_dirty()

            # Optional post-import GDrive sync
            gdrive_sync_if_enabled()

            # Before the lookup, which leaves a book's cover alone when it has one.
            if text and not self.last_import_was_merge:
                self._drop_page_cover(staged_path)

            # With the job worker, the lookup and the steps after it run as jobs of their own,
            # so a slow provider doesn't hold up the next file.
            fetch_queued = self.queue_metadata_fetch()

            # Fetch metadata if enabled, prefer exact book id from calibredb
            if fetch_queued:
                pass
            elif self.last_added_book_id is not None:
                self.fetch_metadata_if_enabled(book_id=self.last_added_book_id)
            else:
                self.fetch_metadata_if_enabled(staged_path.stem)

            # Fix paths garbled by calibredb add's ascii_filename() transliteration.
            # Runs after fetch_metadata so any author-name update is already in the DB.
            if self.last_added_book_id is not None:
                self._fix_unicode_path(self.last_added_book_id)

            # Trigger auto-send for users who have it enabled
            if fetch_queued:
                pass
            elif self.last_added_book_id is not None:
                self.trigger_auto_send_if_enabled(book_id=self.last_added_book_id, book_path=book_path)
            else:
                self.trigger_auto_send_if_enabled(staged_path.stem, book_path)

            # Generate KOReader sync checksums for the imported book
            if fetch_queued:
                pass
            elif self.last_added_book_id is not None:
                self.generate_book_checksums(staged_path.stem, book_id=self.last_added_book_id)
            else:
                self.generate_book_checksums(staged_path.stem)

            # Ensure newly imported or overwritten books have their timestamp set to the
            # current UTC time so they appear at the top of "Recently Added" views.
            # Scope strictly to confirmed imported/merged book IDs so unrelated books
            # edited concurrently (or historical rows when pre-import reads fail) are
            # never modified.
            target_book_ids = list(dict.fromkeys(
                int(bid) for bid in (
                    self.last_added_book_ids
                    or ([self.last_added_book_id] if self.last_added_book_id is not None else [])
                )
                if bid is not None
            ))
            if target_book_ids:
                try:
                    with self.library_writer().exclusive(), sqlite3.connect(self.metadata_db, timeout=30) as con:
                        if not self._register_title_sort_function(con):
                            print("[ingest-processor] INFO: Skipping timestamp adjust (title_sort SQL function unavailable).", flush=True)
                        else:
                            cur = con.cursor()
                            # UTC, like calibre's own timestamps: naive local time labelled
                            # +00:00 put new books hours off in non-UTC containers (#1563)
                            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S+00:00")
                            placeholders = ", ".join("?" for _ in target_book_ids)
                            cur.execute(
                                f"UPDATE books SET timestamp = ? WHERE id IN ({placeholders})",
                                [now, *target_book_ids],
                            )
                            print(f"[ingest-processor] INFO: Set timestamp to {now} for imported book id(s)={target_book_ids}.", flush=True)
                except Exception as e:
                    print(f"[ingest-processor] WARN: Failed to set timestamp for new book: {e}", flush=True)

        except book_review.HoldError as e:
            self.import_busy = True
            print(f"[ingest-processor] {staged_path.stem} not added yet: {e}; will retry", flush=True)
        except WriterError as e:
            if e.retryable:
                # Someone else holds the library (or calibredb hung): not this file's fault.
                self.import_busy = True
                print(f"[ingest-processor] {staged_path.stem} not added yet, the library is busy ({e}); will retry", flush=True)
            elif not self._killed(e.returncode):
                print(f"[ingest-processor] {staged_path.stem} was not able to be added to the Calibre Library due to the following error:\nCALIBREDB EXIT/ERROR CODE: {e.returncode}\n{e.output}", flush=True)
                self.backup(self.filepath, backup_type="failed")
        except Exception as e:
            print(f"[ingest-processor] ingest-processor ran into the following error:\n{e}", flush=True)
        finally:
            book_review.settle_import(self.metadata_db)
            if staged_path.exists():
                os.remove(staged_path)

    def _skip_same_hardcover_id(self, imported_format: str) -> bool:
        """Set the file aside when the library has its Hardcover ID already. False when it has to be imported."""
        if not hardcover_id_match.enabled(self.cwa_settings, self.cwa_settings['auto_ingest_automerge']):
            return False
        book = hardcover_id_match.read(self.book_file)
        known, = hardcover_id_match.known_books([book], imported_format, self.metadata_db)
        if not _set_aside_duplicate(self, known, "has the Hardcover ID of"):
            return False
        self.last_added_book_id = None  # another file than the book's, so it must never repair that one
        return True

    def add_to_libraries(self, book_ids, existing: bool = False) -> None:
        """Put the book into the libraries its manifest or folder names, or where loose books go."""
        try:
            place = library_books.place(get_app_db_path(), self.filepath, self.ingest_folder,
                                        uploaded_by=self.uploaded_by, libraries=getattr(self, "libraries", None))
            library_books.record(get_app_db_path(), self.metadata_db,
                                 [{"book_id": book_id, "place": place, "existing": existing} for book_id in book_ids])
        except Exception as e:  # noqa: BLE001 - the web app puts it where loose books go later on
            print(f"[ingest-processor] WARN: Could not put the book into its libraries: {e}", flush=True)

    def _find_book(self, title: str, authors: str | None) -> int | None:
        """The one book with this title and first author, or None: calibredb doesn't say which
        book a duplicate is a copy of."""
        try:
            with contextlib.closing(sqlite3.connect(self.metadata_db, timeout=30)) as con:
                rows = con.execute(
                    "SELECT DISTINCT b.id FROM books b LEFT JOIN books_authors_link l ON l.book = b.id "
                    "LEFT JOIN authors a ON a.id = l.author WHERE b.title = ? COLLATE NOCASE "
                    "AND (? = '' OR replace(a.name, '|', ',') = ? COLLATE NOCASE)",
                    (title, *[(authors or "").split("&")[0].strip()] * 2)).fetchall()
            return int(rows[0][0]) if len(rows) == 1 else None
        except sqlite3.Error:
            return None

    def add_to_review(self) -> None:
        """Put the imported book on the Review list, before the metadata fetch adds to its row."""
        try:
            origin = book_review.origin(self.filepath, self.ingest_folder, self.uploaded_by, self.request_ref)
            book_review.record_imports([{**origin, "book_id": book_id, "merged": self.last_import_was_merge}
                                        for book_id in self.last_added_book_ids], self.metadata_db)
        except Exception as e:  # noqa: BLE001 - bookkeeping only; the book is in
            print(f"[ingest-processor] WARN: Could not add the book to the Review list: {e}", flush=True)

    def _validate_book_exists(self, book_id: int) -> bool:
        """Check if a book with the given ID exists in the Calibre library"""
        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                cur = con.cursor()
                row = cur.execute("SELECT id FROM books WHERE id = ?", (book_id,)).fetchone()
                return row is not None
        except Exception as e:
            print(f"[ingest-processor] ERROR: Failed to validate book_id {book_id}: {e}", flush=True)
            return False

    def add_format_to_book(self, book_id:int, book_path:str) -> None:
        """Attach a new format file to an existing Calibre book using calibredb add_format"""
        source_path = Path(book_path)
        if not source_path.exists() or source_path.stat().st_size == 0:
            print(f"[ingest-processor] ERROR: Source file for add_format is missing or empty, skipping: {book_path}", flush=True)
            self.backup(self.filepath, backup_type="failed") # Backup original file
            return

        # Validate that the book exists before attempting to add format
        if not self._validate_book_exists(book_id):
            print(f"[ingest-processor] ERROR: Book ID {book_id} not found in library, cannot add format: {os.path.basename(book_path)}", flush=True)
            self.backup(self.filepath, backup_type="failed")
            return

        # Stage file for import
        staged_path = Path(self.staging_dir) / source_path.name
        try:
            shutil.copy2(source_path, staged_path)
        except Exception as e:
            print(f"[ingest-processor] ERROR: Failed to stage file for add_format: {e}", flush=True)
            self.backup(self.filepath, backup_type="failed")
            return

        try:
            self.library_writer().add_format(book_id, staged_path)
            self.format_added = True
            self.format_book_id = book_id
            print(f"[ingest-processor] Added new format for book id {book_id}: {os.path.basename(str(staged_path))}", flush=True)
            # The file was added as-is, replacing any copy CWA converted into this format
            try:
                self.db.format_origin_clear(book_id, staged_path.suffix[1:])
            except Exception as e:
                print(f"[ingest-processor] WARN: Failed to clear format origin for book id {book_id}: {e}", flush=True)
            mark_ingest_batch_dirty()
            if self.cwa_settings['auto_backup_imports']:
                self.backup(str(staged_path), backup_type="imported")
            # Optional post-add-format GDrive sync
            gdrive_sync_if_enabled()
        except WriterError as e:
            if e.retryable:
                self.import_busy = True
                print(f"[ingest-processor] Format for book id {book_id} not added yet, the library is busy ({e}); will retry", flush=True)
            elif not self._killed(e.returncode):
                stderr_output = e.output or "No error details available"
                print(f"[ingest-processor] Failed to add format for book id {book_id}: {os.path.basename(str(staged_path))}\nCALIBREDB EXIT/ERROR CODE: {e.returncode}\nError details: {stderr_output}", flush=True)
                self.backup(self.filepath, backup_type="failed")
        except Exception as e:
            print(f"[ingest-processor] Unexpected error while adding format for book id {book_id}: {e}", flush=True)
        finally:
            if staged_path.exists():
                os.remove(staged_path)


    def wants_epub_fixer(self, book_path: str) -> bool:
        """True when the fixer is on and book_path is an EPUB. Files kept in their own format,
        such as PDFs on the "Never convert" list, get here too, and the fixer can't open them."""
        return (self.is_kindle_epub_fixer and self.target_format == "epub"
                and Path(book_path).suffix.lower() in (".epub", ".kepub")
                # rewriting a still-encrypted book could stop a plugin unlocking it later
                and not plugin_store.epub_drm_scheme(book_path))


    def run_kindle_epub_fixer(self, filepath:str, dest=None) -> None:
        try:
            EPUBFixer().process(input_path=filepath, output_path=dest)
            print(f"[ingest-processor] {os.path.basename(filepath)} successfully processed with the cwa-kindle-epub-fixer!")
        except Exception as e:
            print(f"[ingest-processor] An error occurred while processing {os.path.basename(filepath)} with the kindle-epub-fixer. See the following error:\n{e}")


    def queue_metadata_fetch(self) -> bool:
        """Hand the book to the worker's metadata lane, along with the steps that need the
        final metadata: auto-send, checksums. False when there is no such lane,
        fetching is off or the book's id is unknown; the caller then does it all itself."""
        import cwa_jobs
        book_id = self.last_added_book_id
        if (book_id is None or os.environ.get(cwa_jobs.FETCH_LANE_ENV) != "1"
                or not self.cwa_settings.get('auto_metadata_fetch_enabled', 0)):
            return False
        after = {"book_ids": [int(book_id)]}
        try:
            store = cwa_jobs.JobStore()
            try:
                store.enqueue(cwa_jobs.METADATA_FETCH_KIND, {"book_ids": [int(book_id)], "post_import": after},
                              lane=cwa_jobs.LANE_FETCH, created_by="ingest")
            finally:
                store.close()
            return True
        except Exception as e:  # noqa: BLE001
            print(f"[ingest-processor] WARN: Could not queue the metadata fetch, doing it now: {e}", flush=True)
            return False

    def fetch_metadata_if_enabled(self, book_title: str | None = None, book_id: int | None = None) -> None:
        """Fetch and apply metadata for newly ingested books if enabled"""
        if not self.cwa_settings.get('auto_metadata_fetch_enabled', 0):
            return
        if not _ensure_cps():
            print("[ingest-processor] CPS modules not available, skipping metadata fetch", flush=True)
            return

        if fetch_and_apply_metadata is None:
            print("[ingest-processor] Metadata helper not available, skipping metadata fetch", flush=True)
            return

        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                cur = con.cursor()
                if book_id is not None:
                    cur.execute("SELECT id, title FROM books WHERE id = ?", (int(book_id),))
                else:
                    # Fallback: most recently added book
                    cur.execute("SELECT id, title FROM books ORDER BY timestamp DESC LIMIT 1")
                result = cur.fetchone()

            if not result:
                print(f"[ingest-processor] Could not find book ID for metadata fetch: {book_title}", flush=True)
                return
                
            book_id = int(result[0])
            actual_title = result[1]

            print(f"[ingest-processor] Attempting to fetch metadata for: {actual_title}", flush=True)

            # Fetch and apply metadata (now admin-controlled only)
            if fetch_and_apply_metadata(book_id):
                print(f"[ingest-processor] Successfully fetched and applied metadata for: {actual_title}", flush=True)
            else:
                print(f"[ingest-processor] No metadata improvements found for: {actual_title}", flush=True)

        except Exception as e:
            print(f"[ingest-processor] Error fetching metadata: {e}", flush=True)


    def trigger_auto_send_if_enabled(self, book_title: str | None = None, book_path: str | None = None, book_id: int | None = None) -> None:
        """Trigger auto-send for users who have it enabled. The web app schedules the
        sends; cps is imported here only if it cannot be reached (the fallback)."""
        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                cur = con.cursor()
                if book_id is not None:
                    cur.execute("SELECT id, title FROM books WHERE id = ?", (int(book_id),))
                else:
                    cur.execute("SELECT id, title FROM books ORDER BY timestamp DESC LIMIT 1")
                result = cur.fetchone()

            if not result:
                print(f"[ingest-processor] Could not find book ID for auto-send: {book_title}", flush=True)
                return
                
            book_id = int(result[0])
            actual_title = result[1]
            if book_review.is_held(book_id):
                print(f"[ingest-processor] '{actual_title}' waits for review, auto-send follows its approval", flush=True)
                return

            # Get users with auto-send enabled
            app_db_path = get_app_db_path()
            with sqlite3.connect(app_db_path, timeout=30) as con:
                cur = con.cursor()
                cur.execute("""
                    SELECT id, name, kindle_mail
                    FROM user
                    WHERE auto_send_enabled = 1
                    AND kindle_mail IS NOT NULL
                    AND kindle_mail != ''
                """)
                auto_send_users = cur.fetchall()

            # Subfolder routing: if the file was ingested from a subfolder,
            # only send to the user whose name matches that subfolder.
            target_username = None
            try:
                relative = os.path.relpath(self.filepath, self.ingest_folder)
                parts = relative.split(os.sep)
                if len(parts) > 1:
                    target_username = parts[0]
            except (ValueError, TypeError):
                pass

            if target_username:
                auto_send_users = [
                    u for u in auto_send_users
                    if u[1].lower() == target_username.lower()
                ]
                if not auto_send_users:
                    print(f"[ingest-processor] No CWA user matches subfolder '{target_username}', skipping auto-send", flush=True)
                    return

            if not auto_send_users:
                print(f"[ingest-processor] No users with auto-send enabled found", flush=True)
                return
                
            # Queue or schedule auto-send tasks for each user
            for user_id, username, kindle_mail in auto_send_users:
                try:
                    delay_minutes = self.cwa_settings.get('auto_send_delay_minutes', 5)

                    # Prefer to schedule in the long-lived web process so it shows in UI
                    scheduled_via_api = False
                    try:
                        url = get_internal_api_url("/cwa-internal/schedule-auto-send")
                        payload = {
                            'book_id': int(book_id),
                            'user_id': int(user_id),
                            'delay_minutes': int(delay_minutes) if isinstance(delay_minutes, (int, float, str)) else 5,
                            'username': username,
                            'title': actual_title,
                        }
                        resp = requests.post(
                            url,
                            json=payload,
                            headers=get_internal_api_headers(),
                            timeout=5,
                            verify=False,
                        )
                        if resp.status_code == 200:
                            try:
                                run_at = resp.json().get('run_at', 'soon')
                            except Exception:
                                run_at = 'soon'
                            print(f"[ingest-processor] Scheduled auto-send at {run_at} for '{actual_title}' to user {username} ({kindle_mail}) via web process", flush=True)
                            scheduled_via_api = True
                        else:
                            print(f"[ingest-processor] WARN: Web scheduling returned {resp.status_code}, falling back to immediate queue", flush=True)
                    except Exception as api_err:
                        print(f"[ingest-processor] WARN: Failed to schedule via web API: {api_err}. Falling back to immediate queue.", flush=True)

                    if not scheduled_via_api:
                        # Fallback: queue immediately in this process (task does not sleep)
                        if not _ensure_cps() or TaskAutoSend is None or WorkerThread is None:
                            print(f"[ingest-processor] Auto-send functionality not available, could not queue '{actual_title}' for {username}", flush=True)
                            continue
                        task_message = f"Auto-sending '{actual_title}' to {username}'s eReader(s)"
                        task = TaskAutoSend(task_message, book_id, user_id, delay_minutes)
                        WorkerThread.add(username, task)
                        print(f"[ingest-processor] Queued auto-send immediately for '{actual_title}' to user {username} ({kindle_mail})", flush=True)
                except Exception as e:
                    print(f"[ingest-processor] Error queuing auto-send for user {username}: {e}", flush=True)

        except Exception as e:
            print(f"[ingest-processor] Error in auto-send trigger: {e}", flush=True)


    def generate_book_checksums(self, book_title: str, book_id: int | None = None) -> None:
        """Generate and store partial MD5 checksums for all formats of a newly imported book

        This creates KOReader-compatible checksums that allow reading progress to sync
        between KOReader devices and Calibre-Web.

        Args:
            book_title: Title of the book (used to find the book in Calibre database)
            book_id: Optional ID of the book (more reliable than title lookup)
        """
        # KOReader sync off (the default): no checksums, and no cps import (about a second).
        if not _koreader_sync_maybe_on():
            return
        try:
            # Import the centralized partial MD5 calculation function
            sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
            from cps.progress_syncing.checksums import calculate_koreader_partial_md5, store_checksum, CHECKSUM_VERSION

            # Checksums are only kept (and the table only exists) with KOReader sync enabled
            from cps.progress_syncing.settings import is_koreader_sync_enabled
            if not is_koreader_sync_enabled():
                return

            # self.library_dir points at the book-files root in split-library
            # mode. self.metadata_db is captured before that switch and always
            # points at the configured Calibre database.
            calibre_db_path = self.metadata_db

            with sqlite3.connect(calibre_db_path, timeout=30) as con:
                cur = con.cursor()

                book_row = None
                if book_id is not None:
                    # Find by ID (preferred)
                    book_row = cur.execute(
                        'SELECT id, path FROM books WHERE id = ?',
                        (book_id,)
                    ).fetchone()

                if not book_row:
                    # Fallback: Find the book ID by title (most recently added if multiple matches)
                    book_row = cur.execute(
                        'SELECT id, path FROM books WHERE title = ? ORDER BY timestamp DESC LIMIT 1',
                        (book_title,)
                    ).fetchone()

                if not book_row:
                    print(f"[ingest-processor] Could not find book '{book_title}' (ID: {book_id}) in database for checksum generation", flush=True)
                    return

                book_id, book_path = book_row

                # Get all formats for this book
                formats = cur.execute(
                    'SELECT format, name FROM data WHERE book = ?',
                    (book_id,)
                ).fetchall()

                if not formats:
                    print(f"[ingest-processor] No formats found for book ID {book_id}", flush=True)
                    return

                print(f"[ingest-processor] Generating KOReader sync checksums v{CHECKSUM_VERSION} for book ID {book_id}...", flush=True)

                for format_ext, format_name in formats:
                    # Construct full file path
                    file_path = os.path.join(self.library_dir, book_path, f"{format_name}.{format_ext.lower()}")

                    if not os.path.exists(file_path):
                        print(f"[ingest-processor] WARN: File not found: {file_path}", flush=True)
                        continue

                    # Generate partial MD5 checksum using centralized function
                    checksum = calculate_koreader_partial_md5(file_path)

                    if checksum:
                        # Store using centralized manager function
                        success = store_checksum(
                            book_id=book_id,
                            book_format=format_ext.upper(),
                            checksum=checksum,
                            version=CHECKSUM_VERSION,
                            db_connection=con
                        )

                        if success:
                            print(f"[ingest-processor] Generated checksum {checksum} (v{CHECKSUM_VERSION}) for {format_ext.upper()} format", flush=True)
                        else:
                            print(f"[ingest-processor] WARN: Failed to store checksum for {format_ext.upper()} format", flush=True)
                    else:
                        print(f"[ingest-processor] WARN: Failed to generate checksum for {file_path}", flush=True)

                con.commit()
                print(f"[ingest-processor] Checksum generation complete for book ID {book_id}", flush=True)

        except Exception as e:
            print(f"[ingest-processor] Error generating book checksums: {e}", flush=True)
            # Don't fail the import if checksum generation fails


def run_post_import(book_ids_csv: str, fetch: bool = True) -> int:
    """The per-book steps after a batched import (the job worker added the books
    through the library writer): metadata fetch, auto-send and KOReader
    checksums, for every id in one process instead of one process per book."""
    book_ids = []
    for part in (book_ids_csv or "").split(","):
        part = part.strip()
        if part.isdigit():
            book_ids.append(int(part))
    if not book_ids:
        return 0
    if not _acquire_ingest_lock():
        return 2
    try:
        return _run_post_import(book_ids, fetch)
    finally:
        _release_ingest_lock()


def _run_post_import(book_ids: list, fetch: bool = True) -> int:
    initialize_runtime()
    nbp = NewBookProcessor(os.path.join(paths.ingest_dir(), "post-import.epub"))
    gdrive_sync_if_enabled()
    # Checked once here rather than per book inside each helper
    fetch_metadata = fetch and bool(nbp.cwa_settings.get('auto_metadata_fetch_enabled', 0))
    for book_id in book_ids:
        if fetch_metadata:
            nbp.fetch_metadata_if_enabled(book_id=book_id)
        # The batch writer adds books with calibre's ASCII paths too (#1479)
        nbp._fix_unicode_path(book_id)
        nbp.trigger_auto_send_if_enabled(book_id=book_id)
        nbp.generate_book_checksums("", book_id=book_id)
    print(f"[ingest-processor] Post-import steps done for {len(book_ids)} book(s)", flush=True)
    return 0


_NAS_METADATA_DIRS = {"@eadir", "#recycle", "#snapshot", "@recycle", ".@__thumb", "__macosx"}


def is_macos_metadata(filepath) -> bool:
    """AppleDouble ("._book.epub"), .DS_Store, anything inside a __MACOSX folder, and NAS
    bookkeeping: Synology @eaDir folders, @SynoEAStream/@SynoResource files, recycle bins (#431)."""
    name = os.path.basename(filepath)
    if name.startswith("._") or name == ".DS_Store":
        return True
    if name.lower().endswith(("@synoeastream", "@synoresource")):
        return True
    return any(part.lower() in _NAS_METADATA_DIRS for part in Path(filepath).parts)


NOT_IMPORTED = ("CWA did not add this file to the library (a duplicate, an ignored format or a failed "
                "conversion). The ingest log has the details.")


def notify_request_imported(client_ref: str) -> None:
    """Ask the web app to shelve the requested book and email it if asked. Best effort: the web
    app also catches up the next time someone looks at their downloads."""
    global requests
    try:
        if requests is None:  # the job worker calls this without initialize_runtime()
            import requests as loaded_requests
            requests = loaded_requests
        resp = requests.post(get_internal_api_url("/cwa-internal/external-download-imported"),
                             json={"client_ref": client_ref}, headers=get_internal_api_headers(),
                             timeout=10, verify=False)
        if resp.status_code != 200:
            print(f"[ingest-processor] WARN: Web app answered {resp.status_code} to the import of {client_ref}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[ingest-processor] WARN: Could not tell the web app about {client_ref}: {e}", flush=True)


def notify_requests_waiting() -> None:
    """A book arrived without a manifest. Some download sources (Shelfmark) write none, so when
    requests are still open, ask the web app to check them against the library now. The same goes
    for books people asked for by title. Best effort."""
    try:
        import cwa_external_downloads
        if not cwa_external_downloads.has_open() and not cwa_external_downloads.list_asked():
            return
    except Exception:  # noqa: BLE001
        return
    try:
        _post_internal_endpoint("/cwa-internal/external-download-imported", {"check_open": True})
    except Exception as e:  # noqa: BLE001
        print(f"[ingest-processor] WARN: Could not ask the web app to check open download requests: {e}", flush=True)


def finish_import_request(client_ref: str, manifest_path: str, book_id, error: str | None = None) -> None:
    """Report an "import" manifest's outcome to its external download request, then tidy the
    manifest away: deleted on success, kept as .cwa.failed.json otherwise."""
    try:
        import cwa_external_downloads
        found = cwa_external_downloads.record_import(client_ref, book_id=book_id,
                                                     error=None if book_id is not None else (error or NOT_IMPORTED))
        if not found:
            print(f"[ingest-processor] No download request matches {client_ref}; imported normally", flush=True)
        elif book_id is not None:
            print(f"[ingest-processor] Download request {client_ref} is in the library as book {book_id}", flush=True)
            notify_request_imported(client_ref)
        else:
            print(f"[ingest-processor] Download request {client_ref} failed: {error or NOT_IMPORTED}", flush=True)
    except Exception as e:  # noqa: BLE001 - the import itself already happened
        print(f"[ingest-processor] WARN: Could not record the download request outcome: {e}", flush=True)
    try:
        if os.path.exists(manifest_path):
            if book_id is not None:
                os.remove(manifest_path)
            else:
                os.replace(manifest_path, manifest_path[:-len(".cwa.json")] + ".cwa.failed.json")
    except OSError as e:
        print(f"[ingest-processor] WARN: Failed to tidy manifest {manifest_path}: {e}", flush=True)


def main(filepath=None):
    """Command line entry point. Exit codes: 0 done (imported, skipped or set aside),
    1 error, 2 busy (the library or the ingest lock is held; retry later)."""

    if filepath is None:
        if len(sys.argv) < 2:
            print("[ingest-processor] ERROR: No file path provided", flush=True)
            print("[ingest-processor] Usage: python ingest_processor.py <filepath>", flush=True)
            return 1
        filepath = sys.argv[1]

    if filepath == "--post-batch-follow-up":
        return run_post_batch_follow_up()

    if filepath == "--post-import":
        return run_post_import(sys.argv[2] if len(sys.argv) > 2 else "", fetch="no-fetch" not in sys.argv[3:])

    return process(filepath)


# What became of the last file process() took: {"book_id": 5}, plus "duplicate" when the library
# already had it; {"ignored": True} for a format set to be ignored; {} when no book came of it.
last_outcome: dict = {}


def _outcome_of(nbp) -> dict:
    if nbp.is_ignored():
        return {"ignored": True}
    if nbp.last_import_was_duplicate:
        return {"duplicate": True, "book_id": nbp.duplicate_of}
    return {"book_id": nbp.last_added_book_id} if nbp.last_added_book_id is not None else {}


def _set_aside_duplicate(nbp, known: int | None, why: str) -> bool:
    """Skip a file that the library has as book ``known``. False when it has to be imported:
    there is no such book, or no copy of the file could be kept."""
    if known is None or not (nbp.kept_original or original_uploads.quarantine(nbp.filepath)):
        return False
    print(f"[ingest-processor] {nbp.filename} {why} book id {known}; "
          f"{'the original stays where it is' if nbp.kept_original else 'kept in processed_books/duplicates'} "
          "and it is not imported again", flush=True)
    nbp.last_added_book_id = nbp.duplicate_of = known
    nbp.last_import_was_duplicate = True
    nbp.add_to_libraries([known], existing=True)
    return True


def process(filepath: str) -> int:
    """Import one file, or every file in a folder (inotify does not report the files
    inside a folder that was moved in). Returns the exit code main() would. Safe to
    call again in the same process: the ingest lock is held only while it runs."""
    taken = []
    last_outcome.clear()
    try:
        return _process(filepath, taken)
    finally:
        for _ in taken:
            _release_ingest_lock()


def _process(filepath: str, taken: list) -> int:
    nbp = None
    skip_delete = False
    import_ref = None  # client_ref of an external download request ("import" manifest)
    manifest_path = filepath + ".cwa.json"
    try:
        ##############################################################################################
        # Truncates the filename if it is too long
        MAX_LENGTH = 150
        filename = os.path.basename(filepath)
        name, ext = os.path.splitext(filename)
        allowed_len = MAX_LENGTH - len(ext)

        # macOS metadata, not books: AppleDouble "._name" files and __MACOSX folders (#1242)
        if is_macos_metadata(filepath):
            print(f"[ingest-processor] Skipping system metadata file (macOS/NAS): {filename}", flush=True)
            return

        # Ignore sidecar manifests entirely (handled when the real file is processed)
        if filename.endswith(".cwa.json") or filename.endswith(".cwa.failed.json"):
            print(f"[ingest-processor] Skipping sidecar manifest file: {filename}", flush=True)
            return 0

        if _is_missing_ingest_target(filepath):
            print(f"[ingest-processor] Skipping missing ingest target: {filepath}", flush=True)
            return 0

        # "book.fb2.zip" is a zipped FB2, which calibre reads as .fbz (#59)
        if filename.lower().endswith(".fb2.zip") and os.path.isfile(filepath):
            fbz_path = filepath[:-len(".fb2.zip")] + ".fbz"
            os.rename(filepath, fbz_path)
            if os.path.exists(filepath + ".cwa.json"):
                os.rename(filepath + ".cwa.json", fbz_path + ".cwa.json")
            filepath = fbz_path
            manifest_path = filepath + ".cwa.json"
            filename = os.path.basename(filepath)
            name, ext = os.path.splitext(filename)
            allowed_len = MAX_LENGTH - len(ext)

        if len(name) > allowed_len:
            new_name = name[:allowed_len] + ext
            new_path = os.path.join(os.path.dirname(filepath), new_name)
            os.rename(filepath, new_path)
            if os.path.exists(filepath + ".cwa.json"):
                # Keep the sidecar manifest with its book.
                os.rename(filepath + ".cwa.json", new_path + ".cwa.json")
            filepath = new_path
            manifest_path = filepath + ".cwa.json"
        ###############################################################################################
        if os.path.isdir(filepath) and Path(filepath).exists():
            # print(os.listdir(filepath))
            exit_code = 0
            for filename in os.listdir(filepath):
                f = os.path.join(filepath, filename)
                if Path(f).exists():
                    child_exit = process(f)
                    if child_exit:
                        exit_code = int(child_exit)
            return exit_code

        if not _acquire_ingest_lock():
            return 2
        taken.append(True)
        initialize_runtime()

        nbp = NewBookProcessor(filepath)

        # If this file is not an ignored temporary, wait briefly for stability to avoid importing a still-growing file
        if not nbp.is_ignored():
            timeout_minutes = nbp.cwa_settings.get('ingest_timeout_minutes', 15)
            print(f"[ingest-processor] Checking if file is ready (timeout: {timeout_minutes} minutes): {nbp.filename}", flush=True)
            ready = nbp.is_file_in_use()
            if not ready:
                print(f"[ingest-processor] WARN: File did not become ready in time or vanished (after {timeout_minutes} minutes): {nbp.filename}", flush=True)
                skip_delete = True
                return 0

        # Sidecar manifest handling for explicit actions (e.g., add_format)
        manifest_path = filepath + ".cwa.json"
        try:
            if Path(manifest_path).exists():
                with open(manifest_path, 'r', encoding='utf-8') as mf:
                    manifest = json.load(mf)
                action = manifest.get("action")
                if action == "import":
                    # A requested download (from a download source): import as usual, then
                    # report the resulting book id against the request.
                    ref = manifest.get("client_ref")
                    import_ref = ref if isinstance(ref, str) and ref else None
                    nbp.kept_original = manifest.get("kept_original") is True
                    nbp.request_ref = import_ref
                    uploader = manifest.get("uploaded_by")
                    if isinstance(uploader, int) and not isinstance(uploader, bool):
                        nbp.uploaded_by = uploader
                    nbp.libraries = library_books.ids(manifest.get("libraries"))
                if action == "add_format":
                    success = False
                    try:
                        book_id = int(manifest.get("book_id", -1))
                    except Exception:
                        book_id = -1
                    
                    if book_id > -1:
                        # Validate book exists before attempting add_format
                        if nbp._validate_book_exists(book_id):
                            nbp.add_format_to_book(book_id, filepath)
                            if nbp.import_busy:
                                # Keep the file and its manifest; exit 2 retries both.
                                skip_delete = True
                                return 2
                            success = nbp.format_added
                        else:
                            print(f"[ingest-processor] ERROR: Book ID {book_id} not found in library for {os.path.basename(filepath)}", flush=True)
                            nbp.backup(filepath, backup_type="failed")
                    else:
                        print(f"[ingest-processor] ERROR: Invalid book_id in manifest for {os.path.basename(filepath)}", flush=True)
                        nbp.backup(filepath, backup_type="failed")
                    
                    # Cleanup manifest: delete on success, preserve on failure for debugging
                    try:
                        if success:
                            os.remove(manifest_path)
                        else:
                            failed_manifest_path = manifest_path.replace(".cwa.json", ".cwa.failed.json")
                            os.rename(manifest_path, failed_manifest_path)
                            print(f"[ingest-processor] Preserved failed manifest: {os.path.basename(failed_manifest_path)}", flush=True)
                    except Exception as e:
                        print(f"[ingest-processor] WARN: Failed to handle manifest cleanup: {e}", flush=True)
                    
                    nbp.delete_current_file()
                    return 0
        except Exception as e:
            print(f"[ingest-processor] Error processing manifest file: {e}", flush=True)
            # Continue with normal processing if manifest handling fails

        # Check if the user has chosen to exclude files of this type from the ingest process
        if nbp.is_ignored():
            # Do NOT delete ignored temporary files; they may be renamed shortly (e.g. .uploading -> .epub)
            print(f"[ingest-processor] Skipping ignored/temporary file (no action taken): {nbp.filename}", flush=True)
            skip_delete = True
            return 0

        # "Prevent exact duplicate imports": the same bytes imported before, into a
        # book that still has that format, are set aside instead of imported again.
        if original_uploads.enabled(nbp.cwa_settings):
            try:
                nbp.original_sha256 = original_uploads.sha256_file(filepath)
                nbp.original_size = os.path.getsize(filepath)
            except OSError as e:
                print(f"[ingest-processor] WARN: Could not hash {nbp.filename}: {e}", flush=True)
            if nbp.original_sha256:
                known = original_uploads.known_book(nbp.original_sha256, nbp.metadata_db)
                if _set_aside_duplicate(nbp, known, "is an exact copy of a file already imported as"):
                    if import_ref:
                        finish_import_request(import_ref, manifest_path, known)
                        import_ref = None
                    return 0

        nbp.use_book_name()
        nbp.run_import_plugins()

        if nbp.refuse_drm_locked():
            pass  # kept out of the library, with a copy in processed_books/failed
        elif nbp.is_target_format: # File can just be imported
            print(f"\n[ingest-processor]: No conversion needed for {nbp.filename}, importing now...", flush=True)
            nbp.add_book_to_library(nbp.book_file)
        elif nbp.is_supported_audiobook():
            print(f"\n[ingest-processor]: No conversion needed for {nbp.filename}, is audiobook, importing now...", flush=True)
            nbp.add_book_to_library(nbp.book_file, False, Path(nbp.filename).suffix)
        else:
            if nbp.auto_convert_on and nbp.can_convert and nbp.input_format not in nbp.convert_ignored_formats and nbp.needs_plugin():
                print(f"[ingest-processor]: Calibre can't read {nbp.input_format.upper()} files without a plugin. Install one under Settings > Integrations > "
                      f"Calibre plugins and try {nbp.filename} again from there. A copy is in processed_books/failed.", flush=True)
                nbp.backup(filepath, backup_type="failed")
            elif nbp.auto_convert_on and nbp.can_convert: # File can be converted to target format and Auto-Converter is on

                if nbp.input_format in nbp.convert_ignored_formats: # File could be converted & the converter is activated but the user has specified files of this format should not be converted
                    print(f"\n[ingest-processor]: {nbp.filename} not in target format but user has told CWA not to convert this format so importing the file anyway...", flush=True)
                    nbp.add_book_to_library(nbp.book_file)
                    convert_successful = False
                elif nbp.target_format == "kepub": # File is not in the convert ignore list and target is kepub, so we start the kepub conversion process
                    convert_successful, converted_filepath = nbp.convert_to_kepub()
                else: # File is not in the convert ignore list and target is not kepub, so we start the regular conversion process
                    convert_successful, converted_filepath = nbp.convert_book()

                if convert_successful: # If previous conversion process was successful, remove tmp files and import into library
                    nbp.add_book_to_library(converted_filepath, original_format=nbp.input_format) # type: ignore

                    # If the original format should be retained, also add it as an additional format.
                    # Only onto the book this file became: not when calibredb ignored the
                    # converted file as a duplicate (#1693), refused it, or was busy.
                    if nbp.last_added_book_id is not None and nbp.input_format in nbp.convert_retained_formats and nbp.input_format not in nbp.ingest_ignored_formats and not getattr(nbp, "last_import_was_duplicate", False):
                        print(f"[ingest-processor]: Retaining original format ({nbp.input_format}) for {nbp.filename}...", flush=True)
                        try:
                            if os.path.exists(nbp.book_file) and os.path.getsize(nbp.book_file) > 0:
                                nbp.add_format_to_book(int(nbp.last_added_book_id), nbp.book_file)
                                if nbp.import_busy:
                                    # The book itself is in; a retry would import it again.
                                    print(f"[ingest-processor] Original format not retained for book id {nbp.last_added_book_id}: library busy", flush=True)
                                    nbp.import_busy = False
                            else:
                                print(f"[ingest-processor] Original file no longer exists or is empty, cannot retain format: {filepath}", flush=True)
                        except Exception as e:
                            print(f"[ingest-processor] Error adding retained format: {e}", flush=True)
                        if not (nbp.format_added or nbp.failed_copy):
                            nbp.backup(filepath, backup_type="failed")

            elif nbp.can_convert and not nbp.auto_convert_on: # Books not in target format but Auto-Converter is off so files are imported anyway
                print(f"\n[ingest-processor]: {nbp.filename} not in target format but CWA Auto-Convert is deactivated so importing the file anyway...", flush=True)
                nbp.add_book_to_library(nbp.book_file)
            else:
                print(f"[ingest-processor]: Cannot convert {nbp.filepath}. {nbp.input_format} is currently unsupported / is not a known ebook format.", flush=True)
                # Keep a copy in processed_books/failed before cleanup deletes
                # the ingest original - without this the file is lost entirely.
                nbp.backup(filepath, backup_type="failed")
                print(f"[ingest-processor]: Kept a copy of {nbp.filename} in processed_books/failed.", flush=True)

        if nbp.import_busy:
            # Keep the file in the ingest folder; exit 2 means "busy, retry later" to both
            # the ingest service and the job worker.
            skip_delete = True
            return 2
        if import_ref:
            finish_import_request(import_ref, manifest_path, nbp.last_added_book_id or nbp.duplicate_of)
        elif nbp.last_added_book_id:
            notify_requests_waiting()
        return 0

    except Exception as e:
        print(f"[ingest-processor] Unexpected error during processing: {e}", flush=True)
        if import_ref:
            finish_import_request(import_ref, manifest_path, None, f"Import failed: {e}")
        raise
    finally:
        # Ensure cleanup always happens, even if an exception occurred
        if nbp:
            last_outcome.clear()
            last_outcome.update(_outcome_of(nbp))
            try:
                if skip_delete:
                    print(f"[ingest-processor] Skipping delete for ignored/temporary file: {nbp.filename}", flush=True)
                elif not nbp.may_leave_ingest():
                    print(f"[ingest-processor] {nbp.filename} was not imported and could not be copied to "
                          "processed_books/failed, so it stays in the ingest folder", flush=True)
                else:
                    nbp.delete_current_file()
                    if (nbp.uploaded_by is not None or nbp.kept_original) and os.path.exists(manifest_path):
                        # The manifest only named the uploader (#73, #889) or marked a kept original
                        os.remove(manifest_path)
            except Exception as e:
                print(f"[ingest-processor] Error deleting current file during cleanup: {e}", flush=True)

            try:
                # Cleanup the temp conversion folder, which now contains the staging dir
                shutil.rmtree(nbp.tmp_conversion_dir, ignore_errors=True)
            except Exception as e:
                print(f"[ingest-processor] Error cleaning up temp conversion directory: {e}", flush=True)

            try:
                del nbp # New in Version 2.0.0, should drastically reduce memory usage with large ingests
            except Exception:
                pass  # Ignore errors in cleanup

if __name__ == "__main__":
    sys.exit(main())
