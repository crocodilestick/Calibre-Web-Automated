# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Import > Move from another book server (admin only). See cps/migration.

* GET    /admin/move-in          how far the move is, and what the dump holds
* POST   /admin/move-in          multipart "file": the dump, plain or gzipped
* POST   /admin/move-in/check    {"folder"}: what would be moved with the files in this folder
* POST   /admin/move-in/start    {"folder", "people": {id: {"account": "new"|"skip"|<user id>,
                                 "child": bool}}}
* POST   /admin/move-in/stop     end it early; what is in stays, and it can be started again
* DELETE /admin/move-in          forget the dump, or the report
"""

import gzip
import os
import shutil
import tempfile
import time
import zlib
from datetime import datetime, timezone

from flask import jsonify, request

from . import api_error, api_v1
from .admin import _admin_required, _json_body
from .. import logger
from .. import paths as cwa_paths
from ..cw_login import current_user
from ..migration import SourceError, importer, read, store
from ..services.worker import WorkerThread
from ..tasks.move_in import TaskMoveIn

log = logger.create()

# The folder the wiki has people mount. A mounted originals folder does as well.
DEFAULT_FOLDER = "/cwa-move"


# Another web worker's tasks show up here a moment after they are queued.
SEEN_AFTER_SECONDS = 10


def _busy():
    if store.is_held() or WorkerThread.get_instance().has_active_task_of_type("TaskMoveIn"):
        return True
    state = store.state() or {}
    return state.get("phase") == store.QUEUED and time.time() - state.get("queued_at", 0) < SEEN_AFTER_SECONDS


def _task_id():
    for queued in WorkerThread.get_instance().tasks:
        if type(queued.task).__name__ == "TaskMoveIn" and not queued.task.dead:
            return str(queued.task.id)
    return None


def _progress():
    for queued in WorkerThread.get_instance().tasks:
        if type(queued.task).__name__ == "TaskMoveIn" and not queued.task.dead:
            return round(queued.task.progress or 0, 3)
    return 0


def _payload():
    state = store.state()
    if not state:
        return {"phase": "empty"}
    phase = state["phase"]
    if phase in (store.QUEUED, store.RUNNING) and not _busy():
        # The server was restarted under it. Starting it again goes on where it was.
        state = store.state()
        if state["phase"] in (store.QUEUED, store.RUNNING):
            state = store.save_state(phase=store.FAILED, error={"code": "interrupted", "message": "The server was restarted"})
        phase = state["phase"]
    return {"phase": phase, "app": state["app"], "file": state["file"], "uploaded_at": state["uploaded_at"],
            "holds": state["holds"], "folder": state.get("folder") or _default_folder(),
            "people": importer.people(store.load_source()) if phase in (store.READY, store.FAILED) else [],
            "chosen": state.get("people") or {},
            "accounts": [{"id": u.id, "name": u.name} for u in importer._accounts()],
            "progress": _progress() if phase in (store.QUEUED, store.RUNNING) else None,
            "error": state.get("error"), "report": state.get("report")}


def _default_folder():
    return DEFAULT_FOLDER if os.path.isdir(DEFAULT_FOLDER) else cwa_paths.originals_dir()


def _problem(ex, status=409):
    return api_error(ex.code, str(ex), status)


@api_v1.route("/admin/move-in")
@_admin_required
def move_in():
    return jsonify(_payload())


@api_v1.route("/admin/move-in", methods=["POST"])
@_admin_required
def move_in_upload():
    if _busy():
        return api_error("running", "The move is running", 409)
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        return api_error("invalid_request", "Send the dump as a multipart file named \"file\"", 400)
    # In the config folder: /tmp can be small, and the dump holds passwords.
    with tempfile.TemporaryDirectory(prefix="upload-", dir=store.folder()) as work:
        path = os.path.join(work, "dump")
        uploaded.save(path)
        try:
            source = read(_unpacked(path))
        except SourceError as ex:
            return _problem(ex, 422)
    store.save_source(source)
    left = importer._left_out(source)
    store.save_state(
        phase=store.READY, app=source.app, file=os.path.basename(uploaded.filename),
        uploaded_at=datetime.now(timezone.utc).isoformat(), folder=None, people=None, error=None, report=None,
        holds={"books": len(source.books), "people": len(source.users),
               "shelves": sum(1 for s in source.shelves if s.books) + len(source.magic_shelves),
               "read": sum(1 for s in source.statuses if s.status == "finished"),
               "places": len(source.places), "highlights": len(source.highlights), "reviews": len(source.reviews),
               "bookmarks": len(source.bookmarks), "hours": round(sum(s.seconds for s in source.sessions) / 3600, 1),
               "left_out": left, "left_shelves": importer._left_shelves(source)})
    log.info("Move in: read a dump of %s with %s books and %s accounts", source.app, len(source.books), len(source.users))
    return jsonify(_payload()), 201


def _unpacked(path):
    with open(path, "rb") as f:
        if f.read(2) != b"\x1f\x8b":
            return path
    try:
        with gzip.open(path, "rb") as packed, open(path + ".sql", "wb") as plain:
            shutil.copyfileobj(packed, plain, 1024 * 1024)
    except (EOFError, OSError, zlib.error) as ex:
        raise SourceError("The file can't be unpacked: {}".format(ex), "damaged") from ex
    return path + ".sql"


def _ready():
    """(source, folder, body), or None and the error to answer with."""
    body = _json_body() or {}
    folder = body.get("folder")
    if not isinstance(folder, str) or not os.path.isabs(folder.strip()):
        return None, api_error("invalid_folder", "Enter the full path of a folder, starting with /", 400)
    if _busy():
        return None, api_error("running", "The move is running", 409)
    source = store.load_source()
    if source is None:
        return None, api_error("no_dump", "Add the database file first", 409)
    return (source, os.path.normpath(folder.strip()), body), None


@api_v1.route("/admin/move-in/check", methods=["POST"])
@_admin_required
def move_in_check():
    ready, error = _ready()
    if error:
        return error
    source, folder, __ = ready
    try:
        return jsonify(importer.preview(source, folder))
    except importer.ImportProblem as ex:
        return _problem(ex)


def _choices(source, sent):
    """The accounts as chosen, checked against the ones there are; None when they make no sense."""
    if not isinstance(sent, dict):
        return None
    known = {u.id for u in importer._accounts()}
    choices = {}
    for user in source.users:
        choice = sent.get(user.id)
        if not isinstance(choice, dict):
            return None
        account, child = choice.get("account"), choice.get("child", user.libraries is not None)
        if account not in (importer.NEW, importer.SKIP) and (isinstance(account, bool) or account not in known):
            return None
        if not isinstance(child, bool):
            return None
        choices[user.id] = {"account": account, "child": child}
    return choices


@api_v1.route("/admin/move-in/start", methods=["POST"])
@_admin_required
def move_in_start():
    ready, error = _ready()
    if error:
        return error
    source, folder, body = ready
    choices = _choices(source, body.get("people"))
    if choices is None:
        return api_error("invalid_people", "Say for every account whether it becomes a new one, an existing one or none", 400)
    try:
        importer.check_library()
    except importer.ImportProblem as ex:
        return _problem(ex)
    if not os.path.isdir(folder):
        return api_error("no_folder", "There is no folder {} on this server.".format(folder), 409)
    store.save_state(phase=store.QUEUED, queued_at=time.time(), folder=folder, people=choices, error=None, report=None)
    WorkerThread.add(current_user.name, TaskMoveIn(current_user.id))
    return jsonify(_payload()), 202


@api_v1.route("/admin/move-in/stop", methods=["POST"])
@_admin_required
def move_in_stop():
    task_id = _task_id()
    if task_id is not None:
        WorkerThread.get_instance().end_task(task_id)
    return jsonify(_payload()), 202


@api_v1.route("/admin/move-in", methods=["DELETE"])
@_admin_required
def move_in_forget():
    if _busy():
        return api_error("running", "Stop the move first", 409)
    store.discard()
    return "", 204
