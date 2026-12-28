# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Serves the web app (frontend/, a static SvelteKit build) at /.

The app talks to /api/v1 only, so these routes need no login: the app shows its own
login page when the API answers 401. Each page's address gets index.html, so client-side
routes (/book/12) survive a reload. Only the addresses in PAGES do: an e-reader or OPDS app
that asks for something CWA doesn't have needs a 404, not a web page.
"""

import base64
import hashlib
import json
import mimetypes
import os
import re
from urllib.parse import quote, urlencode

from flask import Blueprint, g, make_response, request, send_from_directory
from flask.sessions import SecureCookieSessionInterface
from werkzeug.exceptions import HTTPException
from werkzeug.routing import Map, Rule

from . import web_messages
from .constants import BASE_DIR
from .cw_babel import get_locale

spa = Blueprint("spa", __name__)


def is_file_request():
    """Whether the request is for one of the app's own files: the same for everybody, so no session."""
    return request.endpoint in ("spa.build_files", "spa.files", "spa.icons")


class SessionInterface(SecureCookieSessionInterface):
    """Flask's session cookie, left out of the app's own files.

    Every answer renews the cookie and says Vary: Cookie. On a script marked immutable that
    makes the browser's copy useless: its cookie has changed by the next page load, so it
    downloads all of the app's scripts again.
    """

    def save_session(self, app, session, response):
        if not is_file_request():
            super().save_session(app, session, response)


# Some base images' mime.types lack it; Chrome wants this type for the install manifest.
mimetypes.add_type("application/manifest+json", ".webmanifest")

FRONTEND_DIR = os.environ.get("CWA_FRONTEND_DIR") or os.path.join(BASE_DIR, "frontend", "build")

_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S | re.I)
_shell_cache = {}

# The app's pages: every page in frontend/src/routes (tests/api/test_spa.py compares).
PAGES = (
    "/",
    "/admin",
    "/admin/config",
    "/admin/cwa",
    "/admin/domains",
    "/admin/duplicates",
    "/admin/duplicates/settings",
    "/admin/hardcover",
    "/admin/import",
    "/admin/import/backups",
    "/admin/import/conversion",
    "/admin/integrations",
    "/admin/integrations/notifications",
    "/admin/integrations/plugins",
    "/admin/kobo",
    "/admin/libraries",
    "/admin/libraries/<id>",
    "/admin/libraries/folders",
    "/admin/libraries/new",
    "/admin/libraries/merge",
    "/admin/logs",
    "/admin/mail",
    "/admin/maintenance",
    "/admin/metadata",
    "/admin/metadata/repair",
    "/admin/review",
    "/admin/review/duplicates",
    "/admin/review/hardcover",
    "/admin/review/kids",
    "/admin/review/requests",
    "/admin/server",
    "/admin/sign-in",
    "/admin/sign-in/registration",
    "/admin/sign-in/security",
    "/admin/stats",
    "/admin/support",
    "/admin/tasks",
    "/admin/updates",
    "/admin/users",
    "/admin/users/<id>",
    "/admin/view",
    "/book/<id>",
    "/book/<id>/edit",
    "/browse/<kind>",
    "/browse/<kind>/<id>",
    "/forgot",
    "/lists/<kind>",
    "/login",
    "/magic-shelves",
    "/magic-shelves/<id>",
    "/magic-shelves/new",
    "/metadata",
    "/metadata/fetches",
    "/metadata/<field>",
    "/metadata/<field>/rules",
    "/metadata/<field>/history",
    "/pair",
    "/read/<id>",
    "/reading",
    "/recap",
    "/register",
    "/remote",
    "/search",
    "/search/sources",
    "/settings",
    "/settings/koreader",
    "/settings/koreader/apps",
    "/settings/koreader/devices",
    "/settings/koreader/manual",
    "/setup",
    "/shelves",
    "/shelves/<id>",
    "/stories",
    "/table",
    "/tasks",
    "/upcoming",
    "/upload",
    "/verify/<token>",
    "/wiki",
    "/wiki/<path:slug>",
)
_PAGES = Map([Rule(page) for page in PAGES], strict_slashes=False).bind("")

