# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Conversions and emails waiting in a web worker that is stopped are queued again."""

import json
import os
import subprocess
import sys

import pytest

from cps import helper  # noqa: F401 - helper first resolves an import cycle
from cps.services import kept_tasks as kept
from cps.services.worker import STAT_CANCELLED, STAT_FAIL, STAT_FINISH_SUCCESS, STAT_STARTED
from cps.tasks.convert import TaskConvert
from cps.tasks.mail import TaskEmail

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(kept.cwa_paths, "config_path", lambda *parts: str(tmp_path.joinpath(*parts)))
    monkeypatch.setattr(kept.generation, "shared_dir", lambda: str(tmp_path))
    monkeypatch.setattr(kept, "_mine", None)
    yield tmp_path
    if kept._mine:
        os.close(kept._mine[2])


@pytest.fixture
def other_worker(tmp_path):
    """A process that keeps two conversions and lives until it is killed."""
    code = f"""
import sys
from cps.services import kept_tasks as kept
kept.cwa_paths.config_path = lambda *parts: "/".join([{str(tmp_path)!r}, *parts])
kept.generation.shared_dir = lambda: {str(tmp_path)!r}
kept.keep("waiting", book_id=1)
kept.keep("running", 1, book_id=2)
kept.started("running")
print("kept", flush=True)
sys.stdin.read()
"""
    process = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    while process.stdout.readline().strip() not in ("kept", ""):
        pass
    yield process
    process.kill()
    process.wait()


def _queue_again(error=None):
    calls = []
    count = kept.queue_again(lambda **conversion: calls.append(conversion) or error)
    return count, sorted(calls, key=lambda c: c["book_id"])


def test_only_the_conversions_of_a_worker_that_is_gone_are_queued_again(other_worker, tmp_path):
    kept.keep("mine", book_id=3)
    assert _queue_again() == (0, [])
    other_worker.kill()
    other_worker.wait()
    assert _queue_again() == (2, [{"starts": 0, "book_id": 1}, {"starts": 2, "book_id": 2}])
    assert _queue_again() == (0, [])
    assert os.listdir(tmp_path / ".cwa_kept_tasks") == ["mine.json"]
    assert len(list(tmp_path.glob(".cwa-kept-tasks-*"))) == 1  # my own


def test_a_conversion_that_stops_the_server_each_time_is_given_up(tmp_path):
    kept.keep("bad", kept.MAX_STARTS, book_id=1)
    note = tmp_path / ".cwa_kept_tasks" / "bad.json"
    note.write_text(json.dumps({**json.loads(note.read_text()), "owner": "gone"}))
    (tmp_path / ".cwa_kept_tasks" / "broken.json").write_text("{")
    assert _queue_again() == (0, [])
    assert not os.listdir(tmp_path / ".cwa_kept_tasks")


@pytest.mark.parametrize("end", [STAT_FINISH_SUCCESS, STAT_FAIL, STAT_CANCELLED])
def test_a_task_is_forgotten_when_it_ends(tmp_path, end):
    task = TaskConvert("/x/book", 1, "", {}, None)
    task.kept = True
    kept.keep(task.id, book_id=1)
    note = tmp_path / ".cwa_kept_tasks" / f"{task.id}.json"
    task.stat = STAT_STARTED
    assert json.loads(note.read_text())["starts"] == 1
    task.stat = end
    assert not note.exists()


def test_a_converter_stopped_with_the_server_is_not_a_failed_conversion(tmp_path):
    # On a shutdown the converter gets the signal as well and ends first.
    task = TaskConvert("/x/book", 1, "", {}, None)
    task.kept = task.stopped = True
    kept.keep(task.id, book_id=1)
    task._handleError("stopped")
    assert (tmp_path / ".cwa_kept_tasks" / f"{task.id}.json").exists()


def test_an_email_is_kept_until_it_is_being_sent(tmp_path, monkeypatch):
    queued, sent = [], []
    monkeypatch.setattr(helper.WorkerThread, "add", lambda user, task: queued.append(task))
    task = TaskEmail("Book", "A/B", "b.epub", {"mail_password": "secret"}, "a@example.com", "", "", id=7)
    helper.queue_book_email("ann", task, "EPUB")
    note = tmp_path / ".cwa_kept_tasks" / f"{task.id}.json"
    assert queued == [task] and "secret" not in note.read_text()

    text = note.read_text()
    task.stat = STAT_STARTED  # may have reached the reader, so it is never sent again
    assert not note.exists()

    note.write_text(json.dumps({**json.loads(text), "owner": "gone"}))
    monkeypatch.setattr(helper, "send_mail", lambda **mail: sent.append(mail))
    monkeypatch.setattr(helper, "config", type("C", (), {"get_book_path": staticmethod(lambda: "/lib")}))
    monkeypatch.setattr(helper, "calibre_db", type("D", (), {"session": type("S", (), {"close": staticmethod(lambda: None)})}))
    assert helper.queue_kept_tasks() == 1
    assert sent == [{"book_id": 7, "book_format": "EPUB", "convert": 0, "ereader_mail": "a@example.com",
                     "user_id": "ann", "subject": "Book", "calibrepath": "/lib"}]
