# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from . import paths as cwa_paths
import datetime
import os

from . import config, constants, logger
from .services.background_scheduler import BackgroundScheduler, CronTrigger, IntervalTrigger, use_APScheduler, DateTrigger
from .services import scheduler_leader
from .tasks.database import TaskReconnectDatabase, TaskCleanArchivedBooks
from .tasks.clean import TaskClean
from .tasks.thumbnail import TaskGenerateCoverThumbnails, TaskClearCoverThumbnailCache
from .tasks.thumbnail_migration import check_and_migrate_thumbnails
from .services.worker import WorkerThread, STAT_WAITING, STAT_STARTED
from .tasks.metadata_backup import TaskBackupMetadata
from .tasks.auto_hardcover_id import TaskAutoHardcoverID

log = logger.create()


def get_scheduled_tasks(reconnect=True):
    tasks = list()
    # Reconnect Calibre database (metadata.db) based on config.schedule_reconnect
    if reconnect:
        tasks.append([lambda: TaskReconnectDatabase(), 'reconnect', False])

    # Delete temp folder
    tasks.append([lambda: TaskClean(), 'delete temp', True])

    # Generate metadata.opf file for each changed book
    if config.schedule_metadata_backup:
        tasks.append([lambda: TaskBackupMetadata("en"), 'backup metadata', False])

    # Generate all missing book cover thumbnails
    if config.schedule_generate_book_covers:
        tasks.append([lambda: TaskClearCoverThumbnailCache(0), 'delete superfluous book covers', True])
        tasks.append([lambda: TaskGenerateCoverThumbnails(), 'generate book covers', False])

    return tasks


def active_scheduled_tasks():
    """Scheduled tasks in the worker queue that have not finished yet."""
    worker = WorkerThread.get_instance()
    return [task for __, __, __, task, __ in worker.tasks if task.scheduled and task.stat in (STAT_WAITING, STAT_STARTED)]


def run_scheduled_tasks_now(user=None):
    """Queue the enabled scheduled tasks at once, as if their start time had come.

    They are marked as scheduled, so the end of the duration window or a cancel stops them
    like the nightly run. Returns the names of the queued tasks.
    """
    names = []
    for factory, name, hidden in get_scheduled_tasks(config.schedule_reconnect):
        task = factory()
        task.scheduled = True
        WorkerThread.add(user, task, hidden=hidden)
        names.append(name)
    return names


def end_scheduled_tasks():
    """Stop the scheduled tasks that are waiting or running. Returns how many were stopped."""
    # Finished tasks keep their status: ending one would list it as cancelled.
    worker = WorkerThread.get_instance()
    tasks = [task for task in active_scheduled_tasks() if task.is_cancellable]
    for task in tasks:
        worker.end_task(task.id)
    return len(tasks)


def register_scheduled_tasks(reconnect=True):
    # With several web workers only the leader runs timed jobs; another worker that saves
    # the schedule settings hands the re-registration to it (see leader_tick).
    if not scheduler_leader.request_reschedule():
        return
    scheduler = BackgroundScheduler()

    if scheduler:
        # Remove all existing jobs
        scheduler.remove_all_jobs()

        start = config.schedule_start_time
        duration = config.schedule_duration

        # Register scheduled tasks
        timezone_info = datetime.datetime.now(datetime.timezone.utc).astimezone().tzinfo
        scheduler.schedule_tasks(tasks=get_scheduled_tasks(reconnect), trigger=CronTrigger(hour=start,
                                                   timezone=timezone_info))
        end_time = calclulate_end_time(start, duration)
        scheduler.schedule(func=end_scheduled_tasks, trigger=CronTrigger(hour=end_time.hour, minute=end_time.minute,
                                                                         timezone=timezone_info),
                           name="end scheduled task")

        _schedule_cwa_jobs(scheduler, timezone_info)

        # Kick-off tasks, if they should currently be running
        if should_task_be_running(start, duration):
            # Marked as scheduled, so the end of the window stops them too
            scheduler.schedule_tasks_immediately(tasks=get_scheduled_tasks(reconnect), scheduled=True)


# The timed jobs set on the CWA settings pages, and the settings each depends on.
_CWA_JOBS = ('duplicate scan', 'hardcover auto-fetch', 'clean archived book references')
_CWA_JOB_SETTINGS = ('duplicate_scan_enabled', 'duplicate_scan_cron', 'hardcover_auto_fetch_', 'archived_cleanup_')


