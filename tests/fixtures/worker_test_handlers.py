# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Job handlers used only by the worker tests (loaded with --handlers)."""

import os
import time

from cwa_jobs import JobError, LANE_WRITER
from cwa_worker import handler


@handler("test_touch", lane=LANE_WRITER)
def touch(ctx, payload):
    with open(payload["path"], "a") as f:
        f.write(f"{ctx.job.id}\n")
    return {"written": payload["path"]}


@handler("test_sleep", lane=LANE_WRITER, lease_seconds=1.5)
def sleep(ctx, payload):
    end = time.monotonic() + float(payload.get("seconds", 1))
    if payload.get("started"):
        open(payload["started"], "w").close()
    while time.monotonic() < end:
        ctx.check_cancelled()
        ctx.progress((1 - (end - time.monotonic()) / float(payload.get("seconds", 1))), "sleeping")
        time.sleep(0.05)
    if payload.get("done"):
        with open(payload["done"], "a") as f:
            f.write("done\n")
    return {"slept": payload.get("seconds", 1)}


@handler("test_sleep_long_lease", lane=LANE_WRITER, lease_seconds=60)
def sleep_long_lease(ctx, payload):
    # renews its lease only every 20 s: a cancel must not wait for that
    return sleep(ctx, payload)


@handler("test_spawn", lane=LANE_WRITER, lease_seconds=1.5)
def spawn(ctx, payload):
    # A shell that starts a grandchild and waits on it: killing only the shell
    # would leave the grandchild running.
    script = f'sleep 60 & echo $! > "{payload["pidfile"]}"; wait'
    ctx.run(["sh", "-c", script], timeout=payload.get("timeout"))
    return {}


@handler("test_flaky", lane=LANE_WRITER)
def flaky(ctx, payload):
    raise JobError("try later", retryable=True, backoff=0)


@handler("test_boom", lane=LANE_WRITER)
def boom(ctx, payload):
    raise ValueError("handler bug")


@handler("test_batch", lane=LANE_WRITER, lease_seconds=1.5)
def batch(ctx, payload):
    """Claims more test_batch jobs. Per payload: ``fail`` fails that job,
    ``stop`` leaves the rest unfinished, ``boom`` raises after claiming,
    ``sleep`` waits (lease renewal), ``limit`` caps the claim."""
    import time as _time
    extra = ctx.claim_more(payload.get("limit", 10))
    if payload.get("sleep"):
        _time.sleep(payload["sleep"])
    if payload.get("boom"):
        raise RuntimeError("batch handler bug")
    handled = []
    for job in extra:
        if job.payload.get("stop"):
            break
        if job.payload.get("fail"):
            ctx.fail_extra(job.id, "bad item")
        else:
            ctx.complete_extra(job.id, {"batched_with": ctx.job.id})
        handled.append(job.id)
    return {"lead": True, "handled": handled}
