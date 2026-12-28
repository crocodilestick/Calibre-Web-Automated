# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Soak harness: drives CWA with mixed load and faults, and reports what broke.

What runs at once:
- readers browse the JSON API, the classic pages and OPDS;
- editors PATCH book descriptions, each on its own range of books, and remember every
  edit the server acknowledged;
- metadata users search through the soak provider, whose backend (fault_server.py)
  answers slowly, with 429, with 500 or not at all;
- maintenance calls reconnect the library DB the way the ingest processor does (internal
  /cwa-internal/reconnect-db), the admin reconnect, and duplicate scans;
- a probe asks a cheap URL every 2 s. No answer within --freeze-seconds is a freeze: the
  harness sends SIGUSR1 (all-thread stack dump into server.log) and keeps measuring;
- optionally a chaos loop kill -9s the server every --chaos-every seconds and restarts it.

At the end every acknowledged edit is checked in metadata.db (lost writes), and RSS and
open file counts are compared start to end. Writes report.json and report.md to --out.
Exit code 0 means no freeze, no lost write and no server crash outside chaos.

    python tests/soak/run.py --books 20000 --minutes 30 --out /tmp/soak-run
"""

import argparse
import json
import os
import re
import random
import signal
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from collections import defaultdict

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)

import fault_server  # noqa: E402
import library as soak_library  # noqa: E402



def fd_kinds(pid):
    """Count a process's open fds by what they point at: socket, pipe, or a file's base name
    (SQLite -wal/-shm/-journal folded into their database), so a slow leak shows its source."""
    kinds = {}
    fd_dir = f"/proc/{pid}/fd"
    for fd in os.listdir(fd_dir):
        try:
            target = os.readlink(os.path.join(fd_dir, fd))
        except OSError:
            continue
        if target.startswith(("socket:", "pipe:", "anon_inode:")):
            kind = target.split(":", 1)[0]
        else:
            kind = re.sub(r"-(wal|shm|journal)$", "", os.path.basename(target)) or target
        kinds[kind] = kinds.get(kind, 0) + 1
    return kinds

class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.latency = defaultdict(list)
        self.errors = defaultdict(lambda: defaultdict(int))

    def record(self, name, seconds, outcome):
        with self.lock:
            self.latency[name].append(seconds)
            if outcome != "ok":
                self.errors[name][outcome] += 1

    def summary(self):
        out = {}
        with self.lock:
            for name, values in sorted(self.latency.items()):
                ordered = sorted(values)

                def pct(p):
                    return round(ordered[min(len(ordered) - 1, int(p * len(ordered)))], 3)
                out[name] = {"count": len(values), "p50": pct(0.5), "p95": pct(0.95), "p99": pct(0.99),
                             "max": round(ordered[-1], 3), "errors": dict(self.errors.get(name, {}))}
        return out


class Server:
    """The CWA process under test: spawned here, or an existing one at --base-url."""

    def __init__(self, args, provider_url):
        self.args = args
        self.provider_url = provider_url
        self.proc = None
        self.log = None
        self.restarts = 0
        self.unexpected_exits = 0
        self.expected_down = False

    @property
    def base(self):
        return self.args.base_url or f"http://127.0.0.1:{self.args.port}"

    def pid(self):
        if self.proc:
            return self.proc.pid
        if self.args.pid_cmd:
            text = subprocess.run(self.args.pid_cmd, shell=True, capture_output=True, text=True).stdout.strip()
            return int(text.split()[0]) if text else None
        return None

    def start(self):
        if self.args.base_url:
            return
        env = dict(os.environ, CWA_SOAK_PROVIDER_URL=self.provider_url, CWA_SERVER=self.args.server)
        if self.args.provider_timeout:
            env["CWA_SOAK_PROVIDER_TIMEOUT"] = str(self.args.provider_timeout)
        self.log = open(os.path.join(self.args.out, "server.log"), "ab")
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(HERE, "serve.py"), "--data", self.data, "--library", self.library,
             "--port", str(self.args.port)], stdout=self.log, stderr=subprocess.STDOUT, cwd=REPO, env=env)

    def wait_ready(self, timeout=180):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc and self.proc.poll() is not None:
                raise RuntimeError(f"server exited with {self.proc.returncode}; see server.log")
            try:
                if requests.get(self.base + "/api/v1/auth/csrf", timeout=5).status_code == 200:
                    return time.monotonic()
            except requests.RequestException:
                pass
            time.sleep(0.5)
        raise RuntimeError("server did not come up")

    def kill9(self):
        pid = self.pid()
        if self.args.kill_cmd:
            subprocess.run(self.args.kill_cmd, shell=True)
        elif pid:
            os.kill(pid, signal.SIGKILL)
        if self.proc:
            self.proc.wait()

    def pids(self):
        """The server pid and all its descendants (gunicorn arbiter + workers)."""
        root = self.pid()
        if not root:
            return []
        found, queue = [], [root]
        while queue:
            pid = queue.pop()
            found.append(pid)
            try:
                for task in os.listdir(f"/proc/{pid}/task"):
                    with open(f"/proc/{pid}/task/{task}/children") as f:
                        queue.extend(int(c) for c in f.read().split())
            except OSError:
                pass
        return found

    def dump_stacks(self):
        for pid in self.pids():
            try:
                os.kill(pid, signal.SIGUSR1)
            except ProcessLookupError:
                pass

    def sample(self):
        """RSS, fds (with what they point at), threads and CPU of the server processes."""
        pids = self.pids()
        if not pids:
            return None
        total = {"rss_kb": 0, "fds": 0, "threads": 0, "cpu_seconds": 0.0}
        for pid in pids:
            try:
                with open(f"/proc/{pid}/status") as f:
                    total["rss_kb"] += next(int(line.split()[1]) for line in f if line.startswith("VmRSS"))
                kinds = fd_kinds(pid)
                total["fds"] += sum(kinds.values())
                for kind, n in kinds.items():
                    total.setdefault("fd_kinds", {})
                    total["fd_kinds"][kind] = total["fd_kinds"].get(kind, 0) + n
                total["threads"] += len(os.listdir(f"/proc/{pid}/task"))
                with open(f"/proc/{pid}/stat") as f:
                    fields = f.read().rsplit(")", 1)[1].split()
                total["cpu_seconds"] += (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
            except (OSError, StopIteration, IndexError, ValueError):
                continue
        total["cpu_seconds"] = round(total["cpu_seconds"], 2)
        total["processes"] = len(pids)
        total["t"] = round(time.monotonic(), 1)
        return total

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.log:
            self.log.close()


def login(base, user, password):
    s = requests.Session()
    token = s.get(base + "/api/v1/auth/csrf", timeout=30).json()["csrf_token"]
    r = s.post(base + "/api/v1/auth/login", json={"username": user, "password": password},
               headers={"X-CSRFToken": token}, timeout=30)
    r.raise_for_status()
    token = s.get(base + "/api/v1/auth/csrf", timeout=30).json()["csrf_token"]
    s.headers["X-CSRFToken"] = token
    return s


class Harness:
    def __init__(self, args):
        self.args = args
        self.stats = Stats()
        self.stop = threading.Event()
        self.acked = {}  # book_id -> marker of the last edit the server confirmed
        self.acked_lock = threading.Lock()
        self.freezes = []
        self.samples = []
        self.chaos = []
        self.rng = random.Random(args.seed)

    # One timed request; outcome is ok, http_<code>, timeout or error.
    def call(self, session, name, method, path, **kw):
        kw.setdefault("timeout", self.args.request_timeout)
        started = time.monotonic()
        try:
            r = session.request(method, self.server.base + path, **kw)
            if r.status_code == 400 and method != "GET" and isinstance(session, requests.Session):
                # Flask-WTF tokens expire after an hour and the 400 does not say so; every body
                # the harness sends is valid, so refresh the token and retry once.
                session.headers["X-CSRFToken"] = session.get(self.server.base + "/api/v1/auth/csrf",
                                                             timeout=30).json()["csrf_token"]
                self.stats.record("csrf_refresh", 0, "ok")
                r = session.request(method, self.server.base + path, **kw)
            outcome = "ok" if r.status_code < 400 else f"http_{r.status_code}"
        except requests.Timeout:
            r, outcome = None, "timeout"
        except (requests.RequestException, ValueError, KeyError):
            r, outcome = None, "error"
        self.stats.record(name, time.monotonic() - started, outcome)
        return r

    def session(self):
        while not self.stop.is_set():
            try:
                return login(self.server.base, self.args.user, self.args.password)
            except (requests.RequestException, KeyError, ValueError):
                time.sleep(2)
        return None

    def reader(self, n):
        rng = random.Random(self.args.seed * 100 + n)
        s = self.session()
        pages = [("api_books", "/api/v1/books?page={p}&per_page=60"),
                 ("api_book", "/api/v1/books/{b}"),
                 ("api_search", "/api/v1/search?q={w}"),
                 ("api_suggest", "/api/v1/search/suggest?kind=authors&q={w}"),
                 ("classic_index", "/"),
                 ("classic_book", "/book/{b}"),
                 ("opds_root", "/opds")]
        while s and not self.stop.is_set():
            name, path = rng.choice(pages)
            path = path.format(p=rng.randint(1, max(1, self.args.books // 60)), b=rng.randint(1, self.args.books),
                               w=rng.choice(soak_library.WORDS))
            extra = {"auth": (self.args.user, self.args.password)} if name.startswith("opds") else {}
            r = self.call(s, name, "GET", path, **extra)
            if r is not None and r.status_code == 401 and not extra:
                s = self.session()
            self.stop.wait(rng.uniform(0.05, 0.5))

    def editor(self, n):
        rng = random.Random(self.args.seed * 1000 + n)
        span = max(1, self.args.books // max(1, self.args.editors))
        first = n * span + 1
        s = self.session()
        counter = 0
        while s and not self.stop.is_set():
            book = rng.randint(first, first + span - 1)
            counter += 1
            marker = f"soak-{n}-{counter}"
            r = self.call(s, "api_edit", "PATCH", f"/api/v1/books/{book}",
                          json={"description": f"<p>{marker}</p>"})
            if r is not None and r.status_code == 200:
                with self.acked_lock:
                    self.acked[book] = marker
            elif r is not None and r.status_code == 401:
                s = self.session()
            self.stop.wait(rng.uniform(0.5, 2.0))

    def metadata_user(self, n):
        rng = random.Random(self.args.seed * 10000 + n)
        s = self.session()
        while s and not self.stop.is_set():
            r = self.call(s, "api_metadata_search", "POST", "/api/v1/metadata/search",
                          json={"query": rng.choice(soak_library.WORDS), "providers": ["soakfake"]})
            if r is not None and r.status_code == 401:
                s = self.session()
            self.stop.wait(rng.uniform(1, 4))

    def maintenance(self):
        s = self.session()
        token_file = self.args.internal_token_file or (
            os.path.join(self.server.data, "internal_token") if not self.args.base_url else None)
        jobs = [("internal_reconnect", self.args.reconnect_every), ("admin_reconnect", self.args.admin_reconnect_every),
                ("duplicate_scan", self.args.scan_every)]
        due = {name: time.monotonic() + every for name, every in jobs if every}
        while s and not self.stop.is_set():
            now = time.monotonic()
            for name, every in jobs:
                if not every or now < due[name]:
                    continue
                due[name] = now + every
                if name == "internal_reconnect":
                    if not (token_file and os.path.exists(token_file)):
                        # Never skip silently: a run that claims ingest reconnects must make them.
                        self.stats.record(name, 0, "skipped_no_token")
                        continue
                    with open(token_file) as f:
                        token = f.read().strip()
                    self.call(requests, name, "POST", "/cwa-internal/reconnect-db",
                              headers={"X-CWA-Internal-Token": token})
                elif name == "admin_reconnect":
                    self.call(s, name, "POST", "/api/v1/admin/maintenance/reconnect-db")
                elif name == "duplicate_scan":
                    self.call(s, name, "POST", "/api/v1/duplicates/scan", json={})
            self.stop.wait(1)

    def probe(self):
        freeze = None
        while not self.stop.is_set():
            started = time.monotonic()
            ok = False
            try:
                ok = requests.get(self.server.base + self.args.probe_path,
                                  timeout=self.args.freeze_seconds).status_code < 500
            except requests.RequestException:
                ok = False
            elapsed = time.monotonic() - started
            self.stats.record("probe", elapsed, "ok" if ok else "fail")
            down_expected = self.server.expected_down
            if not ok and not down_expected and freeze is None:
                freeze = {"start": round(started - self.t0, 1), "stack_dump": False}
                if elapsed >= self.args.freeze_seconds - 1:
                    self.server.dump_stacks()
                    freeze["stack_dump"] = True
                    print(f"  freeze at +{freeze['start']}s, stacks dumped to server.log", flush=True)
            elif ok and freeze is not None:
                freeze["end"] = round(time.monotonic() - self.t0, 1)
                freeze["seconds"] = round(freeze["end"] - freeze["start"], 1)
                self.freezes.append(freeze)
                freeze = None
            self.stop.wait(max(0.0, 2 - elapsed))
        if freeze is not None:
            freeze["end"] = None
            freeze["seconds"] = round(time.monotonic() - self.t0 - freeze["start"], 1)
            self.freezes.append(freeze)

    def sampler(self):
        while not self.stop.is_set():
            sample = self.server.sample()
            if sample:
                sample["t"] = round(time.monotonic() - self.t0, 1)
                self.samples.append(sample)
            proc = self.server.proc
            if proc and proc.poll() is not None and not self.server.expected_down:
                self.server.unexpected_exits += 1
                print(f"  server exited with {proc.returncode}; restarting", flush=True)
                self.server.start()
            self.stop.wait(10)

    def chaos_loop(self):
        while not self.stop.wait(self.args.chaos_every):
            self.server.expected_down = True
            killed = time.monotonic()
            self.server.kill9()
            self.server.start()
            try:
                ready = self.server.wait_ready()
                self.chaos.append({"at": round(killed - self.t0, 1), "recovery_seconds": round(ready - killed, 1)})
            except RuntimeError as exc:
                self.chaos.append({"at": round(killed - self.t0, 1), "error": str(exc)})
            self.server.restarts += 1
            self.server.expected_down = False

    def lost_writes(self, library):
        if not library:
            return None
        con = sqlite3.connect(f"file:{os.path.join(library, 'metadata.db')}?mode=ro", uri=True)
        lost = []
        with self.acked_lock:
            for book, marker in sorted(self.acked.items()):
                row = con.execute("SELECT text FROM comments WHERE book = ?", (book,)).fetchone()
                if not row or marker not in (row[0] or ""):
                    lost.append({"book": book, "expected": marker, "found": row[0] if row else None})
        con.close()
        return {"acknowledged": len(self.acked), "lost": lost}

    def run(self):
        args = self.args
        os.makedirs(args.out, exist_ok=True)
        fault = fault_server.make_server(args.provider_port, fault_server.parse_weights(args.weights),
                                         args.hang_seconds, args.seed)
        threading.Thread(target=fault.serve_forever, daemon=True).start()
        provider_url = f"http://127.0.0.1:{args.provider_port}"

        self.server = Server(args, provider_url)
        self.server.data = os.path.join(args.out, "data")
        self.server.library = os.path.join(args.out, "library")
        if not args.base_url:
            print(f"building {args.books} books ...", flush=True)
            soak_library.build(self.server.library, os.path.join(REPO, "empty_library"), args.books, args.seed)
        if not args.base_url:
            os.makedirs(self.server.data, exist_ok=True)
            os.environ["CWA_INTERNAL_TOKEN_FILE"] = os.path.join(self.server.data, "internal_token")
            sys.path.insert(0, os.path.join(REPO, "scripts"))
            from cwa_internal_auth import get_internal_token
            get_internal_token()  # the server reads the same file (serve.py sets the same path)
        self.server.start()
        self.server.wait_ready()
        print(f"server up at {self.server.base}; running {args.minutes} min", flush=True)

        self.t0 = time.monotonic()
        threads = [threading.Thread(target=self.probe), threading.Thread(target=self.sampler),
                   threading.Thread(target=self.maintenance)]
        threads += [threading.Thread(target=self.reader, args=(i,)) for i in range(args.readers)]
        threads += [threading.Thread(target=self.editor, args=(i,)) for i in range(args.editors)]
        threads += [threading.Thread(target=self.metadata_user, args=(i,)) for i in range(args.metadata_users)]
        if args.chaos_every:
            threads.append(threading.Thread(target=self.chaos_loop))
        for t in threads:
            t.daemon = True
            t.start()
        try:
            self.stop.wait(args.minutes * 60)
        except KeyboardInterrupt:
            pass
        self.stop.set()
        duration = time.monotonic() - self.t0
        # Give in-flight requests a moment, but never wait out a frozen server.
        for t in threads:
            t.join(timeout=5)

        for f in self.freezes:
            end = f["end"] if f["end"] is not None else duration
            inside = [x for x in self.samples if f["start"] <= x["t"] <= end]
            if len(inside) >= 2 and inside[-1]["t"] > inside[0]["t"]:
                f["server_cpu_percent"] = round(100 * (inside[-1]["cpu_seconds"] - inside[0]["cpu_seconds"])
                                                / (inside[-1]["t"] - inside[0]["t"]), 1)
        if self.freezes and self.freezes[-1].get("end") is None:
            self.server.dump_stacks()
            time.sleep(2)
        self.server.stop()
        try:
            behaviours = requests.get(provider_url + "/stats", timeout=5).json()
        except (requests.RequestException, ValueError):
            behaviours = None
        fault.shutdown()
        report = {
            "settings": {k: v for k, v in vars(args).items()},
            "duration_seconds": round(duration, 1),
            "freezes": self.freezes,
            "longest_unresponsive_seconds": max((f["seconds"] for f in self.freezes), default=0),
            "chaos": self.chaos,
            "unexpected_exits": self.server.unexpected_exits,
            "writes": self.lost_writes(None if args.base_url else self.server.library),
            "resources": {"first": self.samples[0] if self.samples else None,
                          "last": self.samples[-1] if self.samples else None,
                          "max_rss_kb": max((s["rss_kb"] for s in self.samples), default=None),
                          "max_fds": max((s["fds"] for s in self.samples), default=None),
                          "max_threads": max((s["threads"] for s in self.samples), default=None)},
            "fd_trend": fd_trend(self.samples),
            "samples": self.samples,
            "provider_behaviours": behaviours,
            "requests": self.stats.summary(),
        }
        with open(os.path.join(args.out, "report.json"), "w") as f:
            json.dump(report, f, indent=2)
        with open(os.path.join(args.out, "report.md"), "w") as f:
            f.write(render_markdown(report))
        failed = bool(self.freezes) or bool(report["unexpected_exits"]) or bool(
            report["writes"] and report["writes"]["lost"])
        print(render_markdown(report))
        return 1 if failed else 0


def fd_trend(samples):
    """Per fd kind: count in the first and last tenth of the run, and the maximum."""
    with_kinds = [x for x in samples if x.get("fd_kinds")]
    if len(with_kinds) < 2:
        return {}
    tenth = max(1, len(with_kinds) // 10)
    head, tail = with_kinds[:tenth], with_kinds[-tenth:]
    kinds = sorted({k for x in with_kinds for k in x["fd_kinds"]})
    mean = lambda xs, k: round(sum(x["fd_kinds"].get(k, 0) for x in xs) / len(xs), 1)
    return {k: {"start": mean(head, k), "end": mean(tail, k),
                "max": max(x["fd_kinds"].get(k, 0) for x in with_kinds)} for k in kinds}


def render_markdown(report):
    lines = ["# Soak report", ""]
    verdict = "PASS" if not report["freezes"] and not report["unexpected_exits"] and not (
        report["writes"] and report["writes"]["lost"]) else "FAIL"
    lines.append(f"**{verdict}** after {report['duration_seconds']} s")
    lines.append("")
    lines.append(f"- Freezes (no answer for {report['settings']['freeze_seconds']} s or more): {len(report['freezes'])}")
    lines.append(f"- Longest unresponsive stretch: {report['longest_unresponsive_seconds']} s")
    for f in report["freezes"]:
        end = f["end"] if f["end"] is not None else "never recovered"
        cpu = f" server CPU {f['server_cpu_percent']}%," if "server_cpu_percent" in f else ""
        lines.append(f"  - from +{f['start']} s to {end} ({f['seconds']} s),{cpu} stack dump: {f['stack_dump']}")
    lines.append(f"- Unexpected server exits: {report['unexpected_exits']}")
    if report["chaos"]:
        recoveries = [c["recovery_seconds"] for c in report["chaos"] if "recovery_seconds" in c]
        lines.append(f"- kill -9 restarts: {len(report['chaos'])}, median recovery "
                     f"{statistics.median(recoveries) if recoveries else 'n/a'} s")
    w = report["writes"]
    if w:
        lines.append(f"- Acknowledged edits: {w['acknowledged']}, lost: {len(w['lost'])}")
    r = report["resources"]
    if r["first"] and r["last"]:
        lines.append(f"- RSS {r['first']['rss_kb'] // 1024} MB -> {r['last']['rss_kb'] // 1024} MB "
                     f"(max {r['max_rss_kb'] // 1024}); fds {r['first']['fds']} -> {r['last']['fds']} "
                     f"(max {r['max_fds']}); threads max {r['max_threads']}")
    trend = report.get("fd_trend") or {}
    if trend:
        lines.append("- Open fds by kind (mean of first -> last tenth, max): " + ", ".join(
            f"{k} {v['start']} -> {v['end']} ({v['max']})"
            for k, v in sorted(trend.items(), key=lambda kv: -kv[1]["max"]) if v["max"] >= 2))
    if report["provider_behaviours"]:
        lines.append("- Fake provider answers: " + ", ".join(
            f"{k} {v}" for k, v in sorted(report["provider_behaviours"].items())))
    lines += ["", "| Request | Count | p50 s | p95 s | p99 s | max s | Errors |", "|---|---|---|---|---|---|---|"]
    for name, s in report["requests"].items():
        errors = ", ".join(f"{k} {v}" for k, v in sorted(s["errors"].items())) or "0"
        lines.append(f"| {name} | {s['count']} | {s['p50']} | {s['p95']} | {s['p99']} | {s['max']} | {errors} |")
    return "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True, help="working folder: library, data, server.log, report")
    p.add_argument("--books", type=int, default=20000)
    p.add_argument("--minutes", type=float, default=30)
    p.add_argument("--readers", type=int, default=8)
    p.add_argument("--editors", type=int, default=2)
    p.add_argument("--metadata-users", type=int, default=2)
    p.add_argument("--reconnect-every", type=float, default=20, help="internal reconnect-db, as after each ingest")
    p.add_argument("--admin-reconnect-every", type=float, default=0)
    p.add_argument("--scan-every", type=float, default=120)
    p.add_argument("--chaos-every", type=float, default=0, help="kill -9 the server every N s (0 = off)")
    p.add_argument("--freeze-seconds", type=float, default=60)
    p.add_argument("--request-timeout", type=float, default=120)
    p.add_argument("--probe-path", default="/api/v1/auth/csrf")
    p.add_argument("--server", choices=("gunicorn", "gevent"), default="gunicorn",
                   help="gunicorn + uvicorn (5.0 default) or the old gevent server")
    p.add_argument("--port", type=int, default=8099)
    p.add_argument("--provider-port", type=int, default=8098)
    p.add_argument("--provider-timeout", type=float, default=0, help="0 = no timeout, like some real providers")
    p.add_argument("--weights", default=fault_server.DEFAULT_WEIGHTS)
    p.add_argument("--hang-seconds", type=float, default=600)
    p.add_argument("--user", default="admin")
    p.add_argument("--password", default="admin123")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--base-url", help="test a server that is already running (e.g. the container)")
    p.add_argument("--internal-token-file", help="with --base-url: the server's internal token file, so "
                                                    "ingest-style reconnects can be sent")
    p.add_argument("--pid-cmd", help="with --base-url: shell command printing the server pid")
    p.add_argument("--kill-cmd", help="with --base-url: shell command that kill -9s the server")
    args = p.parse_args()
    args.out = os.path.abspath(args.out)
    sys.exit(Harness(args).run())


if __name__ == "__main__":
    main()
