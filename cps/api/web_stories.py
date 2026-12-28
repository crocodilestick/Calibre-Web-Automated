# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Follow a web story: add a story from its link and get new chapters as they appear.

There only while the FanFicFare plugin is installed and on (Settings > Integrations), for people who may
upload books. Everyone sees the stories they added, an administrator all of them.

* GET    /stories               {"items": [...], "worker": is the background worker running}
* POST   /stories               {"url", "library"?, "adult"?}
* POST   /stories/<id>/check    download again or look for new chapters now; {"adult": true} confirms
                                an age check
* POST   /stories/<id>/pause    {"paused": bool}
* DELETE /stories/<id>          stop following; the book stays

The downloads run in the job worker (scripts/cwa_story_jobs.py).
"""

import time
from datetime import datetime, timezone
from functools import wraps
from urllib.parse import urlsplit

from flask import jsonify

import cwa_web_stories as stories

from . import api_v1, api_error
from .admin import _json_body
from .. import config, libraries, logger
from ..cw_login import current_user
from ..library import plugin_store
from ..services import task_jobs
from ..usermanagement import login_required_if_no_ano

log = logger.create()

MAX_URL = 2000


def may_follow(user=None):
    """Upload rights, uploads on, and the plugin installed and on."""
    user = user or current_user
    # A child asks for books; a link would fetch anything without a grown-up's yes.
    return bool(user.role_upload() and not user.limited() and config.config_uploading and plugin_store.is_on(stories.PLUGIN))


def _following(view):
    @wraps(view)
    @login_required_if_no_ano
    def wrapper(*args, **kwargs):
        if not may_follow():
            return api_error("forbidden", "Following web stories is off here, or you are not allowed to upload books", 403)
        return view(*args, **kwargs)
    return wrapper


def _when(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if stamp else None


def _working():
    """{story id: progress from 0 to 1, or None before the first chapter} of what the worker is on."""
    jobs = task_jobs._jobs_module()
    try:
        busy = task_jobs.store().list(kind=stories.JOB_KIND, limit=500,
                                      states=(jobs.QUEUED, jobs.RUNNING, jobs.CANCEL_REQUESTED))
        return {job.payload.get("id"): job.progress for job in busy}
    except Exception as exc:  # noqa: BLE001 - the list is still worth showing
        log.debug("Story jobs can't be read: %s", exc)
        return {}


def _entry(story, working):
    return {"id": story["id"], "url": story["url"], "title": story["title"], "authors": story["authors"],
            "site": story["site"], "chapters": story["chapters"], "finished": bool(story["finished"]),
            "state": story["state"], "busy": story["id"] in working, "progress": working.get(story["id"]),
            "error": story["error"], "error_code": story["error_code"], "book_id": story["book_id"],
            "added_by": story["user_name"], "mine": story["user_id"] == current_user.id,
            "checked_at": _when(story["checked_at"]), "updated_at": _when(story["updated_at"]),
            "next_check": _when(story["next_check"]) if story["state"] == stories.FOLLOWING else None}


def _own(story_id):
    story = stories.get(story_id)
    return story if story and (current_user.role_admin() or story["user_id"] == current_user.id) else None


def _missing():
    return api_error("not_found", "No such story", 404)


def _start(story_id):
    """Queue it now; without a worker the scheduler finds it once one runs."""
    try:
        stories.queue(task_jobs.store(), story_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not queue story %s yet: %s", story_id, exc)


def _answer(story_id, status=200):
    return jsonify(_entry(stories.get(story_id), _working())), status


def _link(value):
    """A pasted link, tidied, or None. Whether the site is known is up to the plugin."""
    url = value.strip() if isinstance(value, str) else ""
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or "." not in host or len(url) > MAX_URL \
            or parts.username or any(c.isspace() or ord(c) < 32 for c in url):
        return None
    return url


@api_v1.route("/stories")
@_following
def stories_list():
    working = _working()
    rows = stories.entries(None if current_user.role_admin() else current_user.id)
    return jsonify({"items": [_entry(s, working) for s in rows], "worker": task_jobs.worker_alive()})


@api_v1.route("/stories", methods=["POST"])
@_following
def stories_add():
    body = _json_body() or {}
    url = _link(body.get("url"))
    if url is None:
        return api_error("invalid_link", "Paste the link to a story, such as https://archiveofourown.org/works/1234", 400)
    library_ids = None
    if body.get("libraries") is not None:
        try:
            library_ids = libraries.checked_targets(current_user, body["libraries"])
        except libraries.NotATarget as exc:
            return api_error("invalid_library", str(exc), 400)
    if stories.find(url):
        return api_error("already_followed", "This story is already being followed", 409)
    story = stories.add(url, user_id=current_user.id, user_name=current_user.name, libraries=library_ids,
                        adult=body.get("adult") is True)
    _start(story["id"])
    return _answer(story["id"], 201)


@api_v1.route("/stories/<int:story_id>/check", methods=["POST"])
@_following
def stories_check(story_id):
    story = _own(story_id)
    if story is None:
        return _missing()
    if story["state"] == stories.IMPORTING:
        return api_error("importing", "The book is on its way into the library", 409)
    changes = {"state": stories.FOLLOWING if story["book_id"] else stories.WAITING, "error": None, "error_code": None,
               "next_check": time.time()}
    if (_json_body() or {}).get("adult") is True:
        changes["adult"] = 1
    stories.update(story_id, **changes)
    _start(story_id)
    return _answer(story_id)


@api_v1.route("/stories/<int:story_id>/pause", methods=["POST"])
@_following
def stories_pause(story_id):
    paused = (_json_body() or {}).get("paused")
    if not isinstance(paused, bool):
        return api_error("invalid_request", "Send \"paused\": true or false", 400)
    if _own(story_id) is None:
        return _missing()
    changes = {"state": stories.PAUSED} if paused else {"state": stories.FOLLOWING, "error": None, "error_code": None}
    if not stories.update(story_id, only_in=(stories.FOLLOWING if paused else stories.PAUSED,), **changes):
        return api_error("not_followed", "Only a story whose book is in the library can be paused", 409)
    return _answer(story_id)


@api_v1.route("/stories/<int:story_id>", methods=["DELETE"])
@_following
def stories_remove(story_id):
    if _own(story_id) is None:
        return _missing()
    stories.remove(story_id)
    return "", 204
