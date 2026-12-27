# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Decide when CWA answers Kobo reading-services calls locally.

Kobo firmware calls reading services (annotations, notebooks, UserStorage,
checkforchanges) at the root of ``reading_services_host``. CWA points that host
at itself in two situations:

* Fully-local mode (Kobo Store proxying off): the device only has CWA's dummy
  token, so Kobo's cloud would answer 401 and the device would abort the whole
  sync batch. CWA answers these calls with benign empty responses instead.
* Hardcover annotation sync: ``readingservices.py`` intercepts annotation
  changes, syncs them to Hardcover and (with proxying on) forwards everything
  to Kobo's cloud with the device's real token.

The local stub must therefore only apply in fully-local mode, and even there it
must let annotation changes through to the Hardcover sync. Kept free of Flask
and app imports so it can be unit tested on its own.
"""

_EMPTY_LIST = {"data": [], "totalResults": 0}


def local_response_body(path):
    """Benign body for a Kobo reading-services path, or None if it is not one."""
    if path == "/api/v3/content/checkforchanges":
        return []
    if path.startswith("/api/v3/content/") and path.endswith("/annotations"):
        return dict(_EMPTY_LIST)
    if path.startswith("/api/UserStorage/"):
        return {}
    if path.startswith("/api/internal/notebooks"):
        return dict(_EMPTY_LIST)
    return None


def is_annotation_change(path, method):
    return (method or "").upper() == "PATCH" and path.startswith("/api/v3/content/") \
        and path.endswith("/annotations")


def should_answer_locally(path, method, kobo_proxy, annotation_sync):
    """True when the request should get a local empty response before routing.

    :param kobo_proxy: Kobo Store proxying is enabled (the device has a real Kobo token)
    :param annotation_sync: Hardcover annotation sync is enabled and available
    """
    if local_response_body(path) is None:
        return False
    if kobo_proxy:
        # Real Kobo token: readingservices.py proxies to Kobo's cloud (and
        # intercepts annotation changes for Hardcover on the way).
        return False
    if annotation_sync and is_annotation_change(path, method):
        # Let readingservices.handle_annotations sync the change to Hardcover;
        # it answers locally instead of proxying when proxying is off.
        return False
    return True
