#!/usr/bin/env python3
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""
Generate (or refresh) a CONTRIBUTORS file by querying the GitHub API for:
  * Upstream Calibre-Web repo (janeczku/calibre-web)
  * Fork Calibre-Web Automated repo (crocodilestick/calibre-web-automated)

Features:
  * Handles pagination (per_page=100) until all contributors are fetched.
  * Includes anonymous contributors (?anon=1).
  * Aggregates contribution counts per displayed name.
  * Separates upstream and fork sections for clarity & license attribution.
  * Uses GITHUB_TOKEN if present (recommended to avoid low unauthenticated rate limits).
  * Credits co-authors too: GitHub's contributors list only counts a commit's
    author, so people credited with a "Co-authored-by:" trailer (ported pull
    requests, pair work) get their own section, read from the local git history.
    AI tools and placeholder addresses are left out.
  * Idempotent: rewrites CONTRIBUTORS file in project root.

Usage:
  export GITHUB_TOKEN=ghp_xxx   # optional but recommended
  python generate_contributors.py

Optional arguments:
  --upstream owner/repo   (default janeczku/calibre-web)
  --fork owner/repo       (default crocodilestick/calibre-web-automated)
  --output FILENAME       (default CONTRIBUTORS)
  --include-avatars       (adds avatar URLs as HTML comments)
  --no-coauthors          (skip the Co-authored-by section)
  --coauthor-repo owner/repo  (repo the local commits live in, used to look up
                          co-authors' GitHub logins; default: the origin remote)

The script purposely avoids adding emails (privacy) and does not try to
resolve real names beyond what the contributors endpoint provides.

Requires: requests (falls back to stdlib urllib if unavailable, with reduced functionality)
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Tuple

try:
    import requests  # type: ignore
except ImportError:  # Lightweight fallback (no pagination link parsing beyond basic)
    requests = None  # type: ignore
    import urllib.request
    import urllib.error

DEFAULT_UPSTREAM = "janeczku/calibre-web"
DEFAULT_FORK = "crocodilestick/calibre-web-automated"
START_YEAR_FORK = 2024

API_BASE = "https://api.github.com"
PER_PAGE = 100


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Generate CONTRIBUTORS file from GitHub API")
    p.add_argument("--upstream", default=DEFAULT_UPSTREAM, help="Upstream owner/repo")
    p.add_argument("--fork", default=DEFAULT_FORK, help="Fork owner/repo")
    p.add_argument("--output", default="CONTRIBUTORS", help="Output filename")
    p.add_argument("--include-avatars", action="store_true", help="Include avatar URLs as comments")
    p.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout seconds")
    p.add_argument("--retries", type=int, default=3, help="Retry attempts on transient errors")
    p.add_argument("--no-coauthors", action="store_true", help="Skip the Co-authored-by section")
    p.add_argument("--coauthor-repo", default=None,
                   help="owner/repo the local commits are on, for login lookups (default: origin remote)")
    return p.parse_args(argv)


def gh_headers() -> Dict[str, str]:
    token = os.getenv("GITHUB_TOKEN")
    h = {"Accept": "application/vnd.github+json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def http_get(url: str, timeout: float) -> Tuple[int, Dict[str, str], str]:
    """Returns (status_code, headers, text)."""
    if requests:
        resp = requests.get(url, headers=gh_headers(), timeout=timeout)
        return resp.status_code, dict(resp.headers), resp.text
    else:
        req = urllib.request.Request(url, headers=gh_headers())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:  # type: ignore
                return r.status, dict(r.headers), r.read().decode()
        except urllib.error.HTTPError as e:  # type: ignore
            return e.code, dict(e.headers), e.read().decode(errors="ignore")


def parse_link_header(headers: Dict[str, str]) -> Dict[str, str]:
    link = headers.get("Link") or headers.get("link")
    res: Dict[str, str] = {}
    if not link:
        return res
    parts = link.split(",")
    for part in parts:
        segs = part.split(";")
        if len(segs) < 2:
            continue
        url_part = segs[0].strip().lstrip("<").rstrip(">")
        rel = None
        for s in segs[1:]:
            if "rel=" in s:
                rel = s.split("=", 1)[1].strip().strip('"')
        if rel:
            res[rel] = url_part
    return res


def fetch_all_contributors(repo: str, timeout: float, retries: int) -> List[Dict]:
    owner_repo = repo
    url = f"{API_BASE}/repos/{owner_repo}/contributors?per_page={PER_PAGE}&anon=1"
    all_items: List[Dict] = []
    while url:
        attempt = 0
        while attempt <= retries:
            status, headers, text = http_get(url, timeout)
            if status == 200:
                break
            attempt += 1
            if status in (403, 429) and attempt <= retries:
                # simple backoff on rate limiting
                time.sleep(2 * attempt)
            else:
                sys.stderr.write(f"Warning: failed to fetch {url} (status {status})\n")
                return all_items
        try:
            data = json.loads(text)
            if not isinstance(data, list):  # Unexpected structure
                sys.stderr.write(f"Warning: unexpected JSON structure for {repo}\n")
                return all_items
            all_items.extend(data)
        except json.JSONDecodeError:
            sys.stderr.write(f"Warning: JSON decode error for {repo}\n")
            return all_items
        links = parse_link_header(headers)
        url = links.get("next")
    return all_items


def aggregate(items: List[Dict]) -> Dict[str, Dict[str, int]]:
    """Return mapping display_name -> {'contributions': int, 'anonymous': 0/1}."""
    agg: Dict[str, Dict[str, int]] = {}
    for c in items:
        login = c.get("login")
        is_anon = 1 if (c.get("type") == "Anonymous" or login is None) else 0
        name = login or c.get("name") or "anonymous"
        entry = agg.setdefault(name, {"contributions": 0, "anonymous": is_anon})
        entry["contributions"] += int(c.get("contributions", 0))
        # If any occurrence is anonymous, keep flag
        entry["anonymous"] = max(entry["anonymous"], is_anon)
    return agg


def format_section(title: str, repo: str, agg: Dict[str, Dict[str, int]], include_avatars: bool, raw_items: List[Dict]) -> str:
    lines = [f"# {title} ({repo})", ""]
    # Map name -> avatar (first occurrence)
    avatar_map: Dict[str, str] = {}
    if include_avatars:
        for c in raw_items:
            key = c.get("login") or c.get("name") or "anonymous"
            if key not in avatar_map and c.get("avatar_url"):
                avatar_map[key] = c["avatar_url"]
    for name, data in sorted(agg.items(), key=lambda x: (-x[1]["contributions"], x[0].lower())):
        anon_mark = " (anon)" if data["anonymous"] else ""
        line = f"- {name}{anon_mark} ({data['contributions']} commits)"
        if include_avatars and name in avatar_map:
            line += f"  <!-- avatar: {avatar_map[name]} -->"
        lines.append(line)
    lines.append("")
    return "\n".join(lines)


# --- Co-authors ------------------------------------------------------------------------

TRAILER_RE = re.compile(r"^\s*(?P<name>.*?)\s*<(?P<email>[^<>]*)>\s*$")
NOREPLY_RE = re.compile(r"^(?:\d+\+)?(?P<login>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))@users\.noreply\.github\.com$",
                        re.IGNORECASE)
# AI coding tools and placeholders credit no person.
SKIP_EMAIL_DOMAINS = ("anthropic.com", "openai.com", "example.com", "example.org")
SKIP_NAME_RE = re.compile(r"^(claude|copilot|github copilot|chatgpt|codex|anonymous)\b|\[bot\]$|\bassistant\b", re.IGNORECASE)


def parse_coauthor(value: str):
    """(name, email) from a 'Name <email>' trailer value, or None for junk."""
    m = TRAILER_RE.match(value or "")
    if not m:
        return None
    name, email = m.group("name").strip(), m.group("email").strip().lower()
    if not name and not email:
        return None
    return name, email


def is_person(name: str, email: str) -> bool:
    if SKIP_NAME_RE.search(name or ""):
        return False
    domain = email.rsplit("@", 1)[-1] if "@" in email else ""
    return not any(domain == d or domain.endswith("." + d) for d in SKIP_EMAIL_DOMAINS)


def git_coauthor_commits(repo_root: Path) -> List[Tuple[str, List[str]]]:
    """[(commit sha, [trailer values])] for every commit on HEAD with Co-authored-by."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo_root), "log", "--no-merges",
             "--format=%H%x1f%(trailers:key=Co-authored-by,valueonly,separator=%x1f)%x1e"],
            capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        sys.stderr.write(f"Warning: could not read git history for co-authors: {e}\n")
        return []
    commits = []
    for record in out.split("\x1e"):
        fields = [f.strip() for f in record.strip().split("\x1f") if f.strip()]
        if len(fields) > 1:
            commits.append((fields[0], fields[1:]))
    return commits


def collect_coauthors(commits: List[Tuple[str, List[str]]]) -> Dict[str, Dict]:
    """email -> {'name', 'commits', 'sample'}: people credited as co-authors.
    One count per commit, however often a trailer repeats in it."""
    people: Dict[str, Dict] = {}
    for sha, values in commits:
        seen = set()
        for value in values:
            parsed = parse_coauthor(value)
            if not parsed:
                continue
            name, email = parsed
            if not is_person(name, email):
                continue
            key = email or name.lower()
            if key in seen:
                continue
            seen.add(key)
            entry = people.setdefault(key, {"name": name or email, "commits": 0, "sample": sha})
            entry["commits"] += 1
    return people


def origin_repo(repo_root: Path):
    """owner/repo from the origin remote (https or ssh), or None."""
    try:
        url = subprocess.run(["git", "-C", str(repo_root), "remote", "get-url", "origin"],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def github_login_for(email: str, sample_sha: str, repo, timeout: float):
    """A co-author's GitHub login: from a noreply address, else from GitHub's own
    linking of that commit's co-authors (GraphQL, needs GITHUB_TOKEN)."""
    m = NOREPLY_RE.match(email or "")
    if m:
        return m.group("login")
    if not repo or not os.getenv("GITHUB_TOKEN") or "/" not in repo:
        return None
    owner, name = repo.split("/", 1)
    query = ("query($o:String!,$n:String!,$sha:String!){repository(owner:$o,name:$n){object(expression:$sha)"
             "{... on Commit{authors(first:20){nodes{email user{login}}}}}}}")
    body = json.dumps({"query": query, "variables": {"o": owner, "n": name, "sha": sample_sha}}).encode()
    headers = dict(gh_headers(), **{"Content-Type": "application/json"})
    try:
        if requests:
            resp = requests.post(f"{API_BASE}/graphql", data=body, headers=headers, timeout=timeout)
            data = resp.json()
        else:
            req = urllib.request.Request(f"{API_BASE}/graphql", data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:  # type: ignore
                data = json.loads(r.read().decode())
        nodes = data["data"]["repository"]["object"]["authors"]["nodes"]
    except Exception:  # noqa: BLE001 - lookups are best effort; the name is shown instead
        return None
    for node in nodes:
        if (node.get("email") or "").lower() == email and node.get("user"):
            return node["user"].get("login")
    return None


def format_coauthor_section(people: Dict[str, Dict], logins: Dict[str, str]) -> str:
    lines = ["# Co-authors (credited with Co-authored-by in this repository's history)", ""]
    rows: Dict[str, int] = {}
    for key, entry in people.items():
        display = logins.get(key) or entry["name"]
        rows[display] = rows.get(display, 0) + entry["commits"]
    for display, count in sorted(rows.items(), key=lambda x: (-x[1], x[0].lower())):
        noun = "commit" if count == 1 else "commits"
        lines.append(f"- {display} ({count} co-authored {noun})")
    lines.append("")
    return "\n".join(lines)


def build_coauthor_section(repo_root: Path, repo, timeout: float) -> str:
    people = collect_coauthors(git_coauthor_commits(repo_root))
    if not people:
        return ""
    logins = {}
    for key, entry in people.items():
        login = github_login_for(key, entry["sample"], repo, timeout)
        if login:
            logins[key] = login
    return format_coauthor_section(people, logins)


def build_contributors(upstream: str, fork: str, include_avatars: bool, timeout: float, retries: int,
                       coauthor_section: str = "") -> str:
    upstream_items = fetch_all_contributors(upstream, timeout, retries)
    fork_items = fetch_all_contributors(fork, timeout, retries)

    upstream_agg = aggregate(upstream_items)
    fork_agg = aggregate(fork_items)

    year_now = datetime.date.today().year

    header = [
        "CONTRIBUTORS",
        "",  # blank line
        "This file is automatically generated. DO NOT EDIT MANUALLY.",
        "",  # blank line
        f"Upstream project: https://github.com/{upstream}",
        f"Fork project (Calibre-Web Automated, since {START_YEAR_FORK}): https://github.com/{fork}",
        "",  # blank
        "License notice: This fork retains attribution to original Calibre-Web contributors in accordance with GPL-3.0-or-later.",
        "",  # blank
        f"Copyright (C) 2018-{year_now} Calibre-Web contributors",
        f"Copyright (C) {START_YEAR_FORK}-{year_now} Calibre-Web Automated contributors",
        "",
    ]

    upstream_section = format_section("Upstream Contributors", upstream, upstream_agg, include_avatars, upstream_items)
    fork_section = format_section("Fork Contributors", fork, fork_agg, include_avatars, fork_items)

    return "\n".join(header) + upstream_section + fork_section + coauthor_section


def main() -> int:
    args = parse_args()
    repo_root = Path(__file__).resolve().parent.parent
    output_path = repo_root / args.output
    coauthors = "" if args.no_coauthors else build_coauthor_section(
        repo_root, args.coauthor_repo or origin_repo(repo_root), args.timeout)
    content = build_contributors(args.upstream, args.fork, args.include_avatars, args.timeout, args.retries,
                                 coauthors)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"Wrote {output_path} (contributors from {args.upstream} and {args.fork})")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
