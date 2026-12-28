# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Notifications through Telegram, ntfy and Apprise (cps/services/notifications.py).

Admins, under /admin/notifications: GET, PATCH {telegram_token?, ntfy_server?, ntfy_token?, address?} (""
turns one off), PUT /texts/<event> {title, body}, DELETE /texts/<event> (back to CWA's own), POST /alerts
{url}, PATCH /alerts/<id> {events?, digest?}, DELETE /alerts/<id>, POST /alerts/<id>/test.
Everyone, for themselves, under /auth/me/notifications: GET, PATCH {ntfy_topic?, events?, digest?},
POST /telegram (a link to open), POST /telegram/check (did they open it), DELETE /telegram, POST /test.
events is {event: on or off}, only the ones to change; digest is {every: off, day or week, day: 0 for
Monday, hour}.
Tokens and alert addresses are never sent back.
"""

import secrets

from flask import jsonify, request

from . import api_v1, api_error
from .cwa import admin_only
from .profile import _own_user
from .. import logger
from ..services import notification_events as events, notification_watch as watch, notifications as notify
from ..services.notifications import NotifyError
from ..usermanagement import login_required_if_no_ano

log = logger.create()


def _error(exc):
    return api_error(exc.code, exc.message, 502 if exc.code == "telegram_unreachable" else 400)


def _body(allowed):
    """(data, None), or (None, error response) unless the body is an object of texts under these names."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, api_error("invalid_body", "Expected a JSON object", 400)
    for key, value in data.items():
        if key not in allowed:
            return None, api_error("unknown_field", "Unknown setting: {}".format(key), 400)
        if not isinstance(value, str) or len(value) > notify.MAX_URL:
            return None, api_error("invalid_value", "{} must be text".format(key), 400)
    return {k: v.strip() for k, v in data.items()}, None


def _choice(data, allowed, saved):
    """(what to save, None), or (None, error response), for a body with "events" and "digest"."""
    kept = dict(saved)
    if "events" in data:
        changes = data["events"]
        if not isinstance(changes, dict) or not all(k in allowed and isinstance(v, bool) for k, v in changes.items()):
            return None, api_error("invalid_value", "events must hold on or off for known events", 400)
        kept["events"] = {**(saved.get("events") or {}), **changes}
    if "digest" in data:
        if not watch.valid_digest(data["digest"]):
            return None, api_error("invalid_value", "digest must have every, day and hour", 400)
        kept["digest"] = data["digest"]
    return kept, None


def _chosen(saved, allowed):
    return {"events": {key: notify.is_on(saved.get("events"), key) for key in allowed},
            "digest": saved.get("digest") or watch.NO_DIGEST}


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------

def _admin_payload():
    settings = notify.load()
    alerts = []
    for alert in settings.get("alerts", []):
        service, address = notify.alert_label(alert["url"]) or ("Unknown", "This address no longer works")
        alerts.append({"id": alert["id"], "service": service, "address": address,
                       **_chosen(alert, events.ALERT_SWITCHES)})
    texts = []
    for key, event in events.EVENTS.items():
        own, (title, body) = settings.get("texts", {}).get(key), events.template(key)
        texts.append({"event": key, "fields": event.fields, "own": bool(own), "default": {"title": title, "body": body},
                      "title": own["title"] if own else title, "body": own["body"] if own else body})
    ntfy = settings.get("ntfy")
    return {"telegram_bot": settings["telegram"]["username"] if settings.get("telegram") else None,
            "ntfy_server": ntfy["server"] if ntfy else None, "ntfy_token_set": bool(ntfy and ntfy.get("token")),
            "alerts": alerts, "address": settings.get("address", ""), "texts": texts}


@api_v1.route("/admin/notifications")
@login_required_if_no_ano
@admin_only
def notifications_get_settings():
    return jsonify(_admin_payload())


@api_v1.route("/admin/notifications", methods=["PATCH"])
@login_required_if_no_ano
@admin_only
def notifications_update_settings():
    data, error = _body(("telegram_token", "ntfy_server", "ntfy_token", "address"))
    if error:
        return error
    settings = notify.load()
    if "telegram_token" in data:
        settings.pop("telegram", None)
        if data["telegram_token"]:
            try:
                settings["telegram"] = notify.connect_bot(data["telegram_token"])
            except NotifyError as exc:
                return _error(exc)
    if "ntfy_server" in data:
        server = data["ntfy_server"].rstrip("/")
        before = settings.pop("ntfy", None) or {}
        if server:
            if not notify.valid_server(server):
                return api_error("invalid_value", "The ntfy server is an address like https://ntfy.sh, "
                                                  "without a path", 400)
            settings["ntfy"] = {"server": server}
            # A token belongs to its server; never send it to another one.
            if before.get("token") and before["server"] == server:
                settings["ntfy"]["token"] = before["token"]
    if "ntfy_token" in data:
        if not settings.get("ntfy"):
            if data["ntfy_token"]:
                return api_error("invalid_value", "Fill in the ntfy server first", 400)
        elif data["ntfy_token"]:
            settings["ntfy"]["token"] = data["ntfy_token"]
        else:
            settings["ntfy"].pop("token", None)
    if "address" in data:
        address = data["address"].rstrip("/")
        if address and not notify.valid_address(address):
            return api_error("invalid_value", "The address starts with http:// or https://", 400)
        settings["address"] = address
    notify.store(settings)
    return jsonify(_admin_payload())


@api_v1.route("/admin/notifications/texts/<event>", methods=["PUT", "DELETE"])
@login_required_if_no_ano
@admin_only
def notifications_set_text(event):
    if event not in events.EVENTS:
        return api_error("not_found", "No such message", 404)
    settings = notify.load()
    texts = settings.setdefault("texts", {})
    if request.method == "DELETE":
        texts.pop(event, None)
    else:
        data, error = _body(("title", "body"))
        if error:
            return error
        title, body = data.get("title", ""), data.get("body", "")
        if not title or not body:
            return api_error("invalid_value", "A message needs a title and a text", 400)
        if len(title) > events.MAX_TITLE or len(body) > events.MAX_BODY or "\n" in title:
            return api_error("invalid_value", "That is too long for a message", 400)
        texts[event] = {"title": title, "body": body}
    notify.store(settings)
    return jsonify(_admin_payload())


@api_v1.route("/admin/notifications/alerts", methods=["POST"])
@login_required_if_no_ano
@admin_only
def notifications_add_alert():
    data, error = _body(("url",))
    if error:
        return error
    settings = notify.load()
    alerts = settings.setdefault("alerts", [])
    if len(alerts) >= notify.MAX_ALERTS:
        return api_error("too_many", "At most {} addresses".format(notify.MAX_ALERTS), 400)
    if not data.get("url") or notify.alert_label(data["url"]) is None:
        return api_error("invalid_value", "Apprise doesn't know this kind of address", 400)
    if any(a["url"] == data["url"] for a in alerts):
        return api_error("duplicate", "This address is already on the list", 409)
    alerts.append({"id": secrets.token_hex(4), "url": data["url"]})
    notify.store(settings)
    return jsonify(_admin_payload()), 201


@api_v1.route("/admin/notifications/alerts/<alert_id>", methods=["PATCH"])
@login_required_if_no_ano
@admin_only
def notifications_choose_for_alert(alert_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) - {"events", "digest"}:
        return api_error("invalid_body", "Expected events or digest", 400)
    settings = notify.load()
    for n, alert in enumerate(settings.get("alerts", [])):
        if alert["id"] == alert_id:
            settings["alerts"][n], error = _choice(data, events.ALERT_SWITCHES, alert)
            if error:
                return error
            notify.store(settings)
            return jsonify(_admin_payload())
    return api_error("not_found", "No such address", 404)


@api_v1.route("/admin/notifications/alerts/<alert_id>", methods=["DELETE"])
@login_required_if_no_ano
@admin_only
def notifications_remove_alert(alert_id):
    settings = notify.load()
    kept = [a for a in settings.get("alerts", []) if a["id"] != alert_id]
    if len(kept) == len(settings.get("alerts", [])):
        return api_error("not_found", "No such address", 404)
    settings["alerts"] = kept
    notify.store(settings)
    return jsonify(_admin_payload())


_TEST = ("Test from CWA", "Notifications work.")


@api_v1.route("/admin/notifications/alerts/<alert_id>/test", methods=["POST"])
@login_required_if_no_ano
@admin_only
def notifications_test_alert(alert_id):
    alert = next((a for a in notify.load().get("alerts", []) if a["id"] == alert_id), None)
    if alert is None:
        return api_error("not_found", "No such address", 404)
    ok = notify.deliver(lambda: notify._alert_service(alert["url"]), *_TEST)
    return jsonify({"ok": ok, "message": "Test message sent." if ok else
                    "The service didn't take the message. The log says why."})


# ---------------------------------------------------------------------------
# Your own
# ---------------------------------------------------------------------------

def _my_switches(user):
    return [key for key in events.SWITCHES if notify.may_hear(user, key)]


def _my_payload(user):
    settings = notify.load()
    mine = notify.user_settings(user)
    services = notify.user_services(user, settings)
    telegram, ntfy = settings.get("telegram"), settings.get("ntfy")
    return {"telegram_bot": telegram["username"] if telegram else None,
            "telegram_linked": "telegram" in services,
            "telegram_name": mine["telegram"]["name"] if "telegram" in services else None,
            "ntfy_server": ntfy["server"] if ntfy else None,
            "ntfy_topic": mine.get("ntfy_topic", ""), **_chosen(mine, _my_switches(user))}


@api_v1.route("/auth/me/notifications")
def my_notifications():
    user, error = _own_user()
    return error or jsonify(_my_payload(user))


@api_v1.route("/auth/me/notifications", methods=["PATCH"])
def my_notifications_update():
    user, error = _own_user()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) - {"ntfy_topic", "events", "digest"}:
        return api_error("invalid_body", "Expected ntfy_topic, events or digest", 400)
    mine, error = _choice(data, _my_switches(user), notify.user_settings(user))
    if error:
        return error
    if "ntfy_topic" in data:
        topic = data["ntfy_topic"].strip() if isinstance(data["ntfy_topic"], str) else None
        if topic is None or (topic and not notify.TOPIC_RE.match(topic)):
            return api_error("invalid_value", "A topic is up to 64 letters, digits, - and _", 400)
        mine["ntfy_topic"] = topic
    notify.store_user(user, mine)
    return jsonify(_my_payload(user))