def _schedule_cwa_jobs(scheduler, timezone_info):
    _schedule_duplicate_scan(scheduler, timezone_info)
    _schedule_hardcover_auto_fetch(scheduler, timezone_info)
    _schedule_archived_book_cleanup(scheduler, timezone_info)


def cwa_settings_saved(before, after):
    """Apply a changed schedule at once. The nightly tasks keep running."""
    if any(before.get(name) != after.get(name) for name in after if name.startswith(_CWA_JOB_SETTINGS)):
        if scheduler_leader.request_reschedule(scheduler_leader.CWA_SCHEDULE):
            _reschedule_cwa_jobs()


# Whether the last registration found a Hardcover token. The token is saved on another page
# than the schedule, so a new one has to register the job.
_hardcover_token_known = False


def _has_hardcover_token():
    return bool(getattr(config, "config_hardcover_token", None) or os.getenv("HARDCOVER_TOKEN"))


def _reschedule_cwa_jobs():
    scheduler = BackgroundScheduler()
    if scheduler:
        for job in scheduler.scheduler.get_jobs():
            if job.name in _CWA_JOBS:
                scheduler.remove_job(job.id)
        _schedule_cwa_jobs(scheduler, datetime.datetime.now(datetime.timezone.utc).astimezone().tzinfo)


def register_startup_tasks():
    scheduler = BackgroundScheduler()

    if scheduler:
        start = config.schedule_start_time
        duration = config.schedule_duration

        # Run thumbnail migration on startup (one-time operation)
        try:
            check_and_migrate_thumbnails()
        except Exception as ex:
            # Don't let migration failures stop the application
            pass

        # Providers that moved to the community repo in 5.0: install the ones this
        # install was using (one-time; needs the network, so off the startup path)
        try:
            import threading
            from .services import community_providers
            threading.Thread(target=community_providers.migrate_moved_builtins,
                             name="moved-providers", daemon=True).start()
        except Exception:
            pass

        # Rehydrate scheduled auto-send jobs from cwa.db (if any)
        try:
            import sys as _sys
            if cwa_paths.scripts_dir() not in _sys.path:
                _sys.path.insert(1, cwa_paths.scripts_dir())
            from cwa_db import CWA_DB
            from .tasks.auto_send import TaskAutoSend
            from .services.worker import WorkerThread
            from datetime import datetime, timezone

            db = CWA_DB()
            delay_minutes = int(db.cwa_settings.get('auto_send_delay_minutes', 0) or 0)
            pending = db.scheduled_get_pending_autosend()
            for row in pending:
                try:
                    # Parse UTC run time, convert to local naive for DateTrigger
                    run_at_utc = datetime.fromisoformat(row['run_at_utc'].replace('Z', '+00:00'))
                    run_at_local = _not_in_past(run_at_utc.astimezone().replace(tzinfo=None))
                    username = row.get('username') or 'System'
                    title = row.get('title') or 'Book'
                    book_id = int(row['book_id']) if row.get('book_id') is not None else None
                    user_id = int(row['user_id']) if row.get('user_id') is not None else None
                    schedule_id = int(row['id'])

                    def _rehydrate_enqueue(uid=user_id, bid=book_id, u=username, t=title, sid=schedule_id):
                        # Mark dispatched and enqueue the task only if state moved from scheduled
                        should_enqueue = False
                        try:
                            should_enqueue = bool(CWA_DB().scheduled_mark_dispatched(int(sid)))
                        except Exception:
                            pass
                        if should_enqueue and bid is not None and uid is not None:
                            WorkerThread.add(u, TaskAutoSend(f"Auto-sending '{t}' to user's eReader(s)", bid, uid, delay_minutes), hidden=False)

                    job = scheduler.schedule(func=_rehydrate_enqueue, trigger=DateTrigger(run_date=run_at_local), name=f"rehydrated auto-send {schedule_id}")
                    try:
                        if job is not None:
                            db.scheduled_update_job_id(schedule_id, str(job.id))
                    except Exception:
                        pass
                except Exception:
                    # Never break startup on rehydration issues
                    pass
        except Exception:
            # If scripts not available or table missing, skip
            pass

        # Rehydrate other scheduled ops (convert_library, epub_fixer)
        try:
            import sys as _sys
            if cwa_paths.scripts_dir() not in _sys.path:
                _sys.path.insert(1, cwa_paths.scripts_dir())
            from cwa_db import CWA_DB
            from datetime import datetime
            # wrappers will trigger internal routes themselves
            from .tasks.ops import TaskConvertLibraryRun, TaskEpubFixerRun

            db = CWA_DB()
            for job_type in ('convert_library', 'epub_fixer'):
                try:
                    rows = db.scheduled_get_pending_by_type(job_type)
                except Exception:
                    rows = []
                for row in rows:
                    try:
                        run_at_utc = datetime.fromisoformat(row['run_at_utc'].replace('Z', '+00:00'))
                        run_at_local = _not_in_past(run_at_utc.astimezone().replace(tzinfo=None))
                        schedule_id = int(row['id'])
                        username = row.get('username') or 'System'

                        def _rehydrate_trigger(sid=schedule_id, jt=job_type, u=username):
                            should_run = False
                            try:
                                should_run = bool(CWA_DB().scheduled_mark_dispatched(int(sid)))
                            except Exception:
                                pass
                            if not should_run:
                                return
                            if jt == 'convert_library':
                                WorkerThread.add(u, TaskConvertLibraryRun(), hidden=False)
                            elif jt == 'epub_fixer':
                                WorkerThread.add(u, TaskEpubFixerRun(), hidden=False)

                        job = scheduler.schedule(func=_rehydrate_trigger, trigger=DateTrigger(run_date=run_at_local), name=f"rehydrated {job_type} {schedule_id}")
                        try:
                            if job is not None:
                                db.scheduled_update_job_id(schedule_id, str(job.id))
                        except Exception:
                            pass
                    except Exception:
                        pass
        except Exception:
            pass

        # Run scheduled tasks immediately for development and testing
        # Ignore tasks that should currently be running, as these will be added when registering scheduled tasks
        if constants.APP_MODE in ['development', 'test'] and not should_task_be_running(start, duration):
            scheduler.schedule_tasks_immediately(tasks=get_scheduled_tasks(False))
        else:
            scheduler.schedule_tasks_immediately(tasks=[[lambda: TaskClean(), 'delete temp', True]])


