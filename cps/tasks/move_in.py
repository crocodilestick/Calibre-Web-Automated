# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from flask_babel import lazy_gettext as N_

from cps import calibre_db, logger, ub
from cps.migration import importer, store
from cps.services.worker import CalibreTask, STAT_CANCELLED, STAT_ENDED

log = logger.create()


class TaskMoveIn(CalibreTask):
    """Moves in what store.py keeps from another book server (Settings > Import)."""

    def __init__(self, user_id):
        super().__init__(N_("Moving in from another book server"))
        self.user_id = user_id

    def _stopped(self):
        return self.stat in (STAT_CANCELLED, STAT_ENDED)

    def _say_how_far(self, share):
        self.progress = min(share, 0.99)

    def run(self, worker_thread):
        with store.only_one(patience=3) as free:   # the page asks how far it is all the time
            if not free:
                self._handleError("The move is running already")
                return
            try:
                self._move()
            finally:
                calibre_db.session.rollback()
                ub.session.remove()

    def _move(self):
        source, state = store.load_source(), store.state()
        if source is None or not state:
            self._handleError("There is nothing to move")
            return
        store.save_state(phase=store.RUNNING, error=None)
        report, ended = importer.run(source, state["folder"], state["people"], self.user_id,
                                     self._say_how_far, self._stopped)
        if ended is None:
            store.save_state(phase=store.DONE, report=report)
            store.forget_source()
            log.info("Moved in from %s: %s", source.app, {k: v for k, v in report.items() if isinstance(v, int)})
            self._handleSuccess()
            return
        if isinstance(ended, importer.Cancelled):
            store.save_state(phase=store.FAILED, report=report, error={"code": "stopped", "message": "Stopped"})
            return
        store.save_state(phase=store.FAILED, report=report,
                         error={"code": getattr(ended, "code", "failed"), "message": str(ended)})
        self._handleError(str(ended))

    @property
    def name(self):
        return N_("Move in")

    def __str__(self):
        return "Move in"

    @property
    def is_cancellable(self):
        return True