def _no_bot():
    return api_error("telegram_off", "This server has no Telegram bot", 409)


@api_v1.route("/auth/me/notifications/telegram", methods=["POST"])
def my_telegram_link():
    user, error = _own_user()
    if error:
        return error
    settings = notify.load()
    if not settings.get("telegram"):
        return _no_bot()
    resp = jsonify({"url": notify.start_link(user, settings), "minutes": notify.LINK_MINUTES})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@api_v1.route("/auth/me/notifications/telegram/check", methods=["POST"])
def my_telegram_check():
    user, error = _own_user()
    if error:
        return error
    settings = notify.load()
    if not settings.get("telegram"):
        return _no_bot()
    if notify.user_settings(user).get("link"):
        try:
            notify.collect_links(settings)
        except NotifyError as exc:
            return _error(exc)
    return jsonify(_my_payload(user))


@api_v1.route("/auth/me/notifications/telegram", methods=["DELETE"])
def my_telegram_unlink():
    user, error = _own_user()
    if error:
        return error
    mine = notify.user_settings(user)
    mine.pop("telegram", None)
    mine.pop("link", None)
    notify.store_user(user, mine)
    return jsonify(_my_payload(user))


@api_v1.route("/auth/me/notifications/test", methods=["POST"])
def my_notifications_test():
    user, error = _own_user()
    if error:
        return error
    services = notify.user_services(user)
    if not services:
        return api_error("nothing_set_up", "Set up Telegram or ntfy first", 409)
    names = {"telegram": "Telegram", "ntfy": "ntfy"}
    failed = [names[key] for key, build in services.items() if not notify.deliver(build, *_TEST)]
    return jsonify({"ok": not failed, "message": "{} didn't take the message.".format(" and ".join(failed))
                    if failed else "Test message sent to {}.".format(" and ".join(names[k] for k in services))})
