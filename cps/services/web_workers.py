# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""How many web worker processes to run.

CWA_WEB_WORKERS wins when set. Otherwise min(4, usable cores): the cores this process
may run on (CPU affinity), capped by a container CPU limit (cgroup cpu.max, e.g. docker
--cpus). The gunicorn arbiter resolves the number once and exports it, so every worker
and every module that asks agrees on it. Standard library only.
"""

import math
import os

DEFAULT_MAX = 4


def _cgroup_cpu_limit():
    """CPUs allowed by a cgroup v2 / v1 quota, or None when unlimited or unknown."""
    try:
        with open("/sys/fs/cgroup/cpu.max") as fh:
            quota, period = fh.read().split()[:2]
        if quota != "max" and int(period) > 0:
            return int(quota) / int(period)
    except (OSError, ValueError):
        pass
    try:
        with open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us") as fh:
            quota = int(fh.read().strip())
        with open("/sys/fs/cgroup/cpu/cpu.cfs_period_us") as fh:
            period = int(fh.read().strip())
        if quota > 0 and period > 0:
            return quota / period
    except (OSError, ValueError):
        pass
    return None


def usable_cores():
    try:
        cores = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        cores = os.cpu_count() or 1
    limit = _cgroup_cpu_limit()
    if limit is not None:
        cores = min(cores, max(1, math.ceil(limit)))
    return max(1, cores)


def count():
    raw = os.environ.get("CWA_WEB_WORKERS", "").strip()
    if raw:
        try:
            return max(1, int(raw))
        except ValueError:
            pass
    return min(DEFAULT_MAX, usable_cores())


def several():
    """True when this process is one of several gunicorn web workers. The old gevent
    server (CWA_SERVER=gevent) is always a single process."""
    return os.environ.get("CWA_SERVER_MANAGED") == "gunicorn" and count() > 1
