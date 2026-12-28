# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The device side of QR pairing (progress_syncing.pairing), used by cwasync.koplugin.

Under ``/api/sync/v1/pair``, with no sign-in (the device has nothing to sign in with yet):

* ``POST /start``  ``{device, device_id?}`` gives ``{code, poll_token, approve_url,
  expires_in, interval}``. The device shows ``code`` and a QR code of ``approve_url``.
* ``POST /poll``   ``{poll_token}`` gives 202 while waiting, 200 once with
  ``{username, sync_password, kosync_path, opds_path}``, then 410.

The approving side is ``/api/v1/koreader/pair`` (cps/api/koreader.py), for a signed-in user.
"""

from flask import Blueprint, jsonify, request

from ... import csrf, logger
from .. import pairing
from ..settings import is_koreader_sync_enabled

log = logger.create()

sync_pairing = Blueprint("sync_pairing", __name__, url_prefix="/api/sync/v1/pair")
csrf.exempt(sync_pairing)


def _error(code, message, status):
    return jsonify({"error": {"code": code, "message": message}}), status


def _no_store(resp, status=200):
    resp = jsonify(resp)
    resp.headers["Cache-Control"] = "no-store"
    return resp, status


@sync_pairing.before_request
def _sync_enabled():
    if not is_koreader_sync_enabled():
        return _error("disabled", "KOReader sync is turned off on this server", 403)
    return None


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@sync_pairing.route("/start", methods=["POST"])
def start():
    data = _body()
    device = data.get("device") if isinstance(data.get("device"), str) else ""
    device_id = data.get("device_id") if isinstance(data.get("device_id"), str) else None
    try:
        code, token, expires_in = pairing.start(device, device_id, request.remote_addr)
    except pairing.PairingError as e:
        return _error(e.code, e.message, e.status)
    except Exception as e:  # database trouble: the device shows a plain message
        log.error("Could not start a device pairing: %s", e)
        return _error("database_error", "Pairing could not be started", 500)
    shown = pairing.format_code(code)
    approve_url = request.url_root.rstrip("/") + "/pair?code=" + shown
    return _no_store({"code": shown, "poll_token": token, "approve_url": approve_url,
                      "expires_in": expires_in, "interval": pairing.POLL_INTERVAL}, 201)


@sync_pairing.route("/poll", methods=["POST"])
def poll():
    try:
        state, result = pairing.poll(_body().get("poll_token"))
    except Exception as e:
        log.error("Could not read a device pairing: %s", e)
        return _error("database_error", "Pairing could not be checked", 500)
    if state == "pending":
        return _no_store({"status": "pending"}, 202)
    if state == "gone":
        return _error("gone", "This pairing was refused, has expired or was already used", 410)
    return _no_store({"status": "approved", **result, "kosync_path": "/kosync", "opds_path": "/opds"})
