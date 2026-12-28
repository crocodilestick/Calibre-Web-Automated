# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Run by test_oauth_upgrade.py in a process of its own, because the app is a singleton:
starts CWA on the app.db in <folder> as the server does, signs in, and prints what happened
as JSON.   oauth_upgrade_app.py <folder> <identity provider's port>"""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPO = Path(__file__).resolve().parents[2]
SITE = "https://books.example.com"
folder, port = sys.argv[1], int(sys.argv[2])
told_provider = []


class Provider(BaseHTTPRequestHandler):
    """An OpenID Connect provider where "p-1" signs in: the login 4.0.8 made "alice" from."""

    def _answer(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        told_provider.append(form["redirect_uri"][0])
        self._answer({"access_token": "t", "token_type": "Bearer", "expires_in": 3600})

    def do_GET(self):
        self._answer({"sub": "p-1", "preferred_username": "alice", "email": "alice@idp.example"})

    def log_message(self, *args):
        pass


def start_app():
    sys.path[:0] = [str(REPO), str(REPO / "scripts")]
    os.environ.update(CALIBRE_DBPATH=folder, CWA_DB_PATH=folder, CACHE_DIR=os.path.join(folder, "cache"),
                      OAUTHLIB_INSECURE_TRANSPORT="1")  # the provider above has no https
    sys.argv = ["cps.py", "-p", os.path.join(folder, "app.db")]
    import cps
    cps.dependency_check = lambda *a, **k: []
    cps.updater_thread.start = lambda: None
    from cps.main import build_app
    return build_app()


def sign_in(app, start, prefix=""):
    """One sign-in from the button's address on: what the provider was asked, where it ended."""
    client = app.test_client()
    headers = {"X-Script-Name": prefix} if prefix else {}

    def get(url):
        return client.get(url.removeprefix(SITE), base_url=SITE, headers=headers)
    query = parse_qs(urlparse(get(prefix + start).location).query)
    asked = query["redirect_uri"][0]
    if "/generic" not in start:
        return {"asked": asked}
    resp = get(asked + "?code=1&state=" + query["state"][0])
    way = []
    while resp.location and len(way) < 10:
        way.append(resp.location)
        resp = get(resp.location)
    return {"asked": asked, "way": way, "me": (get(prefix + "/api/v1/auth/me").get_json() or {}).get("name")}


def main():
    server = HTTPServer(("127.0.0.1", port), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = start_app()
    from cps import ub
    result = {
        "bookmark": sign_in(app, "/login/generic"),
        "button": sign_in(app, "/login/generic?next=/book/3"),
        "google": sign_in(app, "/login/google"),
        "github": sign_in(app, "/login/github"),
        "told": sorted(set(told_provider)),
        "prefix": sign_in(app, "/login/generic?next=/cwa/book/3", prefix="/cwa"),
    }
    ub.session.rollback()
    result["accounts"] = [[u.id, u.name] for u in ub.session.query(ub.User).order_by(ub.User.id)]
    result["links"] = [[link.provider_user_id, link.user_id] for link in ub.session.query(ub.OAuth)]
    print("RESULT " + json.dumps(result), flush=True)
    os._exit(0)  # the scheduler's threads would keep the process open


if __name__ == "__main__":
    main()
