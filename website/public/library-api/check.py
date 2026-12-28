#!/usr/bin/env python3
"""Check a server against the CWA Library API v1, the way CWA will call it.

Python 3.9+, standard library only.

    python3 check.py http://localhost:5000/api/library/v1 --key secret --query "dune"
    python3 check.py ... --request --ingest /path/to/cwa-book-ingest   # also fetch the first result

Without --request nothing is downloaded. With it, the first search result is requested and polled
until it is delivered or fails (up to --timeout seconds).
Spec: https://calibre-web-automated.org/docs/contribute/library-api/
"""
import argparse
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import quote

ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
KINDS, SCOPES = {"ebooks", "audiobooks"}, {"both", "title", "author"}
STATES = {"queued", "downloading", "paused", "transferring", "delivered", "done", "failed"}
PARTIAL = (".part", ".download", ".temp")


class Report:
    def __init__(self):
        self.fails = self.warns = 0

    def ok(self, msg):
        print(f"  PASS  {msg}")

    def warn(self, msg):
        self.warns += 1
        print(f"  WARN  {msg}")

    def fail(self, msg):
        self.fails += 1
        print(f"  FAIL  {msg}")

    def check(self, cond, good, bad, warn=False):
        if cond:
            self.ok(good)
        elif warn:
            self.warn(bad)
        else:
            self.fail(bad)
        return cond


