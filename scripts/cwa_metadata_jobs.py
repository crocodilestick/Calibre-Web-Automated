# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Automatic metadata fetching as worker jobs, on a lane of its own.

* ``metadata_fetch``: books that were just imported. The import is over by then, so slow
  providers hold up neither the ingest folder nor other jobs. The steps that need the
  final metadata (uploader tag, auto-send, KOReader checksums) follow as an
  ``ingest_post_import`` job once the books are done. Books a provider did not answer for
  are tried again after 15 minutes and after 2 hours.
* ``metadata_repair``: books an admin just put back to their file's values, looked up again
  for what they lack. The ones in ``covers`` get a new cover too. Same retries.
* ``metadata_gaps``: existing books that lack something, started from Settings > Metadata.
  It works in slices of about two minutes and queues itself again until no book is left,
  so newly imported books never wait long behind it.
* ``metadata_refresh``: books somebody chose and wants looked up again. Sliced like the
  gaps; the books and how each went are in cwa.db (cps/services/metadata_refresh.py).

The lookups run in ``metadata_fetch_runner.py``.
"""

import json
import logging
import os
import sys
import time

import cwa_ingest_jobs
import cwa_jobs
from cwa_child import ChildDied, JsonChild
from cwa_jobs import JobError, LANE_FETCH, LANE_LIGHT
from cwa_paths import paths
from cwa_worker import handler

log = logging.getLogger("cwa-worker.metadata")

FETCH_KIND = cwa_jobs.METADATA_FETCH_KIND
GAPS_KIND = cwa_jobs.METADATA_GAPS_KIND
REPAIR_KIND = cwa_jobs.METADATA_REPAIR_KIND
REFRESH_KIND = cwa_jobs.METADATA_REFRESH_KIND
START_TIMEOUT = 180.0
BOOK_TIMEOUT = 600.0        # every provider at its deadline, several times over
MERGE_JOBS = 24             # single imports queue one job each; take them together
RETRY_DELAYS = (900.0, 7200.0)
GAPS_SLICE_SECONDS = 120.0
GAPS_PAUSE = 300.0          # wait this long when a provider refuses (rate limit)...
GAPS_MAX_PAUSES = 3         # ...this often per run, then go on without it


class FetchRunner(JsonChild):
    name = "metadata fetch"

    @staticmethod
    def command(job: dict) -> list:
        custom = os.environ.get("CWA_METADATA_FETCH_CMD")
        first = custom.split() if custom else [
            sys.executable, os.path.join(paths.scripts_dir(), "metadata_fetch_runner.py")]
        return first + [json.dumps(job)]


def _run(ctx, job: dict, on_book) -> dict:
    """Run the child, calling ``on_book(message, position)`` per book. Returns its last
    message: how many books it left, and whether it stopped for a provider."""
    child = FetchRunner()
    try:
        child.spawn(child.command(job), env=dict(os.environ), cwd=None, start_timeout=START_TIMEOUT)
        position, waited = 0, time.monotonic()
        while True:
            ctx.check_cancelled()
            message = child.read(1.0)
            if message is None:
                if time.monotonic() - waited > BOOK_TIMEOUT:
                    raise JobError("metadata fetch stopped answering", retryable=True, backoff=60.0)
                continue
            waited = time.monotonic()
            if message.get("op") == "done":
                return message
            if message.get("op") == "book":
                position += 1
                on_book(message, position)
    except ChildDied as e:
        raise JobError(f"metadata fetch: {e}", retryable=True, backoff=60.0)
    finally:
        child.stop()


def _library_changed(store) -> None:
    """Have the web app reload the library and look for duplicates once things are quiet,
    like after an import. A big batch is fetched in many jobs; the last one does this."""
    waiting = store.con.execute("SELECT 1 FROM cwa_jobs WHERE kind = ? AND state = ? AND not_before <= ? LIMIT 1",
                                (FETCH_KIND, cwa_jobs.QUEUED, time.time())).fetchone()
    if waiting:
        return
    cwa_ingest_jobs._touch(cwa_ingest_jobs.dirty_file())
    cwa_ingest_jobs.enqueue_followup(store)


@handler(FETCH_KIND, lane=LANE_FETCH, lease_seconds=60.0)
def metadata_fetch(ctx, payload):
    extra = [] if payload.get("attempt") else ctx.claim_more(MERGE_JOBS)
    # A retry carries no post-import steps; leave those for a turn of their own.
    for job in [j for j in extra if j.payload.get("attempt")]:
        ctx.release_extra(job.id)
        extra.remove(job)
    payloads = [payload] + [j.payload for j in extra]
    book_ids = list(dict.fromkeys(int(i) for p in payloads for i in p.get("book_ids") or []))
    total, changed, retry = len(book_ids), [], []

    def on_book(message, position):
        ctx.progress(position / total if total else None, f"looked up {position} of {total} book(s)")
        if message.get("changed"):
            changed.append(message["id"])
        if message.get("retry"):
            retry.append(message["id"])

    request = {"source": "import", "book_ids": book_ids}
    if ctx.job.attempts > 1:
        request["since"] = ctx.job.created_at     # a worker that died half way: go on from there
    failure = None
    try:
        _run(ctx, request, on_book)
    except JobError as e:
        if ctx.job.attempts < ctx.job.max_attempts:
            raise
        failure = e       # out of tries: the books still get their other steps
    for p in payloads:
        if p.get("post_import"):
            ctx.store.enqueue(cwa_ingest_jobs.POST_IMPORT_KIND, dict(p["post_import"], fetched=True),
                              lane=LANE_LIGHT, max_attempts=cwa_ingest_jobs.POST_IMPORT_MAX_ATTEMPTS,
                              created_by="metadata-fetch")
    attempt = int(payload.get("attempt") or 0)
    if retry and attempt < len(RETRY_DELAYS):
        ctx.store.enqueue(FETCH_KIND, {"book_ids": retry, "attempt": attempt + 1}, lane=LANE_FETCH,
                          delay=RETRY_DELAYS[attempt], created_by="metadata-fetch")
    if changed or any(p.get("post_import") for p in payloads):
        _library_changed(ctx.store)
    result = {"books": total, "changed": len(changed), "retry_later": len(retry)}
    ctx.complete_extras([(j.id, {"with": ctx.job.id}) for j in extra])
    if failure is not None:
        raise JobError(str(failure), retryable=False)
    return result


@handler(REPAIR_KIND, lane=LANE_FETCH, lease_seconds=60.0)
def metadata_repair(ctx, payload):
    book_ids, retry, changed = payload["book_ids"], [], []
    covers = set(payload.get("covers") or ())

    def on_book(message, position):
        ctx.progress(position / len(book_ids), f"looked up {position} of {len(book_ids)} book(s)")
        if message.get("changed"):
            changed.append(message["id"])
        if message.get("cover"):        # a retry must not replace the cover kept for Undo
            covers.discard(message["id"])
        if message.get("retry"):
            retry.append(message["id"])

    request = {"source": "repair", "book_ids": book_ids}
    if covers:
        request["covers"] = sorted(covers)
    if ctx.job.attempts > 1:
        request["since"] = ctx.job.created_at
    _run(ctx, request, on_book)
    attempt = int(payload.get("attempt") or 0)
    if retry and attempt < len(RETRY_DELAYS):
        again = {"book_ids": retry, "attempt": attempt + 1}
        if covers & set(retry):
            again["covers"] = sorted(covers & set(retry))
        ctx.store.enqueue(REPAIR_KIND, again, lane=LANE_FETCH,
                          delay=RETRY_DELAYS[attempt], created_by=ctx.job.created_by)
    if changed:
        _library_changed(ctx.store)
    return {"books": len(book_ids), "changed": len(changed), "retry_later": len(retry)}


@handler(GAPS_KIND, lane=LANE_FETCH, lease_seconds=60.0)
def metadata_gaps(ctx, payload):
    started = float(payload["started"])

    def on_book(message, position):
        ctx.progress(message=f"looked up {position} book(s)")

    pauses = int(payload.get("pauses") or 0)
    end = _run(ctx, {"source": "gaps", "since": started, "seconds": GAPS_SLICE_SECONDS,
                     "patient": pauses < GAPS_MAX_PAUSES}, on_book)
    left, paused = int(end.get("left") or 0), bool(end.get("paused"))
    if left:
        # Behind any book imported meanwhile.
        ctx.check_cancelled()
        ctx.store.enqueue(GAPS_KIND, dict(payload, pauses=pauses + paused), lane=LANE_FETCH, priority=-10,
                          delay=GAPS_PAUSE if paused else 0.0, created_by=ctx.job.created_by)
    else:
        _library_changed(ctx.store)
    return {"left": left}


@handler(REFRESH_KIND, lane=LANE_FETCH, lease_seconds=60.0)
def metadata_refresh(ctx, payload):
    pauses, changed = int(payload.get("pauses") or 0), bool(payload.get("changed"))

    def on_book(message, position):
        nonlocal changed
        ctx.progress(message=f"looked up {position} book(s)")
        changed = changed or bool(message.get("changed"))

    end = _run(ctx, {"source": "refresh", "run": payload["run"], "seconds": GAPS_SLICE_SECONDS,
                     "patient": pauses < GAPS_MAX_PAUSES}, on_book)
    left, paused = int(end.get("left") or 0), bool(end.get("paused"))
    if left:
        ctx.check_cancelled()
        # Behind new imports, but ahead of the run over books with gaps: somebody is waiting.
        pauses = 0 if end.get("answered") else pauses + paused      # only pauses that led nowhere count
        ctx.store.enqueue(REFRESH_KIND, dict(payload, pauses=pauses, changed=changed), lane=LANE_FETCH,
                          priority=-5, delay=GAPS_PAUSE if paused or end.get("owed") else 0.0,
                          created_by=ctx.job.created_by)
    elif changed:
        _library_changed(ctx.store)
    return {"left": left}
