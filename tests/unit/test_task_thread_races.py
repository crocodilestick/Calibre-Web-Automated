# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Background tasks when many requests arrive together.

The first library page after an upgrade asks for every cover at once, and each one queues
its thumbnails. Two of those requests could each start a WorkerThread; sharing the second
one's task list then waited for ever for a file lock the first held. The other tests cover
what an audit of the code around it found."""

import os
import threading
import time
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from cps import fs, helper, ub
from cps.progress_syncing import models
from cps.services import shared_tasks
from cps.services import worker as worker_module
from cps.services.background_scheduler import BackgroundScheduler
from cps.services.worker import CalibreTask, WorkerThread, STAT_CANCELLED, wait_for
from cps.tasks import thumbnail as thumbnail_module

pytestmark = pytest.mark.unit


class TaskNap(CalibreTask):
    name = "Nap"
    is_cancellable = True

    def __init__(self, seconds=0.0):
        super().__init__("")
        self.seconds = seconds

    def run(self, worker_thread):
        time.sleep(self.seconds)
        self._handleSuccess()


def together(count, function):
    """Run function on several threads at the same moment; returns (results, errors)."""
    barrier, results, errors = threading.Barrier(count), [], []

    def run():
        barrier.wait()
        try:
            results.append(function())
        except Exception as e:
            errors.append(e)
    threads = [threading.Thread(target=run) for __ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    return results, errors


@pytest.fixture
def fresh_worker(monkeypatch):
    monkeypatch.setattr(WorkerThread, "_instance", None)


@pytest.fixture
def app_db(monkeypatch, tmp_path):
    path = str(tmp_path / "app.db")
    engine = sa.create_engine("sqlite:///" + path)
    ub.Thumbnail.__table__.create(bind=engine)
    engine.dispose()
    monkeypatch.setattr(ub, "app_DB_path", path)
    return path


def test_requests_at_the_same_time_get_the_same_worker(fresh_worker, monkeypatch):
    create = WorkerThread.__init__

    def slow_create(self):
        time.sleep(0.05)        # long enough for the other requests to look for an instance
        create(self)
    monkeypatch.setattr(WorkerThread, "__init__", slow_create)
    found, errors = together(8, WorkerThread.get_instance)
    assert not errors and len(found) == 8
    assert len({id(worker) for worker in found}) == 1


def test_another_worker_object_does_not_wait_for_the_file_lock(fresh_worker, monkeypatch, tmp_path):
    monkeypatch.setenv("CWA_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("CWA_SERVER_MANAGED", "gunicorn")
    monkeypatch.setenv("CWA_WEB_WORKERS", "3")
    monkeypatch.setattr(shared_tasks, "_publisher", None)
    shared_tasks.changed(SimpleNamespace(own_tasks=[]))
    second = SimpleNamespace(own_tasks=[])
    thread = threading.Thread(target=shared_tasks.changed, args=(second,), daemon=True)
    thread.start()
    thread.join(5)
    assert not thread.is_alive()
    assert shared_tasks._publisher.worker is second


def test_a_cancelled_hidden_task_does_not_end_the_task_thread(fresh_worker):
    worker = WorkerThread.get_instance()
    for __ in range(worker_module.TASK_CLEANUP_TRIGGER + 2):
        WorkerThread.add("alice", TaskNap())
    WorkerThread.add("alice", TaskNap(0.5))
    cancelled, after = TaskNap(), TaskNap()
    WorkerThread.add(None, cancelled, hidden=True)
    worker.end_own_task(cancelled.id)
    WorkerThread.add("alice", after)
    assert wait_for(after, 10)[0], "tasks queued later still run"
    assert worker.is_alive()


def test_waiting_for_a_cancelled_task_ends_at_once(fresh_worker):
    WorkerThread.add("alice", TaskNap(1.0))
    task = TaskNap()
    WorkerThread.add("alice", task)
    WorkerThread.get_instance().end_own_task(task.id)
    started = time.monotonic()
    finished, stat, __ = wait_for(task, 10)
    assert finished and stat == STAT_CANCELLED
    assert time.monotonic() - started < 0.5


def test_tasks_queued_together_get_different_numbers(fresh_worker):
    WorkerThread.add("alice", TaskNap(0.5))
    tasks = [TaskNap() for __ in range(16)]
    waiting = iter(tasks)
    together(16, lambda: WorkerThread.add("alice", next(waiting)))
    numbers = [q.num for q in WorkerThread.get_instance().own_tasks]
    assert len(numbers) == len(set(numbers)) == 17


def test_a_task_that_ends_before_add_returns_leaves_no_pending_mark(monkeypatch):
    pending = {}
    monkeypatch.setattr(helper, "_pending_thumbnail_books", pending)
    monkeypatch.setattr(helper, "TaskGenerateCoverThumbnails", lambda book_id, **__: SimpleNamespace(book_id=book_id))
    monkeypatch.setattr(helper.WorkerThread, "add",
                        classmethod(lambda cls, user, task, hidden=False: pending.pop(task.book_id)))
    helper.add_book_to_thumbnail_cache(5)
    assert pending == {}, "a mark left behind stops this cover from ever being made again"


def test_a_book_is_claimed_once(monkeypatch):
    monkeypatch.setattr(helper, "_pending_thumbnail_books", {})
    claims, __ = together(8, lambda: helper._claim_thumbnails(5))
    assert sorted(claims) == [False] * 7 + [True]


def test_a_task_that_cannot_be_queued_drops_its_claim(monkeypatch):
    monkeypatch.setattr(helper, "_pending_thumbnail_books", {})

    def broken(*args, **kwargs):
        raise RuntimeError("no")
    assert helper._claim_thumbnails(5)
    helper._queue_thumbnails(None, 5, broken)
    assert helper._claim_thumbnails(5)


def test_a_cover_task_cancelled_before_it_starts_lets_the_cover_be_made_later(fresh_worker, monkeypatch):
    monkeypatch.setattr(helper, "_pending_thumbnail_books", {})
    WorkerThread.add("alice", TaskNap(0.5))
    assert helper._claim_thumbnails(5)
    waiting = TaskNap()
    helper._queue_thumbnails(None, 5, lambda: waiting)
    assert not helper._claim_thumbnails(5)
    WorkerThread.get_instance().end_own_task(waiting.id)
    assert helper._claim_thumbnails(5)


def test_cache_folders_are_made_by_several_requests_at_once(monkeypatch, tmp_path):
    for i in range(50):
        monkeypatch.setattr(fs.FileSystem, "_cache_dir", str(tmp_path / str(i)))
        __, errors = together(8, lambda: fs.FileSystem().get_cache_file_dir("abc.epub", "books"))
        assert errors == []


def test_a_new_table_is_made_by_several_requests_at_once(monkeypatch, tmp_path):
    for i in range(20):
        engine = sa.create_engine("sqlite:///" + str(tmp_path / f"{i}.db"))
        monkeypatch.setattr(models, "_reader_annotation_ready", False)
        __, errors = together(4, lambda: models.ensure_reader_annotation_table(engine))
        assert errors == []
        assert "format_cfi" in {c["name"] for c in sa.inspect(engine).get_columns("reader_annotation")}
        engine.dispose()


def test_several_requests_get_one_finished_scheduler(monkeypatch):
    if not BackgroundScheduler():
        pytest.skip("APScheduler is not installed")
    before = BackgroundScheduler.scheduler
    monkeypatch.setattr(BackgroundScheduler, "_instance", None)
    monkeypatch.setattr(BackgroundScheduler, "scheduler", None)
    try:
        found, errors = together(8, lambda: BackgroundScheduler().scheduler)
        assert not errors and None not in found
        assert len({id(scheduler) for scheduler in found}) == 1
        found[0].shutdown(wait=False)
    finally:
        BackgroundScheduler.scheduler = before


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="needs /proc")
def test_a_finished_task_closes_its_app_db_connection(app_db):
    def handles():
        links = (os.path.join("/proc/self/fd", fd) for fd in os.listdir("/proc/self/fd"))
        return sum(1 for link in links if os.path.lexists(link) and os.readlink(link) == app_db)
    for __ in range(5):
        thumbnail_module.TaskClearCoverThumbnailCache(9).start(None)
    assert handles() == 0


def test_a_cover_has_one_row_per_file(app_db, monkeypatch, tmp_path):
    """Two web workers stored a row each for the same files; one of the files is missing."""
    monkeypatch.setattr(fs, "CONFIG_DIR", str(tmp_path))
    session = ub.get_new_session_instance()
    for __ in range(2):
        for resolution in (1, 2, 4):
            for fmt in ("webp", "jpg"):
                session.add(ub.Thumbnail(entity_id=9, resolution=resolution, format=fmt,
                                         type=thumbnail_module.constants.THUMBNAIL_TYPE_COVER))
    session.commit()
    names = sorted({t.filename for t in session.query(ub.Thumbnail)})
    session.remove()
    os.makedirs(tmp_path / "thumbnails")
    for name in names[1:]:
        (tmp_path / "thumbnails" / name).write_bytes(b"x")

    made = []
    monkeypatch.setattr(thumbnail_module.TaskGenerateCoverThumbnails, "generate_book_thumbnail",
                        lambda self, book, thumbnail: made.append(thumbnail.filename))
    task = thumbnail_module.TaskGenerateCoverThumbnails(9)
    resolutions = task.resolutions
    from datetime import datetime
    task.create_book_cover_thumbnails(thumbnail_module.BookCoverSource(id=9, path="", last_modified=datetime(2020, 1, 1)))
    rows = [t.filename for t in task.app_db_session.query(ub.Thumbnail)]
    task.app_db_session.remove()
    assert resolutions == [1, 2, 4]
    assert sorted(rows) == names
    assert made == [names[0]]
