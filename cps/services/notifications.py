# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Messages to people's phones: Telegram, ntfy, and any Apprise address for admins.

The server's side is one encrypted JSON object in ``config_notifications_e``::

    {"telegram": {"token", "bot_id", "username"}, "ntfy": {"server", "token"},
     "alerts": [{"id", "url", "events", "digest"}], "address": where people open CWA, for links,
     "texts": {event: {"title", "body"}}}

An account's side is JSON in ``user.notifications``::

    {"ntfy_topic", "telegram": {"chat_id", "name", "bot_id"}, "link": {"token", "expires"},
     "events": {event: on or off}, "digest": {"every", "day", "hour"}}

"events" holds only what somebody switched; the rest follows notification_events.EVENTS.

Accounts never enter an address or a server, only a topic or their own Telegram chat: anything
more would let any account make CWA send requests into the network it runs in.

run_once() compares each request's stage with the last one it dealt with
(cwa_external_downloads.unannounced), so nothing in the import or download code knows about
notifications, and a service that is down can't hold those up. A message is tried once.
Everything else CWA tells about is found by notification_watch, or sent through tell().
"""

import json
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests
from flask_babel import force_locale
from sqlalchemy.orm.attributes import flag_modified

import cwa_external_downloads as downloads

from .. import config, libraries, logger, ub
from . import notification_events as events, notification_watch as watch
from .notification_events import ADMIN, ANSWERS, EVENTS

log = logger.create()

TELEGRAM_API = "https://api.telegram.org"
TELEGRAM_TOKEN_RE = re.compile(r"^[0-9]{5,20}:[A-Za-z0-9_-]{20,100}$")
TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DEFAULT_NTFY_SERVER = "https://ntfy.sh"
LINK_MINUTES = 15
MAX_ALERTS = 10
MAX_URL = 2000
TICK_SECONDS = 10
# A change older than this is history (an upgrade, a server that was off): no message about it.
FRESH = timedelta(hours=1)


class NotifyError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def load():
    try:
        found = json.loads(getattr(config, "config_notifications_e", None) or "{}")
    except ValueError:
        found = {}
    return found if isinstance(found, dict) else {}


def store(settings):
    config.config_notifications_e = json.dumps(settings)
    config.save()


def valid_server(url):
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises on a bad port
    except ValueError:
        return False
    # ntfy can't live under a path, and a user name in the address would end up in logs
    return (parts.scheme in ("http", "https") and bool(parts.hostname) and "@" not in parts.netloc
            and parts.path in ("", "/") and not parts.query and not parts.fragment)


def valid_address(url):
    """An address to put in front of links. Unlike valid_server(), it may have a path."""
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises on a bad port
    except ValueError:
        return False
    return (parts.scheme in ("http", "https") and bool(parts.hostname) and "@" not in parts.netloc
            and not parts.query and not parts.fragment and not re.search(r"\s", url))


def user_settings(user):
    found = user.notifications
    return dict(found) if isinstance(found, dict) else {}


def store_user(user, settings):
    user.notifications = settings
    flag_modified(user, "notifications")
    ub.session.commit()


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def _asset():
    import apprise  # takes a moment to import, so only when something is sent
    return apprise.AppriseAsset(app_id="CWA", app_desc="Calibre-Web Automated", async_mode=False,
                                http_redirects=False)


def _alert_service(url):
    """The Apprise service behind an address, or None when it isn't one."""
    import apprise
    return apprise.Apprise.instantiate(url, asset=_asset(), suppress_exceptions=True)


def alert_label(url):
    """(service name, address with its secrets blanked out), or None for an address nobody can use."""
    service = _alert_service(url)
    if service is None:
        return None
    return str(service.service_name), service.url(privacy=True).split("?")[0]


def _telegram_service(settings, chat_id):
    from apprise.plugins.telegram import NotifyTelegram
    return NotifyTelegram(bot_token=settings["telegram"]["token"], targets=[str(chat_id)], detect_owner=False,
                          asset=_asset())


def _ntfy_service(settings, topic):
    from apprise.plugins.ntfy import NotifyNtfy
    parts = urlsplit(settings["ntfy"]["server"])
    token = settings["ntfy"].get("token")
    return NotifyNtfy(targets=[topic], mode="private", host=parts.hostname, port=parts.port,
                      secure=parts.scheme == "https", include_image=False, asset=_asset(),
                      **({"token": token, "auth": "token"} if token else {}))


def user_services(user, settings=None):
    """{"telegram"|"ntfy": function that builds the service} for the ways this account can be reached."""
    settings = load() if settings is None else settings
    mine = user_settings(user)
    found = {}
    bot, chat = settings.get("telegram"), mine.get("telegram")
    if bot and chat and chat.get("bot_id") == bot["bot_id"]:
        found["telegram"] = lambda: _telegram_service(settings, chat["chat_id"])
    if settings.get("ntfy") and mine.get("ntfy_topic"):
        found["ntfy"] = lambda: _ntfy_service(settings, mine["ntfy_topic"])
    return found


