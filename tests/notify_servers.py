# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""One local HTTP server that plays both an ntfy server and Telegram's bot API."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

BOT_TOKEN = "123456789:" + "a" * 35


class FakeServices:
    def __init__(self):
        self.ntfy = []  # (topic, title, message, authorization)
        self.telegram = []  # (chat id, text)
        self.updates = []
        self.fail = None  # answer every message with this status
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                try:
                    body = json.loads(raw or "{}")
                except ValueError:
                    body = {k: v[0] for k, v in parse_qs(raw).items()}
                status, answer = fake.answer(self.path, body, self.headers)
                data = json.dumps(answer).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", fake.url + "/elsewhere")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:{}".format(self.server.server_port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, path, body, headers):
        if path.startswith("/bot"):
            token, method = path[4:].split("/", 1)
            if token != BOT_TOKEN:
                return 401, {"ok": False, "description": "Unauthorized"}
            if method == "getMe":
                return 200, {"ok": True, "result": {"id": 123456789, "username": "cwa_test_bot"}}
            if method == "getUpdates":
                if body.get("offset"):
                    self.updates = [u for u in self.updates if u["update_id"] >= body["offset"]]
                return 200, {"ok": True, "result": self.updates}
            if self.fail:
                return self.fail, {"ok": False}
            self.telegram.append((str(body["chat_id"]), body["text"]))
            return 200, {"ok": True, "result": {}}
        if self.fail:
            return self.fail, {}
        self.ntfy.append((body.get("topic") or path.strip("/"), body.get("title"), body.get("message"),
                          headers.get("Authorization")))
        return 200, {}

    def press_start(self, token, chat_id=77, chat_type="private"):
        self.updates.append({"update_id": 1000 + len(self.updates), "message": {
            "text": "/start " + token, "chat": {"id": chat_id, "type": chat_type, "username": "reader_tg"}}})

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def start(monkeypatch):
    """A FakeServices that CWA and Apprise use instead of api.telegram.org."""
    from apprise.plugins.telegram import NotifyTelegram
    from cps.services import notifications
    fake = FakeServices()
    monkeypatch.setattr(notifications, "TELEGRAM_API", fake.url)
    monkeypatch.setattr(NotifyTelegram, "notify_url", fake.url + "/bot")
    monkeypatch.setattr(NotifyTelegram, "request_rate_per_sec", 0)
    return fake


def reset():
    """No notification settings, for the server or anyone, and no requests."""
    import cwa_external_downloads as downloads
    from cps import config, ub
    ub.session.rollback()
    for user in ub.session.query(ub.User).all():
        user.notifications = None
    ub.session.commit()
    config.config_notifications_e = None
    config.save()
    from cps.services import notification_watch
    Path(notification_watch._file()).unlink(missing_ok=True)
    with downloads._connect() as con:
        con.execute("DELETE FROM cwa_external_downloads")
