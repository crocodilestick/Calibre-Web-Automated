# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Keeps one calibre running while cover_enforcer updates several books.

Starting calibre takes far longer than writing metadata into a book: about 0.5 s for every
ebook-polish and 1 s for every calibredb export. FileUpdater starts
cps/library/file_update_helper.py once and sends it the same work.

Any FileUpdaterError means calibre is gone (it crashed, hung or never started). The caller
then does that book with the command line tools; the next call starts a new helper.
"""

import json
import os
import queue
import subprocess
import threading

HELPER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "cps", "library", "file_update_helper.py")
START_TIMEOUT = 60
OPF_TIMEOUT = 120


class FileUpdaterError(Exception):
    pass


class FileUpdater:
    def __init__(self, calibre_debug, env=None):
        self.command = [calibre_debug, "-e", HELPER]
        self.env = env
        self._proc = None
        self._lines = None

    def _start(self):
        # In our process group, so that whatever stops this script stops calibre too.
        try:
            self._proc = subprocess.Popen(self.command, env=self.env, stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                          text=True, encoding="utf-8", errors="replace")
        except OSError as e:
            raise FileUpdaterError(f"could not start calibre: {e}") from e
        self._lines = queue.Queue()
        threading.Thread(target=self._read, args=(self._proc.stdout, self._lines), daemon=True).start()
        try:
            ready = self._reply(START_TIMEOUT).get("ready")
        except subprocess.TimeoutExpired:
            ready = False
        if not ready:
            self.close()
            raise FileUpdaterError("calibre did not start")

    @staticmethod
    def _read(stream, lines):
        for line in stream:
            lines.put(line)
        lines.put(None)

    def _reply(self, timeout):
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty:
            self.close()
            raise subprocess.TimeoutExpired(self.command, timeout) from None
        try:
            return json.loads(line)
        except (TypeError, ValueError):   # None: calibre exited
            self.close()
            raise FileUpdaterError("calibre stopped") from None

    def _ask(self, request, timeout):
        if self._proc is None:
            self._start()
        try:
            self._proc.stdin.write(json.dumps(request) + "\n")
            self._proc.stdin.flush()
        except OSError as e:
            self.close()
            raise FileUpdaterError(f"calibre stopped: {e}") from e
        return self._reply(timeout)

    def write_opfs(self, library_dir, book_ids, folder):
        """Write folder/<id>.opf for each book the library has. The caller holds the library
        lock. Raises FileUpdaterError when that failed."""
        try:
            answer = self._ask({"op": "opfs", "library": library_dir, "ids": book_ids, "dir": folder},
                               OPF_TIMEOUT)
        except subprocess.TimeoutExpired as e:
            raise FileUpdaterError(f"calibre took over {OPF_TIMEOUT} s to read the library") from e
        if "error" in answer:
            raise FileUpdaterError(answer["error"])

    def polish(self, args, timeout):
        """ebook-polish with these arguments, as subprocess.run would return it. Raises
        subprocess.TimeoutExpired like it, or FileUpdaterError when calibre died."""
        answer = self._ask({"op": "polish", "args": args}, timeout)
        if "error" in answer:
            return subprocess.CompletedProcess(args, 1, "", answer["error"])
        return subprocess.CompletedProcess(args, answer["code"], "", answer["output"])

    def close(self):
        proc, self._proc = self._proc, None
        if proc is None:
            return
        proc.kill()   # it holds nothing open between requests
        proc.wait()
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except OSError:
                pass