def call(base, key, method, path, body=None):
    """(status, json_or_None, error_text) with CWA's limits: no redirects, 5 s connect / 30 s read, 5 MB."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method=method,
                                 headers={"X-API-Key": key, "Content-Type": "application/json",
                                          "Accept": "application/json"})
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=30) as r:
            status, raw = r.status, r.read(5 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read(5 * 1024 * 1024 + 1)
    except (urllib.error.URLError, OSError) as e:
        return None, None, str(e)
    if len(raw) > 5 * 1024 * 1024:
        return status, None, "answer is over 5 MB; CWA stops reading there"
    try:
        parsed = json.loads(raw or b"null")
    except ValueError:
        return status, None, "answer is not JSON"
    if isinstance(parsed, dict) and parsed.get("success") is True and isinstance(parsed.get("data"), dict):
        parsed = parsed["data"]  # {"success": true, "data": {...}} wrapping is allowed
    return status, parsed, None


def check_info(rep, base, key):
    print("GET /info")
    status, info, err = call(base, key, "GET", "/info")
    if not rep.check(status == 200 and isinstance(info, dict), "answers 200 with a JSON object",
                     f"expected 200 and a JSON object, got {status} {err or ''}".strip()):
        return None
    rep.check(info.get("protocol") in (None, 1), "protocol is 1", f"protocol must be 1 or left out, got {info.get('protocol')!r}")
    rep.check(isinstance(info.get("name"), str) and info["name"], f"name: {info.get('name')!r}",
              "no name: CWA will show the admin's own name for the source", warn=True)
    kinds = info.get("kinds", ["ebooks"])
    rep.check(isinstance(kinds, list) and kinds and set(kinds) <= KINDS, f"kinds: {kinds}",
              f"kinds must be a list from {sorted(KINDS)}; unknown values are dropped")
    scopes = info.get("scopes", ["both"])
    rep.check(isinstance(scopes, list) and scopes and set(scopes) <= SCOPES, f"scopes: {scopes}",
              f"scopes must be a list from {sorted(SCOPES)}; unknown values are dropped")
    opts = info.get("options", [])
    good = isinstance(opts, list) and len(opts) <= 12 and all(
        isinstance(o, dict) and o.get("type") == "bool" and isinstance(o.get("key"), str) and isinstance(o.get("label"), str)
        for o in opts)
    rep.check(good, f"{len(opts) if isinstance(opts, list) else 0} options",
              "options must be at most 12 objects with key, label and type \"bool\"; others are dropped")
    if info.get("ready") is False:
        rep.warn(f"ready is false: CWA shows the source as not ready ({info.get('detail') or 'no detail given'})")
    return info


def check_auth(rep, base, key):
    print("Wrong API key")
    status, _, err = call(base, key + "-wrong", "GET", "/info")
    rep.check(status in (401, 403), f"answers {status}", f"expected 401 or 403 for a wrong key, got {status} {err or ''}".strip())


def check_search(rep, base, key, info, query):
    kind = (info.get("kinds") or ["ebooks"])[0]
    body = {"query": query, "kind": kind, "page": 1, "scope": "both",
            "options": {o["key"]: bool(o.get("default")) for o in info.get("options") or [] if isinstance(o, dict) and "key" in o}}
    print(f"POST /search {json.dumps(body)}")
    status, res, err = call(base, key, "POST", "/search", body)
    if not rep.check(status == 200 and isinstance(res, dict), "answers 200 with a JSON object",
                     f"expected 200 and a JSON object, got {status} {err or ''}".strip()):
        return []
    items = res.get("items")
    if not rep.check(isinstance(items, list), f"{len(items) if isinstance(items, list) else 0} items",
                     "items must be a list"):
        return []
    rep.check("found" not in res or isinstance(res["found"], int), "found is a number or left out", "found must be an integer")
    bad_ids = [i for i in items if not (isinstance(i, dict) and isinstance(i.get("id"), str) and ID_RE.match(i["id"]))]
    rep.check(not bad_ids, "every item has a valid id",
              f"{len(bad_ids)} items have no valid id (1-128 of A-Z a-z 0-9 . _ : -); CWA drops them")
    for i in (x for x in items if isinstance(x, dict)):
        if not isinstance(i.get("authors", []), list):
            rep.fail(f"item {i.get('id')!r}: authors must be a list of strings")
        if len(i.get("badges") or []) > 6 or len(i.get("stats") or []) > 4:
            rep.warn(f"item {i.get('id')!r}: CWA shows only 6 badges and 4 stats")
    if not items:
        rep.warn(f"no results for {query!r}: try --query with a title you know is there")
    return [i for i in items if i not in bad_ids]


def check_request(rep, base, key, info, item, ingest, timeout):
    ref = "cwa-check:" + secrets.token_hex(6)
    body = {"id": item["id"], "kind": (info.get("kinds") or ["ebooks"])[0], "client_ref": ref,
            "requested_by": "cwa-check", "title": item.get("title") or "", "authors": item.get("authors") or [],
            "isbn": item.get("isbn"), "options": {}}
    print(f"POST /requests for {item.get('title')!r}")
    status, res, err = call(base, key, "POST", "/requests", body)
    if not rep.check(status in (200, 201, 202) and isinstance(res, dict), f"answers {status}",
                     f"expected 200, 201 or 202 with a JSON object, got {status} {err or ''}".strip()):
        return
    print(f"GET /requests/{quote(ref, safe='')} until delivered (up to {timeout} s)")
    deadline, last, final = time.time() + timeout, None, None
    while time.time() < deadline:
        status, st, err = call(base, key, "GET", "/requests/" + quote(ref, safe=""))
        if status != 200 or not isinstance(st, dict):
            rep.fail(f"expected 200 and a JSON object, got {status} {err or ''}".strip())
            return
        state = st.get("state")
        if state not in STATES:
            rep.fail(f"unknown state {state!r}; use one of {sorted(STATES)}")
            return
        p = st.get("progress")
        if p is not None and not (isinstance(p, (int, float)) and 0 <= p <= 1):
            rep.fail(f"progress must run from 0 to 1, got {p!r}")
            return
        if state != last:
            print(f"        state {state}" + (f", progress {p}" if p is not None else ""))
            last = state
        if state in ("delivered", "done", "failed"):
            final = st
            break
        time.sleep(2)
    if final is None:
        rep.fail(f"not delivered within {timeout} s (raise --timeout for slow sources)")
        return
    if not rep.check(final["state"] != "failed", f"reached {final['state']}", f"failed: {final.get('error')}"):
        return
    files = final.get("files") or []
    rep.check(isinstance(files, list) and files, f"files: {files}",
              "no files listed: CWA falls back to matching by title and author", warn=True)
    if ingest and isinstance(files, list):
        found = {n for _, _, names in os.walk(ingest) for n in names}
        missing = [f for f in files if os.path.basename(f) not in found]
        rep.check(not missing, "files are in the ingest folder", f"not found in {ingest}: {missing}")
        partial = sorted(n for n in found if n.endswith(PARTIAL))
        if partial:
            rep.warn(f"partial files still in the ingest folder: {partial[:3]}")
    status, _, _ = call(base, key, "GET", "/requests/" + quote("cwa-check:unknown-" + secrets.token_hex(4), safe=""))
    rep.check(status == 404, "unknown client_ref answers 404", f"unknown client_ref should answer 404, got {status}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("base", help="the address an admin pastes into CWA, e.g. http://my-app:5000/api/library/v1")
    ap.add_argument("--key", required=True)
    ap.add_argument("--query", default="the", help="search words that should find something")
    ap.add_argument("--request", action="store_true", help="also request the first result and follow it")
    ap.add_argument("--ingest", help="CWA's ingest folder, to confirm the delivered files arrived")
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()

    rep = Report()
    info = check_info(rep, args.base, args.key)
    if info is not None:
        check_auth(rep, args.base, args.key)
        items = check_search(rep, args.base, args.key, info, args.query)
        if args.request:
            wanted = [i for i in items if i.get("requestable", True) is not False]
            if wanted:
                check_request(rep, args.base, args.key, info, wanted[0], args.ingest, args.timeout)
            else:
                rep.fail("--request: no requestable result to try")
    print()
    print(f"{rep.fails} failed, {rep.warns} warnings" + ("" if rep.fails else ". Ready for CWA."))
    sys.exit(1 if rep.fails else 0)


if __name__ == "__main__":
    main()
