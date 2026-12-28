# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Looks books up online for the job worker (scripts/cwa_metadata_jobs.py).

    python metadata_fetch_runner.py '{"source": "import", "book_ids": [12, 13]}'
    python metadata_fetch_runner.py '{"source": "gaps", "since": 1766440000, "seconds": 120}'
    python metadata_fetch_runner.py '{"source": "refresh", "run": 7, "seconds": 120}'

It runs as a child process because it needs the web app's modules, and never holds the
ingest lock: the lookups take seconds per book. One JSON line per book goes to stdout after
``{"op": "ready"}``, then ``{"op": "done", "left": n}``. The log goes to stderr.

With ``"patient": true`` it stops early (``"paused": true``) once a provider has refused
several calls in a row, so a long run can go on later instead of finishing without it.
A refresh run goes on while the other providers still find books, and stops once
``UNANSWERED_IN_A_ROW`` books got no answer. ``"answered"`` says whether any book did, and
``"owed": true`` that only books are left that a provider owes an answer for.
"""

import json
import os
import sys
import time

import ingest_runner as protocol

UNANSWERED_IN_A_ROW = 3


def main() -> int:
    protocol._take_stdout()
    protocol._die_with_parent(os.getppid())
    job = json.loads(sys.argv[1])
    source, since, covers = job["source"], job.get("since"), set(job.get("covers") or ())
    try:
        import ingest_processor
        if not ingest_processor._ensure_cps():
            raise RuntimeError("the web app's modules did not load")
        from cps import metadata_helper
        from cps.services import metadata_history as history
        from cps.services import metadata_refresh as refresh
        from cwa_db import CWA_DB
        if source == "gaps":
            book_ids = history.books_with_gaps(metadata_helper.enabled_fields(CWA_DB().get_cwa_settings()), since)
        elif source == "refresh":
            asked = refresh.asked_for(job["run"])
            tries = dict(refresh.waiting(job["run"]))
            book_ids = list(tries)
        else:
            tried = history.tried_since(job["book_ids"], since) if since else set()
            book_ids = [i for i in job["book_ids"] if i not in tried]
    except Exception as e:  # noqa: BLE001
        protocol.send({"op": "fatal", "error": f"{type(e).__name__}: {e}"})
        return 3
    protocol.send({"op": "ready", "books": len(book_ids)})
    deadline = time.monotonic() + job["seconds"] if job.get("seconds") else None
    done, paused, changed = 0, False, False
    unanswered, answered, first_try = 0, False, False
    for book_id in book_ids:
        if done and deadline is not None and time.monotonic() > deadline:
            break
        if source == "refresh":
            if refresh.is_stopped(job["run"]):
                break
            result = None
            if refresh.still_there(job["run"], book_id):
                result = metadata_helper.fetch_for_book(book_id, source=source, refresh=asked)
            outcome = refresh.note(job["run"], book_id, result)
            unanswered = unanswered + 1 if outcome == history.NO_ANSWER else 0
            answered = answered or not unanswered
            first_try = first_try or not tries[book_id]
        else:
            result = metadata_helper.fetch_for_book(book_id, source=source, new_cover=book_id in covers)
        if result is None and source == "gaps":
            # an error, or the book is gone: note it, or the run would come back to it forever
            history.record(book_id, history.book_uuid(book_id), "", source, history.NO_ANSWER)
        done += 1
        changed = changed or bool(result and result.applied)
        protocol.send({"op": "book", "id": book_id, "changed": bool(result and result.applied),
                       "cover": bool(result and any(c["field"] == "cover" for c in result.changes)),
                       "retry": bool(result is None or result.retry)})
        if job.get("patient") and metadata_helper.provider_paused() and (
                source != "refresh" or unanswered >= UNANSWERED_IN_A_ROW):
            paused = True
            break
    if changed:     # a library on Google Drive has to get the new metadata.db
        ingest_processor.gdrive_sync_if_enabled()
    left, owed = len(book_ids) - done, False
    if source == "refresh":
        rest = refresh.waiting(job["run"])
        left, owed = len(rest), first_try and bool(rest) and all(tried for _book, tried in rest)
    protocol.send({"op": "done", "left": left, "paused": paused, "owed": owed, "answered": answered})
    return 0


if __name__ == "__main__":
    sys.exit(main())
