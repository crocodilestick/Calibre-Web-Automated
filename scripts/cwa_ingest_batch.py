# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Batched EPUB import for the job worker.

One call imports many waiting EPUBs: each is staged (and run through the
Kindle EPUB fixer when that is on), its OPF is read with
``cps/library/opf_fast.py``, and then all of them go to the library writer's
``add_books`` in one request (calibre's own database code, in a helper process
that stays up). The per-book steps that need the web app's modules (metadata
fetch, auto-send, KOReader checksums) then run once for the whole batch in a
single ``ingest_processor.py --post-import`` child.

Only plain EPUB imports are batched: a file needing conversion, a sidecar
manifest, an ignored format or an EPUB the fast parser refuses goes through
``ingest_processor.py`` as before. Batching is on when the cache writer is
(``CWA_LIBRARY_WRITER=native``, the worker default, or ``cache``) unless ``CWA_INGEST_BATCH=0``.

Stdlib only plus the scripts' own modules; no Flask, no ``cps`` package import.
"""

import importlib.util
import json
import multiprocessing
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Dict, List, Optional

from cwa_plugin_store import plugin_store
from cwa_paths import paths
import hardcover_id_match
import ingest_files
import library_books
import import_safety
import original_uploads
import shared_originals
import value_rules

BATCH_LIMIT_DEFAULT = 500


# ── cps modules that are safe to load on their own (stdlib only) ──────────
_loaded: Dict[str, object] = {}


def _load_cps_file(relpath: str, name: str):
    """Load one stdlib-only file from cps/ without importing the cps package
    (which would build the Flask app). Same trick as scripts/cwa_paths.py."""
    if name in _loaded:
        return _loaded[name]
    dotted = "cps." + relpath[:-3].replace("/", ".")
    module = sys.modules.get(dotted) or sys.modules.get(name)
    if module is None:
        path = os.path.join(paths.app_dir(), "cps", *relpath.split("/"))
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    _loaded[name] = module
    return module


def opf_fast():
    return _load_cps_file("library/opf_fast.py", "cwa_opf_fast")


def writer_module():
    return _load_cps_file("library/writer.py", "cwa_library_writer")


# ── settings ──────────────────────────────────────────────────────────────
def _norm(value) -> str:
    value = "" if value is None else str(value).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value.strip().lower()


def _norm_list(value) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = value.split(",")
    return [_norm(v) for v in value if v is not None and str(v).strip()]


def read_settings() -> dict:
    """The cwa_settings the batch path needs, read straight from cwa.db with
    the same defaults CWA_DB would fill in."""
    row = {}
    try:
        con = sqlite3.connect(paths.cwa_db_path(), timeout=10)
        con.row_factory = sqlite3.Row
        try:
            r = con.execute("SELECT * FROM cwa_settings LIMIT 1").fetchone()
            row = dict(r) if r else {}
        finally:
            con.close()
    except sqlite3.Error:
        row = {}
    return {
        "auto_convert": bool(row.get("auto_convert", 1)),
        "target_format": _norm(row.get("auto_convert_target_format", "epub")) or "epub",
        "ignored_formats": _norm_list(row.get("auto_ingest_ignored_formats", "")),
        "kindle_epub_fixer": bool(row.get("kindle_epub_fixer", 1)),
        "automerge": _norm(row.get("auto_ingest_automerge", "new_record")) or "new_record",
        "backup_imports": bool(row.get("auto_backup_imports", 1)),
        "backup_conversions": bool(row.get("auto_backup_conversions", 1)),
        "prevent_exact_duplicates": original_uploads.enabled(row),
        "skip_same_hardcover_id": bool(row.get("skip_same_hardcover_id", 0)),
        "split_library": shared_originals.books_dir() != paths.library_dir(),
    }


def enabled() -> bool:
    if os.environ.get("CWA_INGEST_BATCH", "").strip().lower() in ("0", "false", "no", "off"):
        return False
    return os.environ.get("CWA_LIBRARY_WRITER", "").strip().lower() in ("cache", "native")


def batch_limit() -> int:
    try:
        return max(1, int(os.environ.get("CWA_INGEST_BATCH_LIMIT", BATCH_LIMIT_DEFAULT)))
    except ValueError:
        return BATCH_LIMIT_DEFAULT


def eligible(path: str, settings: dict) -> bool:
    """True for an import the batch path does exactly like ingest_processor."""
    if not path.lower().endswith(".epub"):
        return False
    if import_manifest(path) is False:
        return False  # another action (add_format for an existing book) or unreadable
    if "epub" in settings["ignored_formats"]:
        return False
    # EPUB is imported as is when it is the target or the converter is off;
    # anything else (e.g. target kepub) needs a conversion: per-file path.
    if settings["target_format"] != "epub" and settings["auto_convert"]:
        return False
    if settings.get("split_library"):
        return False  # the batch would put the books beside metadata.db
    if import_safety.noted(path):
        return False  # cut off by a power cut; ingest_processor finishes it
    # Import plugins run on the whole batch first (run_plugins). One that acts on the finished
    # import needs calibre's own open library, so then each file goes through calibredb (#243).
    return not plugin_store.wants_calibredb("epub")


# ── import manifests (<file>.cwa.json) ─────────────────────────────────────
MANIFEST_SUFFIX = ".cwa.json"


def import_manifest(path: str):
    """The ``<file>.cwa.json`` beside ``path``: None when there is none, False when it
    asks for something the batch path does not do (add_format) or cannot be read,
    else {"client_ref": str or None, "uploaded_by": int or None, "libraries": [int] or None,
    "kept_original": bool} for an "import" manifest (a download request,
    or a web upload naming its uploader and the libraries it goes into). "kept_original" marks a
    copy from the originals folder (kept_originals.py)."""
    mpath = path + MANIFEST_SUFFIX
    if not os.path.exists(mpath):
        return None
    try:
        with open(mpath, encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(manifest, dict) or manifest.get("action") != "import":
        return False
    ref = manifest.get("client_ref")

    def number(key):
        value = manifest.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None
    return {"client_ref": ref if isinstance(ref, str) and ref else None, "uploaded_by": number("uploaded_by"),
            "libraries": library_books.ids(manifest.get("libraries")),
            "kept_original": manifest.get("kept_original") is True}


def finish_manifest(path: str, manifest: Optional[dict], book_id, error: Optional[str] = None) -> Optional[str]:
    """Settle an import manifest the way ingest_processor does: record the download
    request's outcome (cwa.db), delete the manifest on success, keep it as
    ``.cwa.failed.json`` otherwise. Returns the client_ref to tell the web app about
    (a request now in the library), which the caller does off the writer lane."""
    if not manifest:
        return None
    mpath = path + MANIFEST_SUFFIX
    ref = manifest.get("client_ref")
    notify = None
    if ref:
        try:
            import cwa_external_downloads
            import ingest_processor
            found = cwa_external_downloads.record_import(
                ref, book_id=book_id,
                error=None if book_id is not None else (error or ingest_processor.NOT_IMPORTED))
            if not found:
                print(f"[cwa-ingest] No download request matches {ref}; imported normally", flush=True)
            elif book_id is not None:
                print(f"[cwa-ingest] Download request {ref} is in the library as book {book_id}", flush=True)
                notify = ref
            else:
                print(f"[cwa-ingest] Download request {ref} failed: {error}", flush=True)
        except Exception as e:  # noqa: BLE001 - the import itself already happened
            print(f"[cwa-ingest] WARN: Could not record the download request outcome: {e}", flush=True)
    try:
        if os.path.exists(mpath):
            if book_id is not None or not ref:
                os.remove(mpath)   # done, or only named the uploader
            else:
                os.replace(mpath, mpath[:-len(MANIFEST_SUFFIX)] + ".cwa.failed.json")
    except OSError as e:
        print(f"[cwa-ingest] WARN: Failed to tidy manifest {mpath}: {e}", flush=True)
    return notify


# ── preparing one book (runs in a process pool when the fixer is on) ──────
_FIXER_DB = None


def _fixer_db():
    """One CWA_DB for every book this process fixes (opening one costs dozens of commits)."""
    global _FIXER_DB
    if _FIXER_DB is None:
        from cwa_db import CWA_DB
        _FIXER_DB = CWA_DB()
    return _FIXER_DB


def prepare(path: str, workdir: str, run_fixer: bool, made: Optional[str] = None) -> dict:
    """Stage ``path`` under ``workdir``, fix it if asked, read its metadata. ``made`` is the
    file a calibre plugin turned it into, imported in its place.
    Returns a writer item, or ``{"error": ..., "per_file": bool}``."""
    try:
        os.makedirs(workdir, exist_ok=True)
        staged = os.path.join(workdir, ingest_files.book_name(path))
        shutil.copy2(path, staged)
        if os.path.getsize(staged) == 0:
            return {"error": "file is empty", "per_file": True}
        source = import_path = made or staged
        if plugin_store.epub_drm_scheme(source):
            # The per-file path decides what happens to it (CWA_INGEST_REJECT_DRM),
            # and the fixer must not rewrite a book that a plugin could still unlock.
            return {"error": "still DRM-protected", "per_file": True}
        if run_fixer:
            fixed_dir = os.path.join(workdir, "fixed")
            os.makedirs(fixed_dir, exist_ok=True)
            from kindle_epub_fixer import EPUBFixer
            try:
                # a directory needs its trailing separator: the fixer appends the name
                # keep_unchanged: a book needing no fix is imported as is, not rewritten
                EPUBFixer(db=_fixer_db(), quiet=True, keep_unchanged=True).process(
                    input_path=source, output_path=fixed_dir + os.sep)
                fixed = os.path.join(fixed_dir, os.path.basename(source))
                if os.path.exists(fixed) and os.path.getsize(fixed) > 0:
                    import_path = fixed
            except Exception as e:  # the per-file path imports the original too
                print(f"[cwa-ingest] Kindle EPUB fixer failed on {os.path.basename(path)}: {e}; "
                      "importing the original", flush=True)
        if not import_path.lower().endswith(".epub"):
            return {"error": "a calibre plugin made another format", "per_file": True}
        parser = opf_fast()
        try:
            item = parser.parse_epub(import_path, cover_dir=os.path.join(workdir, "cover"))
        except parser.OpfError as e:
            return {"error": f"OPF: {e}", "per_file": True}
        item["path"] = import_path
        item["staged"] = staged
        return item
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}", "per_file": True}


def _prepare_many(jobs):
    if not any(j[2] for j in jobs):   # no fixer, no cwa.db
        return [prepare(*j) for j in jobs]
    db = _fixer_db()
    db.defer_commits = True       # one commit for the fixer's rows of this chunk, not one per book
    try:
        return [prepare(*j) for j in jobs]
    finally:
        db.defer_commits = False
        try:
            db.commit_deferred()
        except Exception as e:
            print(f"[cwa-ingest] could not record Kindle EPUB fixer runs in cwa.db: {e}", flush=True)


def _die_with_parent(parent_pid: int, interval: float = 0.5) -> None:
    """Pool initializer: exit as soon as the worker that started us is gone.

    A killed worker otherwise leaves this child idle and alive until the
    container restarts (before #52 it also held the fixer's lock, so every
    later batch was told "fixer busy"). A thread watching getppid() works whatever
    thread or process the parent was; PR_SET_PDEATHSIG would follow the
    parent thread, which is not what we want here.
    """
    import threading

    def watch():
        while os.getppid() == parent_pid:
            time.sleep(interval)
        os._exit(1)   # the kernel drops our flock with the process

    threading.Thread(target=watch, name="die-with-parent", daemon=True).start()


MIN_JOBS_PER_CHILD = 25   # below this a child's start-up (~0.3 s) costs more than it saves


def prepare_workers() -> int:
    """Children for the fixer step: CWA_INGEST_PREPARE_WORKERS, else up to 4 cores."""
    try:
        n = int(os.environ.get("CWA_INGEST_PREPARE_WORKERS", "0"))
    except ValueError:
        n = 0
    if n <= 0:
        try:
            n = len(os.sched_getaffinity(0))
        except (AttributeError, OSError):
            n = os.cpu_count() or 1
        n = min(4, n)
    return max(1, n)


def run_plugins(paths_in: List[str], root: str) -> Dict[int, str]:
    """Run calibre's import plugins on the batch, in one calibre process, and return
    {index: the file one of them made}. A plugin that fails never holds a book back: it is
    imported as it came."""
    if not paths_in or not plugin_store.runs_on_import("epub"):
        return {}
    started = time.time()
    try:
        reply = plugin_store.run_imports([(p, os.path.join(root, str(i), "plugins")) for i, p in enumerate(paths_in)])
    except (plugin_store.PluginError, OSError) as e:
        print(f"[cwa-ingest] WARN: calibre import plugins did not run on this batch: {e}", flush=True)
        return {}
    if (reply.get("output") or "").strip():
        print(reply["output"].strip(), flush=True)
    made = {}
    for i, (path, book) in enumerate(zip(paths_in, reply["books"])):
        if book.get("error"):
            print(f"[cwa-ingest] WARN: calibre import plugins failed on {os.path.basename(path)}: {book['error']}", flush=True)
        elif os.path.realpath(book["path"]) != os.path.realpath(path):
            made[i] = book["path"]
    if made and read_settings()["backup_conversions"]:
        for i in made:
            if not (import_manifest(paths_in[i]) or {}).get("kept_original"):
                backup(paths_in[i], "converted")
    print(f"[cwa-ingest] calibre import plugins changed {len(made)} of {len(paths_in)} book(s) in "
          f"{time.time() - started:.1f} s", flush=True)
    return made


def prepare_all(paths_in: List[str], root: str, run_fixer: bool) -> List[dict]:
    made = run_plugins(paths_in, root)
    jobs = [(p, os.path.join(root, str(i)), run_fixer, made.get(i)) for i, p in enumerate(paths_in)]
    if not run_fixer or not jobs:
        return _prepare_many(jobs)
    # The fixer runs in one short-lived child for the whole batch, never in the
    # worker itself: it loads its own modules and settings, and a crash in it must
    # not take the worker down. (It used to take a lock at import, too.)
    # The fixer is CPU-bound and takes no lock in process(), so the batch is split
    # into contiguous chunks over a few children; results keep the input order.
    ctx = multiprocessing.get_context("spawn")  # the worker is threaded: never fork it
    n = min(prepare_workers(), max(1, len(jobs) // MIN_JOBS_PER_CHILD))
    size = -(-len(jobs) // n)
    chunks = [jobs[i:i + size] for i in range(0, len(jobs), size)]
    try:
        with ProcessPoolExecutor(max_workers=len(chunks), mp_context=ctx,
                                 initializer=_die_with_parent, initargs=(os.getpid(),)) as pool:
            futures = [pool.submit(_prepare_many, c) for c in chunks]
            return [item for f in futures for item in f.result()]
    except (BrokenProcessPool, SystemExit):
        return [{"error": "Kindle EPUB fixer process failed", "busy": True} for _ in jobs]


# ── after the import ──────────────────────────────────────────────────────
def backup(src: str, kind: str) -> bool:
    """False when no copy could be made."""
    try:
        copy = ingest_files.keep_copy(src, paths.processed_books_dir(kind), ingest_files.book_name(src))
        if kind == "failed":
            import_safety.fsync(copy)   # soon the only one
        return True
    except OSError as e:
        print(f"[cwa-ingest] could not back up {src} to {kind}/: {e}", flush=True)
        return False


def log_imports(names: List[str], backed_up: bool) -> None:
    if not names:
        return
    try:
        from cwa_db import CWA_DB
        db = CWA_DB()
        db.import_add_entries(names, str(backed_up))
    except Exception as e:
        print(f"[cwa-ingest] could not record imports in cwa.db: {e}", flush=True)


def find_repeats(paths_in: List[str]) -> tuple:
    """For "Prevent exact duplicate imports": ({index: book_id} for files whose exact
    bytes were imported before into a book that still has its EPUB,
    {index: (sha256, size)} for every file that could be hashed)."""
    metadata_db = str(writer_module().library_db_path(paths.library_dir()))
    hashes, repeats = {}, {}
    for i, path in enumerate(paths_in):
        try:
            hashes[i] = (original_uploads.sha256_file(path), os.path.getsize(path))
        except OSError as e:
            print(f"[cwa-ingest] could not hash {path}: {e}", flush=True)
            continue
        known = original_uploads.known_book(hashes[i][0], metadata_db)
        if known is not None:
            repeats[i] = known
    return repeats, hashes


def find_same_hardcover_id(files: List[tuple]) -> tuple:
    """For "Skip books with the same Hardcover ID", with (path, the uuid its book gets) of each file:
    ({index: book_id} for files that a book in the library matches, the indexes of files that match
    an earlier one of these)."""
    books = [hardcover_id_match.read(path) for path, _uuid in files]
    seen, later = {}, set()
    for i, book in enumerate(books):
        if book:
            book["uuid"] = files[i][1]
            earlier = seen.setdefault((book["id"], book["languages"]), [])
            if not all(hardcover_id_match.other_volume(book, other) for other in earlier):
                later.add(i)
            earlier.append(book)
    known = hardcover_id_match.known_books(books, "EPUB", metadata_db())
    return {i: book_id for i, book_id in enumerate(known) if book_id is not None}, later


def record_hashes(imported: List[tuple]) -> None:
    """imported: (sha256 or "", size, book_id, filename) for each book the batch added.
    Every import is remembered by its file name; the hash only when one was taken."""
    if not imported:
        return
    try:
        metadata_db = str(writer_module().library_db_path(paths.library_dir()))
        original_uploads.record_many([(sha, size, book_id, "EPUB", name) for sha, size, book_id, name in imported],
                                     metadata_db)
    except Exception as e:  # noqa: BLE001 - bookkeeping only; the books are in
        print(f"[cwa-ingest] could not record the imported file names: {e}", flush=True)


def record_for_review(entries: List[dict]) -> None:
    """Put the batch's books on the Review list, in one transaction."""
    if not entries:
        return
    try:
        import book_review
        book_review.record_imports(entries, str(writer_module().library_db_path(paths.library_dir())))
    except Exception as e:  # noqa: BLE001 - bookkeeping only; the books are in
        print(f"[cwa-ingest] could not add the books to the Review list: {e}", flush=True)


