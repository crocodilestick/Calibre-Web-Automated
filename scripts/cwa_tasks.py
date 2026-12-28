# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Job-worker handlers for the web app's background tasks (``CWA_TASKS=jobs``).

The web app stores conversions, e-mails, thumbnails and the like as
``web_task`` (light lane) and ``web_task_write`` (writer lane) jobs; see
cps/services/task_jobs.py. Each lane keeps one long-lived
``python -m cps.task_runner`` child that has the web app's settings and Calibre
DB loaded, and hands it one task at a time over JSON lines. Starting that child
costs a few seconds once; after that a task starts at once.

Loaded with ``--handlers cwa_ingest_jobs,cwa_tasks``.
"""

import logging
import os
import sys
import threading
from typing import Dict

from cwa_child import ChildDied, JsonChild
from cwa_jobs import JobError, LANE_LIGHT, LANE_WRITER
from cwa_paths import paths

from cwa_worker import handler

log = logging.getLogger("cwa-tasks")

KIND_LIGHT = "web_task"
KIND_WRITER = "web_task_write"
START_TIMEOUT = float(os.environ.get("CWA_TASK_RUNNER_START_TIMEOUT", "180"))
APP_DIR = os.environ.get("CWA_APP_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


RunnerDied = ChildDied


class TaskRunner(JsonChild):
    """One ``cps.task_runner`` child and its JSON-lines pipe."""

    name = "task runner"

    def __init__(self, lane: str):
        super().__init__()
        self.lane = lane

    def command(self):
        custom = os.environ.get("CWA_TASK_RUNNER_CMD")
        if custom:
            return custom.split()
        return [sys.executable, "-m", "cps.task_runner"]

    def start(self) -> None:
        env = dict(os.environ)
        env["CWA_TASKS"] = "jobs"            # sub-tasks it queues go to the job table too
        env.setdefault("CALIBRE_DBPATH", paths.config_dir())
        env["PYTHONPATH"] = APP_DIR + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        self.spawn(self.command(), env=env, cwd=APP_DIR, start_timeout=START_TIMEOUT)
        log.info("task runner for the %s lane started (pid %s)", self.lane, self.proc.pid)


_runners: Dict[str, TaskRunner] = {}
_runners_lock = threading.Lock()


def runner_for(lane: str) -> TaskRunner:
    with _runners_lock:
        runner = _runners.get(lane)
        if runner is None:
            runner = _runners[lane] = TaskRunner(lane)
    if not runner.alive():
        runner.start()
    return runner


def run_task(ctx, payload: dict, lane: str) -> dict:
    name = payload.get("cls", "task")
    try:
        runner = runner_for(lane)
    except RunnerDied as e:
        # nothing ran yet: let the job try again later instead of failing a user's e-mail
        raise JobError(str(e), retryable=True, backoff=30)
    job_id = ctx.job.id
    runner.send({"op": "run", "job": job_id, "spec": payload})
    ctx.progress(0.0, payload.get("message") or name)
    cancel_sent = False
    try:
        while True:
            if not cancel_sent and ctx.cancel_event.is_set():
                runner.send({"op": "cancel", "job": job_id})
                cancel_sent = True
            if ctx.lost_event.is_set():
                # another worker owns the job now; this run's result would be thrown away
                runner.stop()
                raise JobError("lease lost while the task ran", retryable=False)
            msg = runner.read(1.0)
            if msg is None or msg.get("job") not in (None, job_id):
                continue
            op = msg.get("op")
            if op == "progress":
                ctx.progress(msg.get("progress"), msg.get("message") or None)
            elif op == "done":
                result = {"stat": msg.get("stat"), "error": msg.get("error"),
                          "progress": msg.get("progress", 1)}
                if msg.get("stat") == 1:   # STAT_FAIL: show it as a failed job with its error
                    raise JobError(msg.get("error") or f"{name} failed", retryable=False)
                return result
    except RunnerDied as e:
        runner.stop()
        raise JobError(f"{name}: {e}", retryable=False)


@handler(KIND_LIGHT, lane=LANE_LIGHT, lease_seconds=60.0)
def web_task(ctx, payload):
    return run_task(ctx, payload, LANE_LIGHT)


@handler(KIND_WRITER, lane=LANE_WRITER, lease_seconds=60.0)
def web_task_write(ctx, payload):
    return run_task(ctx, payload, LANE_WRITER)
