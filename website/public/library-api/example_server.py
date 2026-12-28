#!/usr/bin/env python3
"""A minimal CWA Library API v1 server: offers a folder of book files to Calibre-Web Automated.

Python 3.9+, standard library only. Copy it, then swap the catalogue and the "download" for your own.

    python3 example_server.py --books ./my-books --ingest /path/to/cwa-book-ingest --key secret

In CWA: Settings > Integrations > Add Library API app, address http://<this host>:5000/api/library/v1,
API key "secret". Titles and authors come from EPUB metadata, else from "Author - Title.ext" file names.

Spec: https://calibre-web-automated.org/docs/contribute/library-api/
"""
import argparse
import json
import re
import shutil
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

PREFIX = "/api/library/v1"
FORMATS = {".epub", ".pdf", ".mobi", ".azw3", ".cbz", ".fb2", ".txt", ".m4b", ".mp3"}
AUDIO = {".m4b", ".mp3"}
PAGE_SIZE = 20


def epub_meta(path):
    """(title, authors) from an EPUB's OPF, or (None, [])."""
    try:
        with zipfile.ZipFile(path) as z:
            container = ElementTree.fromstring(z.read("META-INF/container.xml"))
            opf_path = container.find(".//{*}rootfile").get("full-path")
            opf = ElementTree.fromstring(z.read(opf_path))
            title = opf.findtext(".//{http://purl.org/dc/elements/1.1/}title")
            authors = [e.text.strip() for e in opf.iter("{http://purl.org/dc/elements/1.1/}creator") if e.text]
            return (title.strip() if title else None), authors
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError, AttributeError, OSError):
        return None, []


def load_catalogue(folder):
    items = {}
    for n, path in enumerate(sorted(p for p in Path(folder).rglob("*") if p.suffix.lower() in FORMATS)):
        title, authors = epub_meta(path) if path.suffix.lower() == ".epub" else (None, [])
        if not title:
            author, _, rest = path.stem.partition(" - ")
            title, authors = (rest, [author]) if rest else (path.stem, [])
        items[f"book-{n}"] = {
            "id": f"book-{n}", "title": title, "authors": authors,
            "formats": [path.suffix.lower().lstrip(".")], "size_bytes": path.stat().st_size,
            "size": f"{path.stat().st_size / 1048576:.1f} MB",
            "kind": "audiobooks" if path.suffix.lower() in AUDIO else "ebooks", "_path": path,
        }
    return items


class Library:
    def __init__(self, books, ingest):
        self.items = load_catalogue(books)
        self.ingest = Path(ingest)
        self.requests = {}  # client_ref -> status dict
        self.lock = threading.Lock()

    def search(self, body):
        words = str(body.get("query", "")).lower().split()
        scope, kind = body.get("scope", "both"), body.get("kind", "ebooks")
        page = max(int(body.get("page") or 1), 1)

        def text(item):
            parts = {"title": [item["title"]], "author": item["authors"]}.get(scope, [item["title"], *item["authors"]])
            return " ".join(parts).lower()

        hits = [i for i in self.items.values() if i["kind"] == kind and all(w in text(i) for w in words)]
        start = (page - 1) * PAGE_SIZE
        shown = [{k: v for k, v in i.items() if not k.startswith("_")} for i in hits[start:start + PAGE_SIZE]]
        return {"items": shown, "found": len(hits), "has_more": start + PAGE_SIZE < len(hits)}

    def request(self, body):
        item, ref = self.items.get(body.get("id")), body.get("client_ref")
        if not item or not ref:
            return 404, {"error": "No such book", "code": "not_found"}
        with self.lock:
            if ref in self.requests:
                return 200, {"remote_id": ref, "duplicate": True}
            self.requests[ref] = {"state": "queued", "progress": 0, "eta_seconds": None, "error": None, "files": []}
        threading.Thread(target=self._fetch, args=(ref, item), daemon=True).start()
        return 202, {"remote_id": ref, "duplicate": False, "message": "Queued"}

    def _fetch(self, ref, item):
        """Stands in for a real download: copies the file under a .part name, then renames it."""
        status = self.requests[ref]
        try:
            for step in range(1, 5):
                status.update(state="downloading", progress=step / 5, eta_seconds=4 - step)
                time.sleep(1)
            src = item["_path"]
            part = self.ingest / (src.name + ".part")
            shutil.copyfile(src, part)
            part.rename(self.ingest / src.name)  # CWA ignores .part files, so it never imports half a file
            status.update(state="delivered", progress=1, eta_seconds=0, files=[src.name])
        except OSError as e:
            status.update(state="failed", error=f"Could not save the file: {e}")


def make_handler(library, key):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _route(self):
            if self.headers.get("X-API-Key") != key:
                self._send(401, {"error": "Wrong API key", "code": "unauthorized"})
                return None
            if not self.path.startswith(PREFIX):
                self._send(404, {"error": "Not found", "code": "not_found"})
                return None
            return self.path[len(PREFIX):]

        def do_GET(self):
            path = self._route()
            if path is None:
                return
            if path == "/info":
                self._send(200, {"name": "Example library", "version": "1.0", "protocol": 1,
                                 "kinds": ["ebooks", "audiobooks"], "scopes": ["both", "title", "author"],
                                 "ready": True})
            elif (m := re.fullmatch(r"/requests/(.+)", path)) and unquote(m.group(1)) in library.requests:
                self._send(200, library.requests[unquote(m.group(1))])
            else:
                self._send(404, {"error": "Unknown request", "code": "not_found"})

        def do_POST(self):
            path = self._route()
            if path is None:
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except ValueError:
                self._send(400, {"error": "Body must be JSON", "code": "bad_request"})
                return
            if path == "/search":
                self._send(200, library.search(body))
            elif path == "/requests":
                self._send(*library.request(body))
            else:
                self._send(404, {"error": "Not found", "code": "not_found"})

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--books", required=True, help="folder of book files to offer")
    ap.add_argument("--ingest", required=True, help="CWA's ingest folder (or a folder below it)")
    ap.add_argument("--key", required=True, help="API key CWA must send")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=5000)
    args = ap.parse_args()
    library = Library(args.books, args.ingest)
    print(f"{len(library.items)} books on http://{args.host}:{args.port}{PREFIX}")
    ThreadingHTTPServer((args.host, args.port), make_handler(library, args.key)).serve_forever()


if __name__ == "__main__":
    main()