def add_to_libraries(entries: List[dict]) -> None:
    """Put the batch's books into their libraries, in one transaction."""
    try:
        library_books.record(paths.app_db_path(), str(writer_module().library_db_path(paths.library_dir())), entries)
    except Exception as e:  # noqa: BLE001 - the web app puts them where loose books go later on
        print(f"[cwa-ingest] could not put {len(entries)} book(s) into their libraries: {e}", flush=True)


def begin_import() -> None:
    """Hide the books about to be added when they are held for review. Raises a retryable
    error when that can't be arranged: then nothing may be added."""
    import book_review
    try:
        book_review.begin_import(str(writer_module().library_db_path(paths.library_dir())))
    except book_review.HoldError as e:
        e.retryable = True
        raise


def settle_import() -> None:
    import book_review
    book_review.settle_import(str(writer_module().library_db_path(paths.library_dir())))


def clear_overwritten_origins(book_ids: List[int], automerge: str) -> None:
    """A batched EPUB merged into an existing book with automerge 'overwrite' replaced
    that book's EPUB with a native one, so drop any converted-from record for it."""
    if automerge != "overwrite" or not book_ids:
        return
    try:
        from cwa_db import CWA_DB
        db = CWA_DB()
        for book_id in book_ids:
            db.format_origin_clear(book_id, "EPUB")
    except Exception as e:
        print(f"[cwa-ingest] could not clear format origins in cwa.db: {e}", flush=True)


