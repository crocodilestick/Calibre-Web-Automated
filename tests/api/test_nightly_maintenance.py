# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The nightly metadata backup, its default, and tasks started inside the window."""

import os
import shutil

import pytest

pytestmark = pytest.mark.unit


@pytest.fixture
def dirty_books(api_app):
    """Three flagged books with folders. Yields {id: folder}."""
    from cps import calibre_db, config, db
    with api_app.test_request_context():
        session = calibre_db.session
        session.query(db.Metadata_Dirtied).delete()
        folders = {b.id: os.path.join(config.get_book_path(), b.path)
                   for b in session.query(db.Books).filter(db.Books.id.in_([1, 2, 3]))}
        made = [f for f in folders.values() if not os.path.isdir(f)]
        for book_id, folder in folders.items():
            os.makedirs(folder, exist_ok=True)
            calibre_db.set_metadata_dirty(book_id)
        session.commit()
        yield folders
        session.rollback()
        session.query(db.Metadata_Dirtied).delete()
        session.commit()
    for folder in folders.values():
        if folder in made:
            shutil.rmtree(folder, ignore_errors=True)
        elif os.path.exists(os.path.join(folder, "metadata.opf")):
            os.remove(os.path.join(folder, "metadata.opf"))


def _flagged():
    from cps import calibre_db, db
    calibre_db.session.rollback()
    return sorted(row[0] for row in calibre_db.session.query(db.Metadata_Dirtied.book))


def _written(folders):
    return sorted(i for i, f in folders.items() if os.path.isfile(os.path.join(f, "metadata.opf")))


def test_backup_writes_every_flagged_book(dirty_books):
    from cps.services.worker import STAT_FINISH_SUCCESS
    from cps.tasks.metadata_backup import TaskBackupMetadata
    task = TaskBackupMetadata("en")
    task.start(None)
    assert task.stat == STAT_FINISH_SUCCESS, task.error
    assert _written(dirty_books) == [1, 2, 3] and _flagged() == []


def test_a_restore_first_writes_the_files_books_never_had(dirty_books):
    from cps import calibre_db, db
    from cps.tasks.metadata_backup import TaskBackupMetadata
    calibre_db.session.query(db.Metadata_Dirtied).delete()
    calibre_db.session.commit()
    task = TaskBackupMetadata("en")
    task.flag_books_without_backup()
    task.backup_metadata()
    assert _written(dirty_books) == [1, 2, 3] and _flagged() == []


def test_a_missing_folder_does_not_stop_the_rest(dirty_books):
    from cps.services.worker import STAT_FAIL
    from cps.tasks.metadata_backup import TaskBackupMetadata
    shutil.rmtree(dirty_books[1])
    task = TaskBackupMetadata("en")
    task.start(None)
    assert task.stat == STAT_FAIL and "1 of 3 books" in task.error
    assert _written(dirty_books) == [2, 3]
    assert _flagged() == [1]  # tried again on the next run


def test_backup_stops_when_the_window_ends(dirty_books, monkeypatch):
    from cps.services.worker import STAT_ENDED
    from cps.tasks.metadata_backup import TaskBackupMetadata
    task = TaskBackupMetadata("en")
    write = task.open_metadata

    def window_ends(book, custom_columns):
        write(book, custom_columns)
        task.stat = STAT_ENDED
    monkeypatch.setattr(task, "open_metadata", window_ends)
    task.start(None)
    assert task.stat == STAT_ENDED
    assert len(_written(dirty_books)) == 1 and len(_flagged()) == 2


def test_backup_is_switched_on_once_for_older_installs():
    from cryptography.fernet import Fernet
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from cps import config_sql
    engine = create_engine("sqlite://")
    session = sessionmaker(bind=engine)()
    key = Fernet.generate_key()

    def value():
        return session.execute(text("SELECT schedule_metadata_backup FROM settings")).scalar()

    config_sql.load_configuration(session, key)
    assert value() == 1  # new install
    # An install from before 5.0: no marker column, backup off
    session.execute(text("ALTER TABLE settings DROP COLUMN schedule_metadata_backup_v5"))
    session.execute(text("UPDATE settings SET schedule_metadata_backup = 0"))
    session.commit()
    config_sql.load_configuration(session, key)
    assert value() == 1
    session.execute(text("UPDATE settings SET schedule_metadata_backup = 0"))
    session.commit()
    config_sql.load_configuration(session, key)
    assert value() == 0  # switched off by the admin: stays off


def test_tasks_started_inside_the_window_end_with_it(monkeypatch):
    from cps.services import background_scheduler
    added = []

    class Task:
        scheduled = False

    monkeypatch.setattr(background_scheduler.WorkerThread, "add", lambda user, task, hidden=False: added.append(task))
    scheduler = background_scheduler.BackgroundScheduler()
    monkeypatch.setattr(scheduler, "schedule", lambda func, trigger, name=None: func())
    scheduler.schedule_tasks_immediately([[Task, "a", False]], scheduled=True)
    scheduler.schedule_tasks_immediately([[Task, "b", False]])
    assert [t.scheduled for t in added] == [True, False]
