# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The worker job behind Settings > Server > "Install calibre" on a pip install
(cwa_calibre_install.py does the work). The Docker image does not load this module."""

import cwa_calibre_install as installer
from cwa_jobs import JobError, LANE_LIGHT
from cwa_worker import handler

KIND = "calibre_install"


# a short lease: the progress shown in Settings is written at each renewal (every 3 s)
@handler(KIND, lane=LANE_LIGHT, lease_seconds=9)
def calibre_install(ctx, payload):
    try:
        version = installer.install(progress=ctx.progress, cancelled=lambda: ctx.cancel_event.is_set() or ctx.lost_event.is_set(),
                                    force=bool((payload or {}).get("force")))
    except installer.InstallError as e:
        raise JobError(str(e), retryable=False)
    except OSError as e:   # network, disk
        raise JobError(f"calibre could not be installed: {e}", retryable=False)
    return {"version": version, "path": installer.install_dir()}