def metadata_db() -> str:
    return str(writer_module().library_db_path(paths.library_dir()))


def set_aside(books: Dict[str, int]) -> List[str]:
    """Take the batch's ingest files ({path: book id}) out of the ingest folder. Returns those
    that have to stay, because the disk couldn't store their books."""
    left = {path: book_id for path, book_id in books.items()
            if not import_safety.set_aside(path, [book_id], paths.ingest_dir())}
    if not left or import_safety.on_disk(left.values(), metadata_db(), shared_originals.books_dir()):
        return []
    return list(left)


def remove_source(path: str, libraries: Optional[library_books.Lookup] = None) -> None:
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f"[cwa-ingest] could not delete {path} after import: {e}", flush=True)
    # an empty sub-folder of the ingest folder goes too, as ingest_processor does
    parent = os.path.dirname(path)
    try:
        if os.path.normpath(parent) != os.path.normpath(paths.ingest_dir()) and not os.listdir(parent) \
                and not library_books.is_library_folder(paths.app_db_path(), parent, paths.ingest_dir(), libraries):
            os.rmdir(parent)
    except OSError:
        pass


def new_workdir() -> str:
    base = paths.conversion_tmp_dir()
    os.makedirs(base, exist_ok=True)
    # Batches run one at a time on the writer lane, so an older batch_ folder was
    # left by a worker killed mid-batch (its finally never ran).
    for name in os.listdir(base):
        if name.startswith("batch_"):
            shutil.rmtree(os.path.join(base, name), ignore_errors=True)
    return tempfile.mkdtemp(prefix="batch_", dir=base)


