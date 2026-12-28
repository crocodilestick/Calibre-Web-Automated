# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Worker jobs behind "Follow a web story": download a story, then look for new chapters every day.

One ``web_story`` job handles one story (scripts/cwa_web_stories.py), on a lane of its own because
sites want slow readers: a long story can take hours. The story sites are the FanFicFare
plugin's business (cps/library/story_helper.py). Nothing runs unless an admin installed it.

A new story goes into the ingest folder like an upload. New chapters are added to a copy of the
book's EPUB, which then goes through the ingest folder as a new version of that format, so the
book keeps its id, its metadata, its shelves and everybody's place in it.

    CWA_STORY_CHECK_HOURS=24    how often to look for new chapters
"""

import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time

import cwa_ingest_batch
import cwa_ingest_jobs
import cwa_jobs
import cwa_web_stories as stories
from cwa_child import ChildDied, JsonChild
from cwa_jobs import JobError
from cwa_paths import paths
from cwa_plugin_store import plugin_store
from cwa_worker import handler, service

log = logging.getLogger("cwa-worker.stories")

START_TIMEOUT = 60.0
QUIET_TIMEOUT = 900.0       # a site may ask us to wait minutes between chapters
STORY_TIMEOUT = 24 * 3600.0  # Archive of Our Own can take half a minute a chapter
POLL_SECONDS = 300.0
FINISHED_EVERY = 7          # a story marked complete is checked once in this many turns
IMPORT_PATIENCE = 24 * 3600.0
HELPER = os.path.join(paths.app_dir(), "cps", "library", "story_helper.py")


class StoryError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class StoryHelper(JsonChild):
    name = "story download"


def _every() -> float:
    try:
        return max(1.0, float(os.environ.get("CWA_STORY_CHECK_HOURS") or 24)) * 3600
    except ValueError:
        return 24 * 3600.0


def _fetch(ctx, request: dict, on_story) -> dict:
    """Run the helper to its end. ``on_story`` gets the story's details before any chapter loads."""
    helper = StoryHelper()
    try:
        helper.spawn([plugin_store._calibre_debug() or "calibre-debug", "-e", HELPER, "--", json.dumps(request)],
                     env=paths.calibre_env(), cwd=None, start_timeout=START_TIMEOUT)
        started = heard = time.monotonic()
        while True:
            ctx.check_cancelled()
            message = helper.read(1.0)
            now = time.monotonic()
            if message is None:
                if now - heard > QUIET_TIMEOUT:
                    raise StoryError("unreachable", "The site stopped answering")
                continue
            if now - started > STORY_TIMEOUT:
                raise StoryError("failed", "The download took more than a day")
            heard = now
            if message["op"] == "error":
                raise StoryError(message["code"], message["message"])
            if message["op"] == "story":
                on_story(message)
            elif message["op"] == "progress":
                ctx.progress(message["done"])
            elif message["op"] == "done":
                return message
    except (ChildDied, OSError) as e:
        raise StoryError("failed", f"FanFicFare stopped: {e}")
    finally:
        helper.stop()


def _library_book(story: dict):
    """(the book is still there, path of its EPUB or None)."""
    writer_module = cwa_ingest_batch.writer_module()
    library = paths.library_dir()
    con = sqlite3.connect(f"file:{writer_module.library_db_path(library)}?mode=ro", uri=True, timeout=30)
    try:
        book = con.execute("SELECT path, uuid FROM books WHERE id = ?", (story["book_id"],)).fetchone()
        if book is None or (story["book_uuid"] and story["book_uuid"] != book[1]):
            return False, None
        if not story["book_uuid"]:
            stories.update(story["id"], book_uuid=book[1])
        name = con.execute("SELECT name FROM data WHERE book = ? AND format = 'EPUB'", (story["book_id"],)).fetchone()
    finally:
        con.close()
    path = os.path.join(library, book[0], name[0] + ".epub") if name else None
    return True, path if path and os.path.isfile(path) else None


def _hand_to_ingest(store, epub: str, story: dict, manifest: dict) -> None:
    """Put the file in the ingest folder, its manifest first, as a web upload does."""
    folder = paths.ingest_dir()
    name = re.sub(r"[^\w .,()-]+", "_", story["title"]).strip(" .")[:60] or "story"
    target = os.path.join(folder, f"{name} [{story['id']}-{int(time.time())}].epub")
    partial = target + ".uploading"
    try:
        shutil.copyfile(epub, partial)
        with open(target + ".cwa.json", "w", encoding="utf-8") as fh:
            json.dump(manifest, fh)
        os.replace(partial, target)
    except OSError:  # a full disk, for example
        for leftover in (partial, target + ".cwa.json"):
            try:
                os.remove(leftover)
            except OSError:
                pass
        raise
    store.enqueue_or_merge(cwa_ingest_jobs.INGEST_KIND, {"path": target, "source": "web-story", "ready": True},
                           dedupe_key=f"ingest:{target}", lane=cwa_jobs.LANE_WRITER,
                           max_attempts=cwa_ingest_jobs.BUSY_MAX_ATTEMPTS, created_by="web-stories")


