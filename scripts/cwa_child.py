# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A long-lived child process the job worker talks to in JSON lines.

Used for the web-task runner (cwa_tasks) and the warm ingest runner
(cwa_ingest_jobs). The child writes one JSON object per line on stdout and
reads them on stdin; it runs in its own session so the worker can kill it and
any tool it started as one process group.
"""

import json
import os
import select
import signal
import subprocess
import time
from typing import List, Optional


class ChildDied(Exception):
    pass


class JsonChild:
    name = "child"

    def __init__(self):
        self.proc: Optional[subprocess.Popen] = None
        self._buf = b""

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def spawn(self, cmd: List[str], *, env: dict, cwd: Optional[str], start_timeout: float) -> dict:
        """Start the child and wait for its ``{"op": "ready"}`` line, which it returns."""
        self.stop()
        self.proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, start_new_session=True)
        self._buf = b""
        try:
            msg = self.read(start_timeout)
        except ChildDied as e:
            msg = {"error": str(e)}
        if msg is None or msg.get("op") != "ready":
            detail = (msg or {}).get("error") or f"no ready line within {start_timeout:.0f} s"
            self.stop()
            raise ChildDied(f"{self.name} did not start: {detail}")
        return msg

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        for f in (proc.stdin, proc.stdout):
            try:
                f.close()
            except Exception:
                pass

    def send(self, msg: dict) -> None:
        try:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, AttributeError) as e:
            raise ChildDied(f"{self.name} pipe closed: {e}")

    def read(self, timeout: float) -> Optional[dict]:
        """The next JSON message, or None on timeout. Reads the fd directly with our
        own buffer: select() on a buffered pipe misses lines already buffered."""
        deadline = time.monotonic() + timeout
        fd = self.proc.stdout.fileno()
        while True:
            while b"\n" in self._buf:
                line, self._buf = self._buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    return msg
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            ready, _, _ = select.select([fd], [], [], min(left, 1.0))
            if not ready:
                if self.proc.poll() is not None:
                    raise ChildDied(f"{self.name} exited with {self.proc.returncode}")
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                self.proc.wait(timeout=5)
                raise ChildDied(f"{self.name} exited with {self.proc.returncode}")
            self._buf += chunk