_INGEST_NS = uuid.UUID("5d1f0c1e-8a43-4f0e-9a51-6c0a3b7e2d94")


def ingest_uuid(job_id, path: str) -> Optional[str]:
    """The uuid a new book from this ingest job gets (native writer). The same job
    retried after a crash finds its book by it instead of adding it twice. The
    file's size and mtime keep a reset job table from matching an old book."""
    if job_id is None:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return str(uuid.uuid5(_INGEST_NS, f"{job_id}:{os.path.basename(path)}:{st.st_size}:{st.st_mtime_ns}"))


def import_batch(writer, items: List[dict], automerge: str, timeout: float) -> List[dict]:
    """``writer.add_books`` on the prepared items, without our private keys. Only
    the native writer takes an item's uuid."""
    private = {"staged"} if type(writer).__name__ == "NativeWriter" else {"staged", "uuid"}
    clean = [{k: v for k, v in item.items() if k not in private} for item in items]
    rules, used = apply_value_rules(clean)
    results = writer.add_books(clean, automerge=automerge, timeout=timeout)
    for use, result in zip(used, results):
        # Only a new book got its values: a merged or refused one changed nothing.
        if not ({"error", "merged", "duplicate"} & set(result)):
            rules.hits.update(use[0])
            rules.left_out.update(use[1])
    value_rules.save_use(rules)
    return results