def deliver(build, title, body):
    """Send one message. ``build`` makes the service. True when the service took it."""
    try:
        service = build()
        if service is None:
            return False
        import apprise
        # Through Apprise with the format given, so it escapes a "<" in a title or note where the service
        # reads HTML. Telegram refuses the whole message otherwise.
        sender = apprise.Apprise(asset=_asset())
        sender.add(service)
        return bool(sender.notify(title=title, body=body, body_format=apprise.NotifyFormat.TEXT))
    except Exception as exc:  # noqa: BLE001 - a plugin may raise anything; its text may hold a key
        log.warning("Sending a notification failed: %s", type(exc).__name__)
        return False


# ---------------------------------------------------------------------------
# Telegram: one bot per server, linked to an account by opening t.me/<bot>?start=<token>
# ---------------------------------------------------------------------------

def _telegram(token, method, **params):
    try:
        answer = requests.post("{}/bot{}/{}".format(TELEGRAM_API, token, method), json=params, timeout=(5, 15),
                               allow_redirects=False)
        body = answer.json()
    except (requests.RequestException, ValueError):
        # The exception's own text contains the address, and with it the token.
        raise NotifyError("telegram_unreachable", "CWA could not reach Telegram") from None
    if isinstance(body, dict) and body.get("ok"):
        return body.get("result")
    if answer.status_code in (401, 404):
        raise NotifyError("telegram_token", "Telegram doesn't know this bot token")
    if answer.status_code == 409:
        raise NotifyError("telegram_busy", "Another program is reading this bot's messages. "
                                           "Give CWA a bot of its own")
    raise NotifyError("telegram_refused", "Telegram refused the request")


def connect_bot(token):
    """What to store for a bot token, checked with Telegram."""
    if not TELEGRAM_TOKEN_RE.match(token):
        raise NotifyError("telegram_token", "That doesn't look like a bot token. BotFather shows it when you "
                                            "create the bot")
    me = _telegram(token, "getMe")
    return {"token": token, "bot_id": me["id"], "username": me["username"]}


def start_link(user, settings):
    """A one-time address that links whoever opens it in Telegram to this account."""
    token = secrets.token_urlsafe(24)
    mine = user_settings(user)
    mine["link"] = {"token": token, "expires": int(time.time()) + LINK_MINUTES * 60}
    store_user(user, mine)
    return "https://t.me/{}?start={}".format(settings["telegram"]["username"], token)


def collect_links(settings):
    """Read what people sent the bot and link the accounts whose token is among it. Everybody's,
    not only the caller's: Telegram hands each message out until it is confirmed."""
    bot = settings["telegram"]
    updates = _telegram(bot["token"], "getUpdates", timeout=0, allowed_updates=["message"])
    if not updates:
        return
    sent = {}
    for update in updates:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        words = (message.get("text") or "").split()
        if chat.get("type") == "private" and len(words) == 2 and words[0] == "/start":
            sent[words[1]] = chat
    if sent:
        for user in ub.session.query(ub.User).filter(ub.User.notifications.isnot(None)).all():
            mine = user_settings(user)
            link = mine.get("link")
            if not link or link["token"] not in sent:
                continue
            chat = sent[link["token"]]
            del mine["link"]
            if link["expires"] >= time.time():
                name = "@" + chat["username"] if chat.get("username") else chat.get("first_name") or ""
                mine["telegram"] = {"chat_id": chat["id"], "name": name[:64], "bot_id": bot["bot_id"]}
                log.info("Linked %s to Telegram", user.name)
            store_user(user, mine)
    _telegram(bot["token"], "getUpdates", timeout=0, offset=updates[-1]["update_id"] + 1, limit=1)


# ---------------------------------------------------------------------------
# What to say, and to whom
# ---------------------------------------------------------------------------

def may_hear(user, event):
    """Whether this kind of message is for this account at all. Admins, and for a child's requests
    the adults named for it, answer requests."""
    who = EVENTS[event].who
    return who not in (ADMIN, ANSWERS) or user.role_admin() or (
        who == ANSWERS and bool(libraries.approver_of(user)))


def is_on(chosen, event):
    """Whether ``chosen``, the "events" of an account or an alert, has this one on."""
    switch = EVENTS[event].switch or event
    return bool((chosen or {}).get(switch, EVENTS[switch].default))


def _message(event, values, settings, locale):
    """(title, body) in one language. A "link" is a path; without an address there are no links."""
    values = dict(values)
    address = settings.get("address")
    values["link"] = address + values["link"] if address and values.get("link") else ""
    with force_locale(locale or config.config_default_locale or "en"):
        return events.compose(event, values, settings.get("texts", {}))


def tell(user, event, values, settings=None):
    """Send one person one message, unless they turned that kind off. Returns how many went out.
    ``values`` are the event's fields (EVENTS)."""
    settings = load() if settings is None else settings
    services = user_services(user, settings)
    if not services or not may_hear(user, event) or not is_on(user_settings(user).get("events"), event):
        return 0
    text = _message(event, values, settings, user.locale)
    return sum(deliver(build, *text) for build in services.values())