def _details(story: dict, found: dict) -> dict:
    return {"url": found["url"] or story["url"], "title": found["title"], "authors": found["authors"],
            "site": found["site"], "finished": int(found["finished"])}


def _download(ctx, story: dict, work: str) -> dict:
    out = os.path.join(work, "story.epub")
    request = {"zip": plugin_store.plugin_file(stories.PLUGIN), "url": story["url"], "out": out, "epub": None,
               "adult": bool(story["adult"])}

    def on_story(found):
        other = stories.find(found["url"], but=story["id"])
        if other:
            raise StoryError("already_followed", "This story is already being followed")
        story.update(_details(story, found))
        stories.update(story["id"], **_details(story, found))

    done = _fetch(ctx, request, on_story)
    # Told before the file is handed over: ingest may finish before this function does.
    if not stories.update(story["id"], only_in=(stories.WAITING,), state=stories.IMPORTING, chapters=done["chapters"],
                          error=None, error_code=None, checked_at=time.time(), updated_at=time.time(),
                          next_check=time.time() + _every()):
        return {"dropped": "removed or paused while it was downloading"}
    manifest = {"action": "import", "uploaded_by": story["user_id"], "client_ref": story["client_ref"]}
    if story["libraries"] is not None:
        manifest["libraries"] = json.loads(story["libraries"])
    try:
        _hand_to_ingest(ctx.store, out, story, manifest)
    except OSError as e:
        raise StoryError("import", f"The ingest folder can't be written to ({e.strerror})")
    return {"chapters": done["chapters"]}


def _check(ctx, story: dict, work: str) -> dict:
    there, epub = _library_book(story)
    if not there:
        stories.remove(story["id"])
        return {"dropped": "its book was deleted"}
    copy = None
    if epub:   # a copy: ingest or a person may replace the book meanwhile
        copy = shutil.copyfile(epub, os.path.join(work, "have.epub"))
    out = os.path.join(work, "story.epub")
    request = {"zip": plugin_store.plugin_file(stories.PLUGIN), "url": story["url"], "out": out, "epub": copy,
               "adult": bool(story["adult"])}
    done = _fetch(ctx, request, lambda found: story.update(_details(story, found)))
    now = time.time()
    changes = {"finished": story["finished"], "chapters": done["chapters"], "checked_at": now, "error": None,
               "error_code": None, "next_check": now + _every() * (FINISHED_EVERY if story["finished"] else 1)}
    if done["written"]:
        if not _library_book(story)[0] or not stories.get(story["id"]):
            return {"dropped": "removed while it was downloading"}
        try:
            _hand_to_ingest(ctx.store, out, story, {"action": "add_format", "book_id": story["book_id"],
                                                    "original_filename": "story.epub"})
        except OSError as e:
            raise StoryError("import", f"The ingest folder can't be written to ({e.strerror})")
        changes["updated_at"] = now
    stories.update(story["id"], **changes)
    return {"chapters": done["chapters"], "new": done["written"]}


@handler(stories.JOB_KIND, lane=cwa_jobs.LANE_STORY, lease_seconds=60.0)
def web_story(ctx, payload):
    story = stories.get(payload["id"])
    if story is None or story["state"] not in (stories.WAITING, stories.FOLLOWING):
        return {"skipped": "removed or paused"}
    if not plugin_store.is_on(stories.PLUGIN):
        return {"skipped": f"{stories.PLUGIN} is off"}
    first = story["state"] == stories.WAITING
    try:
        with tempfile.TemporaryDirectory(prefix="cwa-story-") as work:
            return (_download if first else _check)(ctx, story, work)
    except StoryError as e:
        # A new story stays FAILED until someone tries again. A followed one is tried again
        # tomorrow, unless the site says it is gone.
        now = time.time()
        state = stories.FAILED if first else stories.PAUSED if e.code == "missing" else stories.FOLLOWING
        stories.update(story["id"], only_in=(stories.WAITING, stories.IMPORTING, stories.FOLLOWING), state=state,
                       error=str(e), error_code=e.code, checked_at=now, next_check=now + _every())
        log.info("story %s: %s", story["id"], e)
        return {"error": e.code}
    except sqlite3.Error as e:
        raise JobError(f"the library is busy: {e}", retryable=True, backoff=60.0)


@service("web-stories")
def scheduler(worker) -> None:
    store = cwa_jobs.JobStore(worker.db_path)
    try:
        while not worker.stop_event.wait(POLL_SECONDS):
            try:
                queue_due(store)
            except Exception as e:  # noqa: BLE001 - try again next time
                log.warning("could not look for stories to check: %s", e)
    finally:
        store.close()


def queue_due(store) -> int:
    if not plugin_store.is_on(stories.PLUGIN):
        return 0
    for story in stories.entries():
        if story["state"] == stories.IMPORTING and time.time() - (story["checked_at"] or 0) > IMPORT_PATIENCE:
            stories.update(story["id"], only_in=(stories.IMPORTING,), state=stories.FAILED, error_code="import",
                           error="The book never came out of the ingest folder")
    due = stories.due()
    for story in due:
        stories.queue(store, story["id"])
    return len(due)
