# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A warm ingest_processor for the job worker (``python scripts/ingest_runner.py``).

Starting ``ingest_processor.py`` for every file cost about half a second of
imports before any work, and 1.5 s more when it loaded the web app. This child
loads them once and imports files one at a time, as told in JSON lines:

    stdin:  {"op": "run", "job": 12, "path": "<ingest folder>/book.pdf"}
    stdout: {"op": "ready", "pid": ...} once, then {"op": "done", "job": 12, "exit": 0,
            "outcome": {"book_id": 5}}

``exit`` is what ``ingest_processor.py <path>`` would have exited with, ``outcome``
is its ``last_outcome``: which book the file became. Everything
the import prints goes to stderr (the worker's log), never into the protocol.
It exits after CWA_INGEST_RUNNER_IDLE seconds without work (default 300) and as
soon as the worker that started it is gone; the worker starts a fresh one on
the next file, and after CWA_INGEST_RUNNER_MAX_JOBS imports (default 200).
"""

import json
import os
import select
import signal
import sys
import threading
import time
import traceback

_out = None


def send(msg: dict) -> None:
    _out.write((json.dumps(msg, default=str) + "\n").encode())
    _out.flush()


def _take_stdout() -> None:
    """Keep the real stdout for the protocol; point fd 1 at stderr for everything else."""
    global _out
    proto_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    _out = os.fdopen(proto_fd, "wb", buffering=0)


def _die_with_parent(parent_pid: int, interval: float = 0.5) -> None:
    """A killed worker must not leave an import running: take our process group
    (any ebook-convert or calibredb we started) down with us. The file stays in
    the ingest folder and the job is retried when its lease runs out."""
    def watch():
        while os.getppid() == parent_pid:
            time.sleep(interval)
        try:
            os.killpg(os.getpgrp(), signal.SIGKILL)
        finally:
            os._exit(1)

    threading.Thread(target=watch, name="die-with-parent", daemon=True).start()


def _idle_seconds() -> float:
    try:
        return max(1.0, float(os.environ.get("CWA_INGEST_RUNNER_IDLE", "300")))
    except ValueError:
        return 300.0


def main() -> int:
    _take_stdout()
    parent = os.getppid()
    _die_with_parent(parent)
    try:
        import ingest_processor
        ingest_processor.initialize_runtime()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        send({"op": "fatal", "error": f"{type(e).__name__}: {e}"})
        return 3
    send({"op": "ready", "pid": os.getpid()})
    idle = _idle_seconds()
    buf = b""
    while True:
        if b"\n" not in buf:
            ready, _, _ = select.select([0], [], [], idle)
            if not ready:
                print("[ingest-runner] idle, exiting", file=sys.stderr, flush=True)
                return 0
            chunk = os.read(0, 65536)
            if not chunk:
                return 0
            buf += chunk
            continue
        line, buf = buf.split(b"\n", 1)
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("op") == "quit":
            return 0
        if msg.get("op") != "run":
            continue
        job, path = msg.get("job"), msg.get("path") or ""
        error = None
        try:
            code = int(ingest_processor.process(path) or 0)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
        except Exception as e:  # noqa: BLE001 - one bad file must not end the runner
            traceback.print_exc()
            code, error = 1, f"{type(e).__name__}: {e}"
        sys.stderr.flush()
        send({"op": "done", "job": job, "exit": code, "error": error,
              "outcome": dict(ingest_processor.last_outcome)})


if __name__ == "__main__":
    sys.exit(main())