def apply_value_rules(items: List[dict]) -> tuple:
    """Tidy the tags, series, publishers and languages of books about to be added, in place
    (the Metadata manager's rules). Returns the rules and what each item used of them."""
    rules = value_rules.load(known=value_rules.known_in(str(writer_module().library_db_path(paths.library_dir()))))
    used = []
    if rules.active():
        native = sys.modules[writer_module()._native_writer_class().__module__]
        for item in items:
            rules.clean_item(item, native.canonicalize_lang)
            used.append((rules.hits, rules.left_out))
            rules.hits, rules.left_out = Counter(), Counter()
    return rules, used


def _one_value(db_path: str, sql: str):
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    try:
        row = con.execute(sql).fetchone()
    finally:
        con.close()
    return row[0] if row else None


def unicode_paths_needed(book_ids) -> bool:
    """Whether any of these books needs its calibre ASCII path renamed to the
    Unicode form (#1479): Unicode file names allowed and a title or author with
    non-ASCII characters."""
    ids = [int(i) for i in (book_ids or [])]
    if not ids:
        return False
    if _one_value(paths.app_db_path(), "SELECT config_unicode_filename FROM settings LIMIT 1"):
        return False  # the admin asked for ASCII names, which calibre already wrote
    marks = ",".join("?" * len(ids))
    con = sqlite3.connect(f"file:{writer_module().library_db_path(paths.library_dir())}?mode=ro",
                          uri=True, timeout=5)
    try:
        rows = con.execute(
            f"SELECT b.title, (SELECT a.name FROM authors a JOIN books_authors_link l ON a.id = l.author "
            f"WHERE l.book = b.id ORDER BY l.id LIMIT 1) FROM books b WHERE b.id IN ({marks})", ids).fetchall()
    finally:
        con.close()
    return any(not (value or "").isascii() for row in rows for value in row)


def post_import_needed(book_ids=None) -> bool:
    """Whether any post-import step is switched on: metadata fetch on import,
    KOReader checksums, auto-send for some user, Google Drive sync, or a Unicode
    path rename for one of the books. Most installs have none on, and then the
    ~5 s child (most of it importing the web app's modules) is skipped. When a
    setting can't be read, say yes."""
    try:
        if unicode_paths_needed(book_ids):
            return True
        cwa = paths.cwa_db_path()
        if _one_value(cwa, "SELECT auto_metadata_fetch_enabled FROM cwa_settings LIMIT 1"):
            return True
        if _one_value(cwa, "SELECT koreader_sync_enabled FROM cwa_settings LIMIT 1"):
            return True
        app = paths.app_db_path()
        if _one_value(app, "SELECT 1 FROM user WHERE auto_send_enabled = 1 LIMIT 1"):
            return True
        if _one_value(app, "SELECT config_use_google_drive FROM settings LIMIT 1"):
            return True
        return False
    except sqlite3.Error:
        return True


def summary_line(n: int) -> str:
    return f"batch of {n} book{'s' if n != 1 else ''}"


def now() -> float:
    return time.time()