def start_scheduler_leader(log=None, app=None):
    """Elect the web worker that runs the timed jobs (cps/services/scheduler_leader.py)
    and register them in it. Called once per web worker at app build."""
    def on_elected():
        from . import catch_up_with_saved_settings
        catch_up_with_saved_settings()
        register_scheduled_tasks(config.schedule_reconnect)
        register_startup_tasks()
        if app is not None and not app.testing and constants.APP_MODE != 'test':
            # Download requests from download sources move on with nobody watching.
            from .api.download_sources import start_poller
            start_poller(app)
            from . import libraries
            libraries.start()
            libraries.start_worker(app)
            from .api.upcoming import start_worker
            start_worker(app)
            from .api import series_news
            series_news.start_worker(app)
            from .services import notifications
            notifications.start_worker(app)
            from . import cwa_release
            cwa_release.start_worker()

    def on_tick():
        leader_tick()
        if app is not None and constants.APP_MODE != 'test':
            from .helper import queue_kept_tasks
            with app.app_context():
                queue_kept_tasks()
    return scheduler_leader.start(on_elected, on_tick=on_tick, log=log)


def leader_tick():
    """Runs in the leader every few seconds."""
    from . import catch_up_with_saved_settings, ub
    # The leader's own threads (nightly tasks, notifications, downloads) work without a request
    # that would bring in the settings another worker saved.
    try:
        catch_up_with_saved_settings()
    finally:
        ub.session.remove()
    if scheduler_leader.reschedule_requested():
        # Another worker saved the schedule settings: register again.
        end_scheduled_tasks()
        register_scheduled_tasks(config.schedule_reconnect)
    if scheduler_leader.reschedule_requested(scheduler_leader.CWA_SCHEDULE) \
            or _has_hardcover_token() != _hardcover_token_known:
        _reschedule_cwa_jobs()
    adopt_orphaned_jobs()


def adopt_orphaned_jobs(db=None):
    """Run one-off jobs whose web worker died before their run time. Returns how many
    were queued here."""
    try:
        import sys as _sys
        if cwa_paths.scripts_dir() not in _sys.path:
            _sys.path.insert(1, cwa_paths.scripts_dir())
        from cwa_db import CWA_DB
        db = db or CWA_DB()
        rows = db.scheduled_get_overdue()
    except Exception:
        return 0
    queued = 0
    for row in rows:
        try:
            if not db.scheduled_mark_dispatched(int(row['id'])):
                continue  # another worker ran or cancelled it meanwhile
            username = row.get('username') or 'System'
            job_type = row.get('job_type')
            if job_type == 'auto_send':
                if row.get('book_id') is None or row.get('user_id') is None:
                    continue
                from .tasks.auto_send import TaskAutoSend
                delay_minutes = int(db.cwa_settings.get('auto_send_delay_minutes', 0) or 0)
                title = row.get('title') or 'Book'
                WorkerThread.add(username, TaskAutoSend(f"Auto-sending '{title}' to user's eReader(s)",
                                                        int(row['book_id']), int(row['user_id']), delay_minutes),
                                 hidden=False)
            elif job_type == 'convert_library':
                from .tasks.ops import TaskConvertLibraryRun
                WorkerThread.add(username, TaskConvertLibraryRun(), hidden=False)
            elif job_type == 'epub_fixer':
                from .tasks.ops import TaskEpubFixerRun
                WorkerThread.add(username, TaskEpubFixerRun(), hidden=False)
            else:
                continue
            queued += 1
        except Exception:
            continue
    return queued


