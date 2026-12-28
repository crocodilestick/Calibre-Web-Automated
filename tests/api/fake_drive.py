# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A Google Drive in memory. It answers the HTTP requests of the Drive v2 API, so the real
PyDrive2 and Google client run against it, and only the server at the other end is made up."""

import hashlib
import itertools
import json
import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httplib2

FOLDER = "application/vnd.google-apps.folder"


class FakeDrive:
    """`files` is {id: file}; the http object of Google's client is this object itself."""

    def __init__(self):
        self._ids = itertools.count(1)
        self.files = {}
        self.uploads = {}
        self.calls = []
        self.root = self.add("My Drive", None, FOLDER)

    # What the tests use

    def add(self, title, parent, mime="application/octet-stream", content=b""):
        file_id = "id{}".format(next(self._ids))
        self.files[file_id] = SimpleNamespace(id=file_id, title=title, parents=[parent] if parent else [],
                                              mime=mime, content=content, trashed=False)
        return file_id

    def put(self, path, content):
        """Add a file by its path from the top of the Drive, with the folders it needs."""
        parent, (*folders, name) = self.root, path.split("/")
        for folder in folders:
            parent = next((f.id for f in self.files.values() if f.title == folder and parent in f.parents
                           and not f.trashed), None) or self.add(folder, parent, FOLDER)
        return self.add(name, parent, content=content)

    def tree(self):
        """{path: content} of every file that is not in the bin; an empty folder ends in "/"."""
        found = {}

        def walk(parent, prefix):
            inside = [f for f in self.files.values() if parent in f.parents and not f.trashed]
            if not inside and prefix:
                found[prefix] = None
            for f in inside:
                if f.mime == FOLDER:
                    walk(f.id, prefix + f.title + "/")
                else:
                    found[prefix + f.title] = f.content
        walk(self.root, "")
        return found

    # The server

    def _out(self, f):
        out = {"id": f.id, "title": f.title, "mimeType": f.mime, "labels": {"trashed": f.trashed},
               "parents": [{"id": p, "kind": "drive#parentReference"} for p in f.parents]}
        if f.mime != FOLDER:
            out.update(fileSize=str(len(f.content)), md5Checksum=hashlib.md5(f.content).hexdigest(),
                       downloadUrl="https://www.googleapis.com/drive/v2/files/{}?alt=media".format(f.id))
        return out

    def _matches(self, f, query):
        for part in re.split(r" and (?=(?:[^']*'[^']*')*[^']*$)", query.replace(r"\'", "\0")):
            part = part.strip()
            text = "".join(re.findall(r"'(.*)'", part)).replace("\0", "'")
            if part.startswith("title ="):
                ok = f.title.lower() == text.lower()
            elif part.startswith("title contains"):     # Drive looks at the start of the words only
                ok = re.search(r"(^|\W)" + re.escape(text.lower()), f.title.lower()) is not None
            elif part.endswith("in parents"):
                ok = (self.root if text == "root" else text) in f.parents
            elif part.startswith("mimeType ="):
                ok = f.mime == text
            elif part.startswith("trashed ="):
                ok = f.trashed == part.endswith("true")
            else:
                raise AssertionError("FakeDrive can't read the query " + query)
            if not ok:
                return False
        return True

    def _delete(self, file_id):
        """For good, with everything in it, as Drive does."""
        del self.files[file_id]
        for f in [f for f in self.files.values() if file_id in f.parents]:
            if f.id in self.files:
                self._delete(f.id)

    def _change(self, f, query, body):
        f.title = body.get("title", f.title)
        if "parents" in body:
            f.parents = [p["id"] for p in body["parents"]]
        for key, change in (("addParents", f.parents.append), ("removeParents", f.parents.remove)):
            for parent in filter(None, query.get(key, "").split(",")):
                if (key == "addParents") != (parent in f.parents):
                    change(parent)

    def request(self, uri, method="GET", body=None, headers=None, **_kwargs):
        parts = urlsplit(uri)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.calls.append((method, parts.path, query))
        if hasattr(body, "read"):
            body = body.read()

        def answer(out, status=200, **extra):
            content = out if isinstance(out, bytes) else json.dumps(out).encode()
            return httplib2.Response({"status": str(status), "content-type": "application/json",
                                      "content-length": str(len(content)), **extra}), content

        if "upload_id" in query:    # the content, in one piece
            change, query, meta = self.uploads.pop(query["upload_id"])
            f = change or self.files[self.add(meta.get("title", "Untitled"), None)]
            if change is None and "parents" not in meta:
                f.parents = [self.root]
            self._change(f, query, meta)
            f.content = body.encode() if isinstance(body, str) else bytes(body or b"")
            return answer(self._out(f))
        meta = json.loads(body) if body else {}
        path = parts.path.replace("/upload/", "/").removeprefix("/drive/v2/files").strip("/").split("/")
        file_id, action = path[0], "/".join(path[1:])
        if file_id and file_id not in self.files:
            return answer({"error": {"code": 404, "message": "File not found: " + file_id,
                                     "errors": [{"reason": "notFound", "message": "File not found"}]}}, 404)
        f = self.files.get(file_id)
        if parts.path.startswith("/upload/"):
            assert query["uploadType"] == "resumable"
            key = "u{}".format(next(self._ids))
            self.uploads[key] = (f, query, meta)
            return answer({}, location="https://www.googleapis.com/upload/drive/v2/files?upload_id=" + key)
        if not file_id:
            if method == "GET":
                return answer({"items": [self._out(x) for x in self.files.values() if x.id != self.root
                                         and self._matches(x, query["q"])]})
            return answer(self._out(self.files[self.add(
                meta["title"], (meta.get("parents") or [{"id": self.root}])[0]["id"], meta.get("mimeType"))]))
        if action == "children":
            return answer({"items": [{"id": x.id} for x in self.files.values() if file_id in x.parents]})
        if action == "permissions":
            return answer({"items": []} if method == "GET" else {"id": "anyone", **meta})
        if action == "trash":
            f.trashed = True
        elif method == "DELETE":
            self._delete(file_id)
            return answer(b"", 204)
        elif method in ("PUT", "PATCH"):
            self._change(f, query, meta)
        elif query.get("alt") == "media":
            start, end = 0, len(f.content)
            if "range" in headers:
                first, last = headers["range"].split("=")[1].split("-")
                start, end = int(first), min(end, int(last or end) + 1)
            return answer(f.content[start:end], 206, **{
                "content-range": "bytes {}-{}/{}".format(start, end - 1, len(f.content))})
        return answer(self._out(f))


def connect(drive):
    """A PyDrive2 GoogleDrive signed in to this drive."""
    from googleapiclient.discovery import build
    from pydrive2.auth import GoogleAuth
    from pydrive2.drive import GoogleDrive

    class SignedIn(GoogleAuth):
        access_token_expired = False

        def Get_Http_Object(self):
            return drive

    auth = SignedIn()
    auth.http = drive
    auth.service = build("drive", "v2", http=drive, static_discovery=True, cache_discovery=False)
    return GoogleDrive(auth)
