#!/usr/bin/env python3
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Stands in for scripts/ingest_runner.py: the same JSON-lines protocol, with
fake_ingest_processor.py doing each "import" in this one process.
FAKE_RUNNER_DIE_ON=<name> exits mid-import for that file name."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fake_ingest_processor  # noqa: E402

out = os.fdopen(os.dup(1), "wb", buffering=0)
os.dup2(2, 1)


def send(msg):
    out.write((json.dumps(msg) + "\n").encode())


send({"op": "ready", "pid": os.getpid()})
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("op") != "run":
        continue
    if os.path.basename(msg["path"]) == os.environ.get("FAKE_RUNNER_DIE_ON"):
        os._exit(9)
    sys.argv = ["fake", msg["path"]]
    send({"op": "done", "job": msg["job"], "exit": fake_ingest_processor.main(), "error": None,
          "outcome": {"book_id": 7}})