def _not_in_past(run_at_local):
    """APScheduler skips a date job that is more than a second late when it is added."""
    soonest = datetime.datetime.now() + datetime.timedelta(seconds=2)
    return run_at_local if run_at_local > soonest else soonest


def should_task_be_running(start, duration):
    now = datetime.datetime.now()
    start_time = datetime.datetime.now().replace(hour=start, minute=0, second=0, microsecond=0)
    end_time = start_time + datetime.timedelta(hours=duration // 60, minutes=duration % 60)
    return start_time < now < end_time


def calclulate_end_time(start, duration):
    start_time = datetime.datetime.now().replace(hour=start, minute=0)
    return start_time + datetime.timedelta(hours=duration // 60, minutes=duration % 60)


def _schedule_duplicate_scan(scheduler, timezone_info):
    """Schedule background duplicate scan based on CWA settings."""
    try:
        import sys as _sys
        if cwa_paths.scripts_dir() not in _sys.path:
            _sys.path.insert(1, cwa_paths.scripts_dir())
        from cwa_db import CWA_DB
        from .tasks.duplicate_scan import TaskDuplicateScan
        from apscheduler.triggers.cron import CronTrigger

        db = CWA_DB()
        enabled = bool(db.cwa_settings.get('duplicate_scan_enabled', 0))
        cron_expr = (db.cwa_settings.get('duplicate_scan_cron') or '').strip()

        if not enabled:
            return

        if cron_expr:
            trigger = CronTrigger.from_crontab(cron_expr, timezone=timezone_info)
        else:
            # manual/after_import handled elsewhere
            return

        scheduler.schedule_task(lambda: TaskDuplicateScan(full_scan=True, trigger_type='scheduled'),
                                user='System', trigger=trigger, name='duplicate scan', hidden=False)
    except Exception:
        # Scheduling is best-effort; never block startup
        pass


def _schedule_hardcover_auto_fetch(scheduler, timezone_info):
    """Schedule background Hardcover auto-fetch based on CWA settings."""
    try:
        import sys as _sys
        if cwa_paths.scripts_dir() not in _sys.path:
            _sys.path.insert(1, cwa_paths.scripts_dir())
        from cwa_db import CWA_DB
        from .tasks.auto_hardcover_id import TaskAutoHardcoverID

        global _hardcover_token_known
        _hardcover_token_known = _has_hardcover_token()
        db = CWA_DB()
        cwa_settings = db.get_cwa_settings()
        
        # Check if enabled and token available
        enabled = bool(cwa_settings.get('hardcover_auto_fetch_enabled', False))

        if not enabled or not _hardcover_token_known:
            return

        schedule_type = cwa_settings.get('hardcover_auto_fetch_schedule', 'weekly')
        schedule_day = cwa_settings.get('hardcover_auto_fetch_schedule_day', 'sunday')
        schedule_hour = int(cwa_settings.get('hardcover_auto_fetch_schedule_hour', 2))
        min_confidence = float(cwa_settings.get('hardcover_auto_fetch_min_confidence', 0.85))
        
        # Create lambda that returns task instance with configured settings
        task_lambda = lambda: TaskAutoHardcoverID(
            min_confidence=min_confidence
        )
        
        # Map day names to APScheduler format
        day_map = {
            'monday': 'mon', 'tuesday': 'tue', 'wednesday': 'wed',
            'thursday': 'thu', 'friday': 'fri', 'saturday': 'sat', 'sunday': 'sun'
        }
        
        # Determine trigger based on schedule type
        trigger = None
        name = "hardcover auto-fetch"
        
        if schedule_type == '15min':
            trigger = IntervalTrigger(minutes=15, timezone=timezone_info)
        elif schedule_type == '30min':
            trigger = IntervalTrigger(minutes=30, timezone=timezone_info)
        elif schedule_type == '1hour':
            trigger = IntervalTrigger(hours=1, timezone=timezone_info)
        elif schedule_type == '2hours':
            trigger = IntervalTrigger(hours=2, timezone=timezone_info)
        elif schedule_type == '4hours':
            trigger = IntervalTrigger(hours=4, timezone=timezone_info)
        elif schedule_type == '6hours':
            trigger = IntervalTrigger(hours=6, timezone=timezone_info)
        elif schedule_type == '12hours':
            trigger = IntervalTrigger(hours=12, timezone=timezone_info)
        elif schedule_type == 'daily':
            trigger = CronTrigger(hour=schedule_hour, minute=0, timezone=timezone_info)
        elif schedule_type == 'weekly':
            day_abbr = day_map.get(schedule_day.lower(), 'sun')
            trigger = CronTrigger(day_of_week=day_abbr, hour=schedule_hour, minute=0, timezone=timezone_info)
        elif schedule_type == 'monthly':
            # For monthly, schedule_day contains day of month (1-28)
            try:
                day_of_month = int(schedule_day) if str(schedule_day).isdigit() else 1
                day_of_month = max(1, min(28, day_of_month))  # Clamp to 1-28
            except (ValueError, TypeError):
                day_of_month = 1
            trigger = CronTrigger(day=day_of_month, hour=schedule_hour, minute=0, timezone=timezone_info)
        
        if trigger:
            scheduler.schedule_task(task_lambda, user='System', trigger=trigger, name=name, hidden=False)
    except Exception as exc:
        # Scheduling is best-effort; never block startup
        log.error("Could not schedule the Hardcover ID lookup: %s", exc)


def _schedule_archived_book_cleanup(scheduler, timezone_info):
    """Schedule cleanup for stale archived_book entries (default 03:00 local)."""
    try:
        import sys as _sys
        if cwa_paths.scripts_dir() not in _sys.path:
            _sys.path.insert(1, cwa_paths.scripts_dir())
        from cwa_db import CWA_DB

        db = CWA_DB()
        cwa_settings = db.get_cwa_settings()

        enabled = bool(cwa_settings.get('archived_cleanup_enabled', True))
        if not enabled:
            return

        schedule_type = (cwa_settings.get('archived_cleanup_schedule') or 'daily').strip().lower()
        schedule_day = (cwa_settings.get('archived_cleanup_schedule_day') or 'sunday')
        schedule_hour = int(cwa_settings.get('archived_cleanup_schedule_hour', 3))

        day_map = {
            'monday': 'mon', 'tuesday': 'tue', 'wednesday': 'wed',
            'thursday': 'thu', 'friday': 'fri', 'saturday': 'sat', 'sunday': 'sun'
        }

        trigger = None
        name = 'clean archived book references'

        if schedule_type == '15min':
            trigger = IntervalTrigger(minutes=15, timezone=timezone_info)
        elif schedule_type == '30min':
            trigger = IntervalTrigger(minutes=30, timezone=timezone_info)
        elif schedule_type == '1hour':
            trigger = IntervalTrigger(hours=1, timezone=timezone_info)
        elif schedule_type == '2hours':
            trigger = IntervalTrigger(hours=2, timezone=timezone_info)
        elif schedule_type == '4hours':
            trigger = IntervalTrigger(hours=4, timezone=timezone_info)
        elif schedule_type == '6hours':
            trigger = IntervalTrigger(hours=6, timezone=timezone_info)
        elif schedule_type == '12hours':
            trigger = IntervalTrigger(hours=12, timezone=timezone_info)
        elif schedule_type == 'daily':
            trigger = CronTrigger(hour=schedule_hour, minute=0, timezone=timezone_info)
        elif schedule_type == 'weekly':
            day_abbr = day_map.get(str(schedule_day).lower(), 'sun')
            trigger = CronTrigger(day_of_week=day_abbr, hour=schedule_hour, minute=0, timezone=timezone_info)
        elif schedule_type == 'monthly':
            try:
                day_of_month = int(schedule_day) if str(schedule_day).isdigit() else 1
                day_of_month = max(1, min(28, day_of_month))
            except (ValueError, TypeError):
                day_of_month = 1
            trigger = CronTrigger(day=day_of_month, hour=schedule_hour, minute=0, timezone=timezone_info)

        if trigger:
            scheduler.schedule_task(lambda: TaskCleanArchivedBooks(), user='System',
                                    trigger=trigger, name=name, hidden=True)
    except Exception:
        # Scheduling is best-effort; never block startup
        pass
