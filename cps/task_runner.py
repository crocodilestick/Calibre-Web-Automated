# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Runs web-app background tasks for the job worker (``python -m cps.task_runner``).

The job worker (scripts/cwa_tasks.py) keeps one of these per lane and talks to it
in JSON lines: ``{"op": "run", "job": id, "spec": {...}}`` and
``{"op": "cancel", "job": id}`` on stdin; ``ready``, ``progress`` and ``done``
on the protocol pipe. Tasks run exactly as they did in the web process's
WorkerThread: same classes, same module-level config and Calibre DB, no request
or app context. Anything a task prints goes to stderr, never into the protocol.
"""

import json
import os
import sys
import threading
import time
import traceback

_out = None
_out_lock = threading.Lock()


def send(msg: dict) -> None:
    data = (json.dumps(msg, default=str) + "\n").encode()
    with _out_lock:
        _out.write(data)
        _out.flush()


def _take_stdout():
    """Keep the real stdout for the protocol; point fd 1 at stderr for everything else."""
    global _out
    proto_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    _out = os.fdopen(proto_fd, "wb", buffering=0)


def init_runtime():
    """The parts of create_app() that tasks rely on: settings, app.db, config, Calibre DB."""
    from cps import cli_param, config, calibre_db, ub, config_sql
    from cps.calibre_init import init_calibre_db_from_config
    cli_param.init()
    ub.init_db(cli_param.settings_path)
    encrypt_key, error = config_sql.get_encryption_key(os.path.dirname(cli_param.settings_path))
    config_sql.load_configuration(ub.session, encrypt_key)
    config.init_config(ub.session, encrypt_key, cli_param)
    init_calibre_db_from_config(config, cli_param.settings_path)
    calibre_db.init_db()
    # Task modules import cps.helper, which imports them back; the web app loads
    # helper first, and so must we, or importing cps.tasks.convert alone fails.
    import cps.helper  # noqa: F401


class _Facade:
    """Stands in for the WorkerThread a task receives in run(). Sub-tasks it
    queues (a conversion's e-mail) go through WorkerThread.add: to the job table
    when CWA_TASKS=jobs, which the worker sets for us."""

    def add(self, user, task, hidden=False):
        from cps.services.worker import WorkerThread
        WorkerThread.add(user, task, hidden)


class Runner:
    def __init__(self):
        self.current = None          # (job_id, task)
        self.lock = threading.Lock()

    def cancel(self, job_id):
        from cps.services.worker import STAT_WAITING, STAT_CANCELLED, STAT_ENDED
        with self.lock:
            if self.current and self.current[0] == job_id:
                task = self.current[1]
                if task.is_cancellable:
                    task.stat = STAT_CANCELLED if task.stat == STAT_WAITING else STAT_ENDED

    def run(self, job_id, spec):
        from cps.services import task_jobs
        from cps.services.worker import STAT_WAITING
        try:
            task = task_jobs.build(spec)
        except Exception as e:
            send({"op": "done", "job": job_id, "stat": 1, "progress": 1,
                  "error": f"could not rebuild the task: {type(e).__name__}: {e}"})
            return
        with self.lock:
            self.current = (job_id, task)
        stop = threading.Event()

        def report():
            last = None
            while not stop.wait(1.0):
                now = (round(float(task.progress or 0), 3), str(task.message or ""))
                if now != last:
                    send({"op": "progress", "job": job_id, "progress": now[0], "message": now[1]})
                    last = now

        reporter = threading.Thread(target=report, name="progress", daemon=True)
        reporter.start()
        try:
            if task.stat == STAT_WAITING:   # some tasks (Upload) are created finished
                task.start(_Facade())       # start() turns any exception into a failed task
        finally:
            stop.set()
            reporter.join(timeout=2)
            with self.lock:
                self.current = None
        send({"op": "done", "job": job_id, "stat": task.stat, "error": task.error,
              "progress": float(task.progress or 0), "message": str(task.message or "")})


def main():
    _take_stdout()
    sys.argv = [sys.argv[0]]   # cli_param parses argv; the worker passes settings by env
    try:
        init_runtime()
    except Exception as e:
        traceback.print_exc()
        send({"op": "fatal", "error": f"{type(e).__name__}: {e}"})
        return 3
    runner = Runner()
    send({"op": "ready", "pid": os.getpid()})
    work = None
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        op = msg.get("op")
        if op == "run":
            if work is not None and work.is_alive():
                send({"op": "done", "job": msg.get("job"), "stat": 1, "progress": 1,
                      "error": "task runner busy"})
                continue
            work = threading.Thread(target=runner.run, args=(msg["job"], msg["spec"]),
                                    name=f"job-{msg['job']}", daemon=True)
            work.start()
        elif op == "cancel":
            runner.cancel(msg.get("job"))
        elif op == "quit":
            break
    if work is not None:
        work.join(timeout=30)
    return 0


if __name__ == "__main__":
    sys.exit(main())
