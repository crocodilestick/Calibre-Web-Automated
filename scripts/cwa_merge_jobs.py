# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Worker job that copies another Calibre library into this one (library_merge.py looks at it first).

calibre's own "Copy to library" does the copying, inside the helper of cps/library/writer.py, so a
book keeps everything calibre knows about it: metadata, cover, custom columns, dates and uuid. The
library is locked for about a second at a time, and imports and edits go on in between.

It can be stopped, or killed, and started again: a book whose uuid is here already isn't copied twice.
It runs in the lane of the web stories, the one for jobs that may take hours.
"""

import logging
import os
import shutil
import time

import cwa_jobs
import library_books
import library_merge
from cwa_ingest_batch import writer_module
from cwa_jobs import JobError
from cwa_paths import paths
from cwa_worker import handler

log = logging.getLogger("cwa-worker.merge")

TARGET_SECONDS = 1.0           # web edits wait while a batch runs
BATCH_MAX = 50
BUSY_TRIES, BUSY_WAIT = 10, 10.0
BATCH_TIMEOUT = 3600.0         # one audiobook on a slow network share
KEEP_FREE = 200 * 1024 * 1024  # on the library's disk
PROBLEMS_SHOWN = 100


@handler(library_merge.JOB_KIND, lane=cwa_jobs.LANE_STORY, lease_seconds=9.0)
def library_merge_job(ctx, payload):
    wm = writer_module()
    books = library_merge.books_dir()
    env = dict(os.environ)
    if books != paths.library_dir():
        env["CALIBRE_OVERRIDE_DATABASE_PATH"] = paths.metadata_db_path()
    writer = wm.CacheWriter(books, env=env)
    ctx.progress(0.0, "Reading the other library")
    try:
        with library_merge.open_library(payload["folder"]) as source:
            return _copy(ctx, payload, writer, wm.WriterError, source, books)
    except library_merge.MergeError as e:
        raise JobError(str(e), retryable=False)
    except wm.WriterError as e:
        raise JobError(str(e), retryable=e.retryable, backoff=30.0)
    finally:
        writer.close()


def _copy(ctx, payload, writer, writer_error, source, books):
    ids = library_merge.book_ids(source)
    done = {"books": len(ids), "added": 0, "formats": 0, "here": 0, "problems": 0, "first_problems": [], "columns": []}
    if payload.get("columns"):
        done["columns"] = writer.copy_columns(source, timeout=BATCH_TIMEOUT)
    where = library_books.place(paths.app_db_path(), "", paths.ingest_dir(), uploaded_by=payload["user_id"],
                                libraries=payload.get("libraries"))
    at, size, busy = 0, 1, 0
    while at < len(ids):
        ctx.check_cancelled()
        if shutil.disk_usage(books).free < KEEP_FREE:
            raise JobError("The library’s disk is full. The books copied so far are in; make room and start again "
                           "for the rest.", retryable=False)
        batch = ids[at:at + size]
        started = time.monotonic()
        try:
            got = writer.copy_books(source, batch, below=payload["below"], keep_both=bool(payload.get("keep_both")),
                                    timeout=BATCH_TIMEOUT)
        except writer_error as e:
            if e.busy and busy < BUSY_TRIES:
                busy += 1
                ctx.cancel_event.wait(BUSY_WAIT)
                continue
            if e.busy:
                raise
            if len(batch) > 1:   # find the one that does it
                size = 1
                continue
            got = [{"error": str(e)}]
        busy = 0
        _into_libraries(got, where)
        for book_id, one in zip(batch, got):
            _count(done, book_id, one)
        at += len(batch)
        took = max(time.monotonic() - started, 0.001)
        size = max(1, min(BATCH_MAX, size * 2, int(len(batch) * TARGET_SECONDS / took)))
        ctx.progress(at / len(ids), f"{at} of {len(ids)}")
    _name_problems(done, source)
    log.info("brought in %s: %s new, %s got formats, %s were here, %s with problems", payload["folder"],
             done["added"], done["formats"], done["here"], done["problems"])
    return done


def _count(done, book_id, one):
    if "error" not in one:
        done["added" if not one.get("existing") else "formats" if one["formats"] else "here"] += 1
    problem = one.get("error") or "; ".join(
        (["these files are missing: " + ", ".join(one["lost"])] if one.get("lost") else [])
        + (["its cover couldn’t be copied"] if one.get("no_cover") else []))
    if problem:
        done["problems"] += 1
        if len(done["first_problems"]) < PROBLEMS_SHOWN:
            done["first_problems"].append({"id": book_id, "problem": problem})


def _name_problems(done, source):
    titles = library_merge.titles(source, [p["id"] for p in done["first_problems"]])
    for problem in done["first_problems"]:
        problem["title"] = titles.get(problem.pop("id"), "")


def _into_libraries(got, where):
    entries = [{"book_id": one["book_id"], "place": where, "existing": bool(one.get("existing"))}
               for one in got if "error" not in one]
    library_books.record(paths.app_db_path(), paths.metadata_db_path(), entries)