# frontend/static, at the root like the pages.
FILES = ("app-icon.svg", "favicon.svg", "generic_cover.svg", "manifest.webmanifest")

# What the build puts the path prefix in front of: its files, and the address it runs at.
_OWN_FILES = re.compile(r"""(["'])/(?=(?:_app|icons)/|i18n\.js["']|(?:%s)["'])""" % "|".join(map(re.escape, FILES)))
_BASE = re.compile(r"""\bbase:\s*""(?!")""")
# X-Script-Name comes from the request, so only a plain path may reach the page.
_PREFIX = re.compile(r"(/[A-Za-z0-9._~-]+)+")


def _script_root():
    root = request.script_root.rstrip("/")
    return root if _PREFIX.fullmatch(root) else ""


def shell(path, root=""):
    """(html, CSP script hashes) of the built shell, for the path prefix a proxy serves CWA under.

    The app runs under a script-src without 'unsafe-inline': the EPUB reader shows
    book content in same-origin iframes, and a script inside a book must not run.
    Cached per file modification time, so a rebuild is picked up.
    """
    mtime = os.path.getmtime(path)
    cached = _shell_cache.get(path)
    if not cached or cached[0] != mtime:
        with open(path, encoding="utf-8") as f:
            cached = (mtime, f.read())
        _shell_cache[path] = cached
    html = cached[1]
    if root:
        html = _OWN_FILES.sub(lambda m: m.group(1) + root + "/", html)
        html = _BASE.sub(lambda m: "base: " + json.dumps(root), html)
    hashes = ["'sha256-{}'".format(base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode())
              for body in _INLINE_SCRIPT.findall(html)]
    return html, hashes


def is_page(path):
    """Whether path (without a proxy's prefix or a query) is a page of the app."""
    try:
        _PAGES.match(path)
    except HTTPException:
        return False
    return "//" not in path


def address(path="", external=False, **query):
    """The address of an app page: address("book/3/edit"), address("search", q="dune").
    A list repeats its name: address(tag=["a", "b"])."""
    url = (request.url_root.rstrip("/") if external else request.script_root) + "/" + quote(path, safe="/:")
    return url + "?" + urlencode(query, doseq=True) if query else url


def _index():
    path = os.path.join(FRONTEND_DIR, "index.html")
    if not os.path.isfile(path):
        return ("The new web app is not built. Run `npm ci && npm run build` in frontend/.", 404,
                {"Content-Type": "text/plain; charset=utf-8"})
    html, g.spa_script_hashes = shell(path, _script_root())
    response = make_response(html)
    response.mimetype = "text/html"
    # The shell names the current asset hashes; always revalidate it.
    response.headers["Cache-Control"] = "no-cache"
    response.vary.add("X-Script-Name")
    response.add_etag()
    return response.make_conditional(request)


@spa.route("/i18n.js")
def translations():
    """The reader's language for the app: loaded before the app's own scripts, so every
    text is translated from the start. English needs no messages."""
    locale = str(get_locale() or "en")
    body = "window.__cwa_i18n={};document.documentElement.lang={};".format(
        web_messages.payload(locale), json.dumps(locale.replace("_", "-")))
    response = make_response(body)
    response.mimetype = "text/javascript"
    response.headers["Cache-Control"] = "private, no-cache"
    response.vary.update(("Cookie", "Accept-Language"))
    response.add_etag()
    return response.make_conditional(request)


def serve(**_page):
    return _index()


for _page in PAGES:
    spa.add_url_rule(_page, "serve", serve, strict_slashes=False)


def files(name):
    return send_from_directory(FRONTEND_DIR, name, max_age=0)


for _name in FILES:
    spa.add_url_rule("/" + _name, "files", files, defaults={"name": _name})


@spa.route("/icons/<path:name>")
def icons(name):
    return files("icons/" + name)


@spa.route("/_app/<path:name>")
def build_files(name):
    """The app's scripts and styles. A stale tab asking for those of an older build gets a
    404, which lets SvelteKit reload."""
    # Vite fingerprints everything under immutable, so it can be cached forever.
    if not name.startswith("immutable/"):
        return files("_app/" + name)
    response = send_from_directory(FRONTEND_DIR, "_app/" + name, max_age=31536000)
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response
