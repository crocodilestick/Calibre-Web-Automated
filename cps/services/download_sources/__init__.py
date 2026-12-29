# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Download sources: other apps a user runs that can fetch a book and hand it to CWA's ingest.

Each source is one admin-configured instance of an adapter kind (see ``KIND_CLASSES``).
CWA's server makes every call with the source's credentials; browsers never see them.

Settings live in two config columns: ``config_download_sources`` holds a JSON list of
sources without secrets, ``config_download_sources_secrets_e`` an encrypted JSON object
``{source id: {"key": ...}}``.
"""

import ipaddress
import json
import re
import secrets
import socket
from urllib.parse import urlsplit

import requests

from ... import logger

log = logger.create()

TIMEOUT = (5, 30)  # connect, read
MAX_ANSWER_BYTES = 5 * 1024 * 1024
KINDS = ("ebooks", "audiobooks")
SCOPES = ("both", "title", "author")
ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class SourceError(Exception):
    """A failed call to a download source. ``code`` is the source's own code, or one of ours:
    not_configured, unreachable, bad_response, auth, refused."""

    def __init__(self, code, message, status=None):
        super().__init__(message)
        self.code = code or "error"
        self.message = message
        self.status = status


# ---------------------------------------------------------------------------
# Addresses
# ---------------------------------------------------------------------------

def valid_base_url(url):
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url.strip())
    except ValueError:  # http://[::1
        return False
    return (parts.scheme in ("http", "https") and bool(parts.hostname) and not parts.username
            and not parts.query and not parts.fragment)


# Podman's address for the machine it runs on (host.containers.internal, since 5.3). It is
# link-local, but no metadata address, and a source on the same machine is reached through it.
_PODMAN_HOST = ipaddress.ip_address("169.254.1.2")


def _blocked_address(host):
    """True for link-local and cloud metadata addresses. Private LAN ranges stay allowed:
    download sources normally run on the same network as CWA."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):  # UnicodeError: "http://a..b"
        return False  # the request itself will fail and say so
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if ip == _PODMAN_HOST:
            continue
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return True
    return False


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

class JsonHttp:
    """JSON over HTTP to one source: key header, no redirects, timeouts, size cap.

    Answers may be plain JSON objects or wrapped as ``{success, data | error, code}``;
    either way the caller gets the inner object.
    """

    def __init__(self, base_url, headers=None, timeout=TIMEOUT, session=None, label="The download source"):
        if not base_url:
            raise SourceError("not_configured", "{} has no address".format(label))
        if not valid_base_url(base_url):
            raise SourceError("not_configured", "The address must start with http:// or https://")
        self.base_url = base_url.strip().rstrip("/")
        self.headers = dict(headers or {})
        self.headers.setdefault("Accept", "application/json")
        self.timeout = timeout
        self.http = session or requests
        self.label = label

    def call(self, method, path, body=None, params=None, ok_statuses=(200, 201, 202), timeout=None):
        url = self.base_url + path
        host = urlsplit(url).hostname
        if _blocked_address(host):
            raise SourceError("not_configured", "CWA doesn't call link-local or metadata addresses")
        try:
            resp = self.http.request(method, url, json=body, params=params, timeout=timeout or self.timeout,
                                     allow_redirects=False, headers=self.headers)
        except (requests.RequestException, UnicodeError) as exc:
            log.warning("Download source %s %s failed: %s", method, path, exc)
            raise SourceError("unreachable", "Could not reach {} at {}".format(self.label.lower(), self.base_url))
        content = getattr(resp, "content", None)
        if isinstance(content, (bytes, bytearray)) and len(content) > MAX_ANSWER_BYTES:
            raise SourceError("bad_response", "{} sent a larger answer than CWA reads".format(self.label))
        try:
            payload = resp.json()
        except ValueError:
            payload = None
        status = resp.status_code
        if not isinstance(payload, dict):
            raise SourceError("bad_response", "{} sent an unexpected answer (HTTP {})".format(self.label, status),
                              status)
        failed = status not in ok_statuses or payload.get("success") is False
        if failed:
            err = payload.get("error")
            code = payload.get("code")
            if isinstance(err, dict):
                code, err = err.get("code") or code, err.get("message")
            if status in (401, 403) and not code:
                code = "auth"
            message = err or payload.get("message") or "{} refused the request".format(self.label)
            raise SourceError(code or "refused", str(message), status)
        data = payload.get("data") if "success" in payload else payload
        return data if isinstance(data, dict) else {}, status


# ---------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------

def _kind_classes():
    from .library_api import LibraryApiSource
    from .shelfmark import ShelfmarkSource
    return {cls.kind: cls for cls in (ShelfmarkSource, LibraryApiSource)}


def kinds():
    """The adapter kinds an admin can add: [{kind, label, description, fields, url_hint}]."""
    return [{"kind": cls.kind, "label": cls.label, "description": cls.description, "fields": list(cls.fields),
             "url_hint": cls.url_hint}
            for cls in _kind_classes().values()]


def matches_by_title(kind):
    """Whether this kind delivers files without an import manifest, so CWA finds the book by title."""
    cls = _kind_classes().get(kind)
    return bool(cls and cls.matches_by_title)