def _alert(alert, event, values, settings):
    return deliver(lambda: _alert_service(alert["url"]), *_message(event, values, settings, None))


def _reachable():
    return ub.session.query(ub.User).filter(ub.User.notifications.isnot(None)).all()


def tell_admins(event, values, settings):
    """Send the admins, and the alert addresses that take it, one message."""
    sent = sum(tell(user, event, values, settings) for user in _reachable())
    return sent + sum(_alert(alert, event, values, settings) for alert in settings.get("alerts", [])
                      if is_on(alert.get("events"), event))


def _requester_event(before, stage):
    if stage == "active":
        return "approved" if before in ("waiting", "declined") else None
    return stage if stage in ("arrived", "declined", "failed") else None


def announce(row, before, stage, settings):
    """Tell the requester, and the people who answer for it, about one request. Returns how many messages went out."""
    if stage == "failed" and row["started_at"] is None:
        return 0  # refused on the spot: the person who asked is looking at the reason
    requester = ub.session.query(ub.User).filter(ub.User.id == row["user_id"]).first()
    if requester is None:
        return 0
    values = {"title": row["title"], "author": row["authors"], "reason": row["error"], "note": row["note"],
              "person": row["user_name"]}
    sent = 0
    event = _requester_event(before, stage)
    if event:
        link = "/book/{}".format(row["book_id"]) if stage == "arrived" and row["book_id"] else ""
        sent += tell(requester, event, {**values, "link": link}, settings)
    event = {"waiting": "asked", "failed": "request_failed"}.get(stage)
    if event is None or (stage == "waiting" and requester.role_admin()):
        return sent
    for user in _reachable():
        # Whoever may answer the request: admins, and for a child the adults named for it.
        if user.id == requester.id or not (user.role_admin() or requester.id in libraries.approver_of(user)):
            continue
        sent += tell(user, event, {**values, "link": "/admin/review/requests" if user.role_admin() else "/"}, settings)
    for alert in settings.get("alerts", []):
        if is_on(alert.get("events"), event):
            sent += _alert(alert, event, {**values, "link": "/admin/review/requests"}, settings)
    return sent


def _digest_readers(settings):
    """{key: (user or None, timetable)} for everyone a digest of new books can reach."""
    found = {}
    for user in _reachable():
        digest = user_settings(user).get("digest") or watch.NO_DIGEST
        if digest["every"] != "off" and user_services(user, settings):
            found["user {}".format(user.id)] = (user, digest)
    for alert in settings.get("alerts", []):
        digest = alert.get("digest") or watch.NO_DIGEST
        if digest["every"] != "off":
            found["alert {}".format(alert["id"])] = (None, digest)
    return found


def _tell_news(settings, now):
    readers = _digest_readers(settings)
    news, digests = watch.run(readers, now)
    sent = sum(tell_admins(event, values, settings) for event, values in news) if settings else 0
    alerts = {"alert {}".format(a["id"]): a for a in settings.get("alerts", [])}
    for key, values in digests:
        user = readers[key][0]
        if user is None:
            sent += _alert(alerts[key], events.DIGEST, values, settings)
        else:
            text = _message(events.DIGEST, values, settings, user.locale)
            sent += sum(deliver(build, *text) for build in user_services(user, settings).values())
    return sent


def run_once(now=None):
    """Announce every request that moved on since the last call, and the other news. Runs with everything
    turned off too, so that turning notifications on doesn't bring up old news."""
    settings = load()
    oldest = (datetime.now(timezone.utc) - FRESH).strftime("%Y-%m-%dT%H:%M:%SZ")
    sent = 0
    for row, stage in downloads.unannounced():
        if not downloads.claim_announcement(row["id"], row["notified"], stage):
            continue
        if not settings or row["updated_at"] < oldest:
            continue
        try:
            sent += announce(row, row["notified"], stage, settings)
        except Exception as exc:  # noqa: BLE001 - one message must not stop the others
            ub.session.rollback()
            log.warning("Could not notify about request %s: %s", row["id"], type(exc).__name__)
    return sent + _tell_news(settings, now)


_worker = None


def start_worker(app):
    """run_once() every TICK_SECONDS while this process leads the web workers. A thread of its own:
    a service that doesn't answer must not hold up the download poller."""
    global _worker
    if _worker is not None and _worker.is_alive():
        return _worker
    from . import scheduler_leader

    def loop():
        while True:
            time.sleep(TICK_SECONDS)
            if not scheduler_leader.is_leader():
                continue
            try:
                with app.app_context():
                    run_once()
            except Exception as exc:  # noqa: BLE001 - never let a bad tick stop the worker
                log.warning("Looking for something to notify about failed: %s", type(exc).__name__)
            finally:
                ub.session.remove()  # the next tick reads accounts afresh

    _worker = threading.Thread(target=loop, name="cwa-notifications", daemon=True)
    _worker.start()
    return _worker
