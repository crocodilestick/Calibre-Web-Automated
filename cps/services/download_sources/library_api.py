# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Library API v1: the plain HTTP contract any app can implement to become a CWA download source.

The admin enters the app's Library API base URL (for example
``http://my-app:5000/api/library/v1``). CWA calls these paths relative to it, with the key in
``X-API-Key``:

- ``GET  <base>/info``      {name, version, protocol: 1, kinds, scopes, options, notice}
- ``POST <base>/search``    {query, kind, page, scope, options} -> {items, found, has_more}
- ``POST <base>/requests``  {id, kind, client_ref, requested_by, title, authors, isbn, options}
                            -> {remote_id, duplicate, message}
- ``GET  <base>/requests/<client_ref>`` -> {state, progress, eta_seconds, error, files}

That is the whole contract: the app never calls CWA. It drops finished files into the ingest
folder it shares with CWA and lists their names in ``files`` once the request is delivered;
CWA polls open requests and finds the imported book by those names, else by title and author.
Fields CWA does not know are ignored.
"""

from urllib.parse import quote

from . import KINDS, SCOPES, JsonHttp, SourceError
from .base import DownloadSource

PROTOCOL = 1
OPTION_TYPES = ("bool",)


def _clean_options(raw):
    out = []
    for opt in raw if isinstance(raw, list) else []:
        if not isinstance(opt, dict) or opt.get("type") not in OPTION_TYPES:
            continue
        key, label = opt.get("key"), opt.get("label")
        if not isinstance(key, str) or not key.isidentifier() or not isinstance(label, str) or not label:
            continue
        out.append({"key": key[:64], "label": label[:80], "type": opt["type"],
                    "default": bool(opt.get("default")),
                    "help": opt.get("help")[:200] if isinstance(opt.get("help"), str) else ""})
    return out[:12]


class LibraryApiSource(DownloadSource):
    kind = "library_api"
    label = "Library API app"
    description = ("Any app that implements CWA's Library API v1. Set the app to save finished books "
                   "into CWA's ingest folder.")
    url_hint = "http://my-app:5000/api/library/v1"
    matches_by_title = True
    fields = ("url", "key")

    def __init__(self, settings):
        super().__init__(settings)
        self.http = JsonHttp(settings.get("url"), headers={"X-API-Key": settings.get("key") or ""},
                             label=self.name)
        if not settings.get("key"):
            raise SourceError("not_configured", "{} has no API key".format(self.name))

    def _option_values(self):
        declared = (self.settings.get("info") or {}).get("options") or []
        return {opt["key"]: bool(self.options.get(opt["key"], opt.get("default"))) for opt in declared
                if isinstance(opt, dict) and isinstance(opt.get("key"), str)}

    def test(self):
        data, __ = self.http.call("GET", "/info")
        if data.get("protocol") not in (None, PROTOCOL):
            raise SourceError("bad_response", "This app speaks Library API {}; CWA speaks {}".format(
                data.get("protocol"), PROTOCOL))
        kinds = [k for k in data.get("kinds") or [] if k in KINDS] if isinstance(data.get("kinds"), list) else []
        scopes = [s for s in data.get("scopes") or [] if s in SCOPES] if isinstance(data.get("scopes"), list) else []
        info = {
            "name": data.get("name")[:80] if isinstance(data.get("name"), str) else None,
            "version": data.get("version")[:40] if isinstance(data.get("version"), str) else None,
            "kinds": kinds or ["ebooks"],
            "scopes": scopes or ["both"],
            "options": _clean_options(data.get("options")),
            "notice": data.get("notice")[:300] if isinstance(data.get("notice"), str) else None,
        }
        ready = data.get("ready") is not False
        return {"reachable": True, "key_valid": True, "ready": ready,
                "detail": data.get("detail")[:200] if isinstance(data.get("detail"), str) else None,
                "info": info}

    def search(self, query, kind="ebooks", page=1, scope="both"):
        data, __ = self.http.call("POST", "/search", {
            "query": query, "kind": kind, "page": int(page), "scope": scope, "options": self._option_values()})
        items = data.get("items") if isinstance(data.get("items"), list) else []
        found = data.get("found") if isinstance(data.get("found"), int) else None
        return {"items": items, "found": found, "has_more": bool(data.get("has_more"))}

    def request(self, item, client_ref, requested_by, kind="ebooks"):
        data, __ = self.http.call("POST", "/requests", {
            "id": item["id"], "kind": kind, "client_ref": client_ref, "requested_by": (requested_by or "")[:128],
            "title": item.get("title") or "", "authors": item.get("authors") or [], "isbn": item.get("isbn"),
            "options": self._option_values()})
        remote_id = data.get("remote_id")
        return {"remote_id": str(remote_id)[:128] if remote_id not in (None, "") else None,
                "duplicate": bool(data.get("duplicate")),
                "message": data.get("message")[:200] if isinstance(data.get("message"), str) else None}

    def status(self, client_ref, remote_id):
        try:
            data, __ = self.http.call("GET", "/requests/" + quote(client_ref, safe=""), timeout=self.status_timeout)
        except SourceError as exc:
            if exc.status == 404:
                return None
            raise
        return data