def picks_files(kind):
    """Whether a person can choose between the files this kind has for a book."""
    cls = _kind_classes().get(kind)
    return bool(cls and cls.has_releases)


def build(source, secret=None, overrides=None):
    """An adapter for a stored source (dict). ``overrides`` may set unsaved url/key for a test."""
    cls = _kind_classes().get(source.get("kind"))
    if cls is None:
        raise SourceError("not_configured", "Unknown kind of download source: {}".format(source.get("kind")))
    merged = dict(source)
    merged["key"] = (secret or {}).get("key") or ""
    for name, value in (overrides or {}).items():
        if value:
            merged[name] = value
    return cls(merged)


# ---------------------------------------------------------------------------
# Stored settings
# ---------------------------------------------------------------------------

def load_sources(config):
    raw = getattr(config, "config_download_sources", None) or "[]"
    try:
        sources = json.loads(raw)
    except ValueError:
        log.error("config_download_sources is not valid JSON; ignoring it")
        return []
    return [s for s in sources if isinstance(s, dict) and s.get("id")] if isinstance(sources, list) else []


def load_secrets(config):
    raw = getattr(config, "config_download_sources_secrets_e", None) or "{}"
    try:
        found = json.loads(raw)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def store(config, sources, secrets_by_id):
    """Write both columns and save. Secrets of sources that no longer exist are dropped."""
    ids = {s["id"] for s in sources}
    config.config_download_sources = json.dumps(sources)
    config.config_download_sources_secrets_e = json.dumps({k: v for k, v in secrets_by_id.items() if k in ids})
    config.save()


def new_source_id(sources):
    taken = {s["id"] for s in sources}
    while True:
        candidate = secrets.token_hex(4)
        if candidate not in taken:
            return candidate


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------

_SPACE_RE = re.compile(r"\s+")
_TAG_RE = re.compile(r"<[^>]+>")
_TONES = ("accent", "muted", "warning")


def plain_text(text, limit=600):
    text = _SPACE_RE.sub(" ", _TAG_RE.sub(" ", text or "")).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _str(value, limit=500):
    return value[:limit] if isinstance(value, str) else None


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def unique(rows, key=lambda row: row):
    """The rows without repeats. The web app draws lists by these keys, and a repeated one breaks the page."""
    return list({key(row): row for row in reversed(rows)}.values())[::-1]


def clean_item(row):
    """One search result in the shape the web app shows; None when it has no usable id."""
    if not isinstance(row, dict):
        return None
    item_id = row.get("id")
    item_id = str(item_id) if isinstance(item_id, (str, int)) and not isinstance(item_id, bool) else None
    if not item_id or not ID_RE.match(item_id):
        return None
    authors = [a[:200] for a in row.get("authors") or [] if isinstance(a, str) and a] \
        if isinstance(row.get("authors"), list) else []
    series = row.get("series")
    if isinstance(series, dict) and isinstance(series.get("name"), str) and series["name"]:
        index = series.get("index")
        series = {"name": series["name"][:200], "index": str(index)[:20] if index not in (None, "") else None}
    else:
        series = None
    badges = []
    for badge in row.get("badges") or [] if isinstance(row.get("badges"), list) else []:
        if isinstance(badge, dict) and isinstance(badge.get("label"), str) and badge["label"]:
            tone = badge.get("tone") if badge.get("tone") in _TONES else "muted"
            badges.append({"label": badge["label"][:40], "tone": tone})
    stats = []
    for stat in row.get("stats") or [] if isinstance(row.get("stats"), list) else []:
        if isinstance(stat, dict) and isinstance(stat.get("label"), str) and stat.get("value") is not None:
            stats.append({"label": stat["label"][:40], "value": str(stat["value"])[:40]})
    formats = row.get("formats") if isinstance(row.get("formats"), list) else []
    return {
        "id": item_id,
        "title": _str(row.get("title")) or "",
        "authors": authors[:20],
        "series": series,
        "formats": unique([f.lower()[:10] for f in formats if isinstance(f, str) and f])[:10],
        "size": _str(row.get("size"), 40),
        "size_bytes": _int(row.get("size_bytes")),
        "files": _int(row.get("files")),
        "language": _str(row.get("language"), 20),
        "isbn": _str(row.get("isbn"), 20),
        "kind": row.get("kind") if row.get("kind") in KINDS else None,
        "description": plain_text(_str(row.get("description"), 5000)),
        "badges": unique(badges, lambda b: b["label"])[:6],
        "stats": unique(stats, lambda s: s["label"])[:4],
        # False when the source would refuse it (for example because of a rule set on that source).
        "requestable": row.get("requestable") is not False,
        "note": _str(row.get("note"), 200),
    }


# Request states a source reports -> CWA's states (scripts/cwa_external_downloads.py).
REMOTE_STATES = {
    "queued": "queued",
    "downloading": "downloading",
    "paused": "downloading",
    "transferring": "transferring",
    "delivered": "importing",
    "done": "importing",
    "failed": "failed",
}
