# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""cps.services.lookups: metadata lookups must never stall the gevent server.

The soak harness froze the whole server for as long as one metadata provider hung
(as_completed on the hub thread). These tests pin the replacement's contract.
"""

import threading
import time

import pytest

from cps.services import lookups

pytestmark = pytest.mark.unit


@pytest.fixture
def release():
    event = threading.Event()
    yield event
    event.set()  # let hung test calls finish so they free their in-flight slots


def test_collects_results_failures_and_timeouts(release):
    def boom():
        raise ValueError("provider broke")

    started = time.monotonic()
    out = lookups.run_lookups([("fast", lambda: [1, 2]), ("broken", boom), ("hung", release.wait)],
                              deadline=0.5)
    assert time.monotonic() - started < 2
    assert out.done == {"fast": [1, 2]}
    assert isinstance(out.failed["broken"], ValueError)
    assert out.timed_out == ["hung"]


def test_a_hanging_provider_cannot_take_every_thread(release):
    for _ in range(lookups.MAX_IN_FLIGHT):
        lookups.run_lookups([("stuck", release.wait)], deadline=0.05)
    assert lookups.in_flight("stuck") == lookups.MAX_IN_FLIGHT
    out = lookups.run_lookups([("stuck", release.wait), ("other", lambda: "ok")], deadline=0.5)
    assert out.busy == ["stuck"]
    assert out.done == {"other": "ok"}
    release.set()
    deadline = time.monotonic() + 5
    while lookups.in_flight("stuck") and time.monotonic() < deadline:
        time.sleep(0.01)
    assert lookups.in_flight("stuck") == 0


def test_waiting_inside_a_greenlet_lets_other_requests_run(release):
    gevent = pytest.importorskip("gevent")
    ticks = []

    def other_request():
        end = time.monotonic() + 0.8
        while time.monotonic() < end:
            ticks.append(1)
            gevent.sleep(0.01)

    def metadata_request():
        return lookups.run_lookups([("hung-gevent", release.wait)], deadline=0.8)

    # An event loop an earlier test left idle still has that test's time, and the timeout
    # below would count from then.
    gevent.get_hub().loop.update_now()
    searching = gevent.spawn(metadata_request)
    serving = gevent.spawn(other_request)
    gevent.joinall([searching, serving], timeout=5)
    assert searching.value.timed_out == ["hung-gevent"]
    # Blocking the hub would leave the other greenlet at one tick or none.
    assert len(ticks) > 20


def test_a_full_provider_gets_the_next_free_slot_within_the_deadline():
    gate = threading.Event()
    for _ in range(lookups.MAX_IN_FLIGHT):
        lookups.run_lookups([("slow", gate.wait)], deadline=0.05)
    threading.Timer(0.3, gate.set).start()
    out = lookups.run_lookups([("slow", lambda: "answered")], deadline=5)
    assert out.done == {"slow": "answered"}
    assert out.busy == []


def test_requests_without_a_timeout_get_one_inside_lookups(monkeypatch):
    requests = pytest.importorskip("requests")
    seen = {}

    def fake_send(self, request, **kwargs):
        seen["timeout"] = kwargs.get("timeout")
        raise requests.ConnectionError("stop here")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", fake_send)
    out = lookups.run_lookups([("p", lambda: requests.get("http://127.0.0.1:9/"))], deadline=5)
    assert "p" in out.failed
    assert seen["timeout"] == (10, lookups.DEFAULT_DEADLINE)
    with pytest.raises(requests.ConnectionError):  # outside lookups nothing changes
        requests.get("http://127.0.0.1:9/")
    assert seen["timeout"] is None


def test_names_come_out_as_plain_text():
    """Hardcover sent "Science Fiction Classics &amp; Historical Novels" as a title."""
    from types import SimpleNamespace
    book = SimpleNamespace(title="Classics &amp; Novels", authors=["Simon &amp; Co"], tags=["R&amp;B"], series=None,
                           publisher="Ace", other_titles=[], description="<p>A &amp; B</p>")
    result = lookups.run_lookups([("a", lambda: [book]), ("b", lambda: None)])
    assert (book.title, book.authors, book.tags) == ("Classics & Novels", ["Simon & Co"], ["R&B"])
    assert book.description == "<p>A &amp; B</p>"
    assert result.done == {"a": [book], "b": None}
