# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""User Calibre plugins during ingest, against real Calibre in a CWA container.

Uses only the harmless plugins and synthetic books from
tests/fixtures/calibre_test_plugins.py. Two containers are started:

* ``plain``: plugin zips dropped in, CWA_CALIBRE_PLUGINS unset, so nothing is
  registered and a still-locked EPUB is imported with a warning;
* ``managed``: CWA_CALIBRE_PLUGINS=true and CWA_INGEST_REJECT_DRM=true, so the
  zips are registered at startup and run during ingest, and a still-locked EPUB
  is refused.

The image comes from CWA_TEST_IMAGE (default ``cwa-plugin-overlay:local``) and is
never pulled; the tests skip when Docker or the image is missing. Containers
are named ``cwa-plugin-tests-*``, publish no ports and use temp dirs only.
Startup can take a few minutes; CWA_PLUGIN_TEST_START_TIMEOUT (seconds)
raises the wait. CWA_PLUGIN_TEST_MOUNT_SCRIPTS=true mounts this checkout's
scripts/calibre_plugins.py and scripts/ingest_processor.py over the image's.

    CWA_TEST_IMAGE=cwa-plugin-overlay:local pytest tests/integration/test_calibre_plugins_docker.py
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

pytestmark = [pytest.mark.docker_integration, pytest.mark.slow]

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests" / "fixtures"))
import calibre_test_plugins as kit  # noqa: E402

IMAGE = os.getenv("CWA_TEST_IMAGE", "cwa-plugin-overlay:local")
START_TIMEOUT = int(os.getenv("CWA_PLUGIN_TEST_START_TIMEOUT", "420"))
INGEST_TIMEOUT = 300
# Run this checkout's plugin and ingest scripts instead of the image's copies,
# to test a change without rebuilding the image.
MOUNT_SCRIPTS = os.getenv("CWA_PLUGIN_TEST_MOUNT_SCRIPTS", "").lower() in ("1", "true", "yes")
READY_LINE = "[cwa-ingest-service] Watching folder: /cwa-book-ingest"
PROBE, FAKE_ACSM = kit.PROBE_PLUGIN_NAME, kit.FAKE_ACSM_PLUGIN_NAME


def _docker(*args, check=True, timeout=120):
    return subprocess.run(["docker", *args], capture_output=True, text=True, errors="replace",
                          check=check, timeout=timeout)


def _image_available() -> str | None:
    """None when usable, else the reason to skip."""
    if shutil.which("docker") is None:
        return "docker is not installed"
    try:
        if _docker("info", check=False, timeout=30).returncode != 0:
            return "docker daemon is not reachable"
        if _docker("image", "inspect", IMAGE, check=False, timeout=30).returncode != 0:
            return f"image {IMAGE} is not available locally (set CWA_TEST_IMAGE)"
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"docker is not usable: {e}"
    return None


class CwaContainer:
    """One CWA container with bind-mounted temp dirs, driven through its logs."""

    def __init__(self, role: str, root: Path, env: dict):
        self.name = f"cwa-plugin-tests-{role}-{uuid.uuid4().hex[:8]}"
        self.config, self.ingest, self.library = root / "config", root / "ingest", root / "library"
        self.calibre = self.config / ".config" / "calibre"
        for d in (self.calibre / "plugins", self.ingest, self.library):
            d.mkdir(parents=True, exist_ok=True)
        self.env = {"PUID": str(os.getuid()), "PGID": str(os.getgid()), "TZ": "UTC",
                    "NETWORK_SHARE_MODE": "false", **env}

    # --- lifecycle ------------------------------------------------------------

    def start(self):
        args = ["run", "-d", "--name", self.name]
        for k, v in self.env.items():
            args += ["-e", f"{k}={v}"]
        args += ["-v", f"{self.config}:/config", "-v", f"{self.ingest}:/cwa-book-ingest",
                 "-v", f"{self.library}:/calibre-library"]
        if MOUNT_SCRIPTS:
            for script in ("calibre_plugins.py", "ingest_processor.py"):
                args += ["-v", f"{REPO / 'scripts' / script}:/app/calibre-web-automated/scripts/{script}:ro"]
        args.append(IMAGE)
        _docker(*args)
        self.wait_ready(1)

    def restart(self):
        boots = self.logs().count(READY_LINE)
        _docker("restart", "-t", "30", self.name, timeout=180)
        self.wait_ready(boots + 1)

    def remove(self):
        _docker("rm", "-f", self.name, check=False)

    def wait_ready(self, boots: int):
        """Wait until the ingest service has started `boots` times and logged its plugin report.

        Both containers here have plugins set up, so every start prints a report
        that begins with the config-dir line. Files dropped before the watcher is up
        are still picked up by its startup sweep.
        """
        def ready(text):
            parts = text.split(READY_LINE)
            return len(parts) > boots and "[calibre-plugins] Calibre config dir:" in parts[boots]
        self.wait_for(ready, START_TIMEOUT, f"ingest service start #{boots}")
        time.sleep(3)  # the rest of the report is printed by the same process right after

    # --- observation ------------------------------------------------------------

    def logs(self) -> str:
        # One pipe for both streams keeps Calibre's stderr next to the ingest lines.
        r = subprocess.run(["docker", "logs", self.name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace", timeout=120)
        return r.stdout

    def wait_for(self, predicate, timeout, what):
        deadline = time.monotonic() + timeout
        while True:
            text = self.logs()
            if predicate(text):
                return text
            if time.monotonic() > deadline:
                pytest.fail(f"Timed out after {timeout}s waiting for {what} in {self.name}. "
                            f"Log tail:\n{text[-4000:]}")
            time.sleep(2)

    def boot_log(self, boot: int) -> str:
        """Log text of the ingest service's `boot`-th start (1-based) up to the next one."""
        return self.logs().split(READY_LINE)[boot].split(READY_LINE)[0]

    def exec(self, *cmd, user="abc", env=None):
        args = ["exec", "-u", user]
        for k, v in (env or {}).items():
            args += ["-e", f"{k}={v}"]
        return _docker(*args, self.name, *cmd, check=False, timeout=180)

    def calibre_plugins(self, code: str) -> str:
        """Run Python against scripts/calibre_plugins.py inside the container, as abc."""
        r = self.exec("python3", "-c",
                      "import sys; sys.path.insert(0, '/app/calibre-web-automated/scripts')\n"
                      "import calibre_plugins\n" + code,
                      env={"CWA_CALIBRE_PLUGINS": self.env.get("CWA_CALIBRE_PLUGINS", "")})
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def ingest_file(self, src: Path) -> tuple[bool, str]:
        """Drop src into the ingest dir; return (processed without error, its log section)."""
        name = src.name
        done = re.compile(r"\[cwa-ingest-service\] (Successfully processed:|Error processing) "
                          + re.escape(f"/cwa-book-ingest/{name}"))
        shutil.copyfile(src, self.ingest / name)
        text = self.wait_for(done.search, INGEST_TIMEOUT, f"ingest of {name}")
        start = text.rfind(f"New file detected - /cwa-book-ingest/{name}")
        match = list(done.finditer(text))[-1]
        return match.group(1) == "Successfully processed:", text[max(start, 0):match.end()]

    def books(self) -> dict:
        """{title: [formats]} from the library's metadata.db."""
        db = self.library / "metadata.db"
        if not db.exists():
            return {}
        with sqlite3.connect(db, timeout=30) as con:
            rows = con.execute("SELECT b.title, d.format FROM books b LEFT JOIN data d ON d.book = b.id").fetchall()
        out: dict = {}
        for title, fmt in rows:
            out.setdefault(title, [])
            if fmt:
                out[title].append(fmt)
        return out

    def library_files(self) -> list[str]:
        return sorted(str(p.relative_to(self.library)) for p in self.library.rglob("*") if p.is_file())

    def failed(self) -> list[str]:
        d = self.config / "processed_books" / "failed"
        return sorted(p.name for p in d.iterdir()) if d.exists() else []


@pytest.fixture(scope="module")
def docker_ready():
    reason = _image_available()
    if reason:
        pytest.skip(reason)


@pytest.fixture(scope="module")
def books(tmp_path_factory):
    d = tmp_path_factory.mktemp("plugin-books")
    kit.write_epub(str(d / "Probe Book.epub"), "Probe Book")
    kit.write_epub(str(d / "Locked Book.epub"), "Locked Book", locked=True)
    kit.write_epub(str(d / "Plain Locked Book.epub"), "Plain Locked Book", locked=True)
    kit.write_fake_acsm(d / "Fake Loan.acsm", "Fake Loan Book")
    kit.write_fake_acsm(d / "Unloaded Loan.acsm", "Unloaded Loan Book")
    return d


def _container(tmp_path_factory, role, env, setup):
    c = CwaContainer(role, tmp_path_factory.mktemp(f"cwa-plugin-{role}"), env)
    setup(c)
    try:
        c.start()
        yield c
    finally:
        if os.getenv("CWA_PLUGIN_TEST_KEEP_LOGS"):
            print(c.logs())
        c.remove()


@pytest.fixture(scope="module")
def plain(docker_ready, tmp_path_factory):
    """Plugin zips dropped in, but CWA_CALIBRE_PLUGINS is off."""
    def setup(c):
        kit.build_probe_plugin(c.calibre / "plugins")
        kit.build_fake_acsm_plugin(c.calibre / "plugins")
    yield from _container(tmp_path_factory, "plain", {}, setup)


SECRET = f"cwa-test-secret-{uuid.uuid4().hex}"


@pytest.fixture(scope="module")
def managed(docker_ready, tmp_path_factory):
    """CWA_CALIBRE_PLUGINS=true, CWA_INGEST_REJECT_DRM=true, one zip dropped under another name."""
    def setup(c):
        plugins = c.calibre / "plugins"
        kit.build_probe_plugin(plugins).rename(plugins / "probe-v1.zip")
        kit.build_fake_acsm_plugin(plugins)
        # Settings a real plugin keeps here (keys, account data) must never reach the log.
        (c.calibre / "customize.py.json").write_text(json.dumps(
            {"plugin_customization": {PROBE: SECRET, FAKE_ACSM: SECRET}}))
    yield from _container(tmp_path_factory, "managed",
                          {"CWA_CALIBRE_PLUGINS": "true", "CWA_INGEST_REJECT_DRM": "true"}, setup)


# --- opt-in off ---------------------------------------------------------------

class TestWithoutOptIn:
    def test_dropped_zips_are_not_registered_and_the_log_says_so(self, plain):
        boot = plain.boot_log(1)
        assert (f"[calibre-plugins] WARN: not registered, Calibre will not load: {FAKE_ACSM}, {PROBE}"
                in boot)
        assert "Registered" not in boot
        assert sorted(p.name for p in (plain.calibre / "plugins").iterdir()) == \
            [f"{FAKE_ACSM}.zip", f"{PROBE}.zip"]
        customize = plain.calibre / "customize.py.json"
        if customize.exists():  # Calibre may write defaults, never these plugins
            assert not json.loads(customize.read_text()).get("plugins")

    def test_locked_epub_is_imported_with_a_warning(self, plain, books):
        ok, section = plain.ingest_file(books / "Plain Locked Book.epub")
        assert ok, section
        assert re.search(r"WARN: Plain Locked Book\.epub was imported .*still DRM-protected: EPUB \(Adobe ADEPT\)",
                         section)
        assert "Set CWA_INGEST_REJECT_DRM=true" in section
        assert "Skipping kindle-epub-fixer: Plain Locked Book.epub is encrypted" in section
        assert "EPUB" in plain.books().get("Plain Locked Book", [])
        assert "Plain Locked Book.epub" not in plain.failed()
        # The probe zip sits in plugins/ but was never registered, so Calibre never ran it.
        assert not (plain.calibre / "cwa-test-probe.log").exists()


# --- opt-in on ----------------------------------------------------------------

class TestWithOptIn:
    def test_dropped_zips_are_registered_at_startup(self, managed):
        boot = managed.boot_log(1)
        assert f"[calibre-plugins] Registered {PROBE} from probe-v1.zip" in boot
        assert f"[calibre-plugins] Registered {FAKE_ACSM} from {FAKE_ACSM}.zip" in boot
        assert f"[calibre-plugins]   {PROBE}: enabled" in boot
        assert f"[calibre-plugins]   {FAKE_ACSM}: enabled" in boot
        assert "not registered" not in boot
        # Calibre stored the renamed zip as "<name>.zip"; the identical drop-in is gone.
        assert sorted(p.name for p in (managed.calibre / "plugins").iterdir()) == \
            [f"{FAKE_ACSM}.zip", f"{PROBE}.zip"]
        data = json.loads((managed.calibre / "customize.py.json").read_text())
        assert sorted(data["plugins"]) == [FAKE_ACSM, PROBE]
        assert data["plugin_customization"][PROBE] == SECRET  # registration kept the settings

    def test_real_calibre_lists_the_plugins(self, managed):
        out = managed.calibre_plugins("import json; print(json.dumps(calibre_plugins.list_user_plugins()))")
        plugins = {p["name"]: p for p in json.loads(out.strip().splitlines()[-1])}
        assert sorted(plugins) == [FAKE_ACSM, PROBE]
        assert plugins[PROBE]["file_types"] == ["epub"]
        assert plugins[FAKE_ACSM]["file_types"] == ["acsm"]
        for p in plugins.values():
            assert p["version"] == "1.0.0" and p["enabled"] and not p.get("load_error")
        assert SECRET not in out

    def test_epub_ingest_runs_the_probe_plugin(self, managed, books):
        ok, section = managed.ingest_file(books / "Probe Book.epub")
        assert ok, section
        assert "called Probe Book.epub" in (managed.calibre / "cwa-test-probe.log").read_text()
        assert "EPUB" in managed.books().get("Probe Book", [])

    def test_fake_acsm_is_fulfilled_into_an_epub(self, managed, books):
        ok, section = managed.ingest_file(books / "Fake Loan.acsm")
        assert ok, section
        assert managed.books().get("Fake Loan Book") == ["EPUB"]
        assert "Fake Loan.acsm" not in managed.failed()

    def test_locked_epub_is_refused(self, managed, books):
        before = managed.library_files()
        ok, section = managed.ingest_file(books / "Locked Book.epub")
        assert not ok, section  # main() exits 1, so the service does not log a success
        assert "Locked Book.epub is still DRM-protected (EPUB (Adobe ADEPT))" in section
        assert "removed it from the library" in section
        assert "Added Locked Book to Calibre database" not in section
        assert "Locked Book" not in managed.books()
        assert not [p for p in managed.library_files() if "Locked Book" in p]
        # --permanent: no copy in Calibre's trash either (it may leave empty .caltrash dirs).
        assert set(managed.library_files()) - set(before) <= {"metadata.db-shm", "metadata.db-wal"}
        assert "Locked Book.epub" in managed.failed()

    def test_acsm_without_a_loaded_plugin_is_explained_and_kept(self, managed, books):
        # The admin page's code path: calibre-customize --disable-plugin=NAME with the
        # config dir pinned by env (no HOME=/config here).
        managed.calibre_plugins(f"calibre_plugins.set_plugin_enabled({FAKE_ACSM!r}, False)")
        out = managed.calibre_plugins("import json; print(json.dumps(calibre_plugins.list_user_plugins()))")
        states = {p["name"]: p["enabled"] for p in json.loads(out.strip().splitlines()[-1])}
        assert states == {FAKE_ACSM: False, PROBE: True}

        ok, section = managed.ingest_file(books / "Unloaded Loan.acsm")
        # Calibre's own error is shown too (stderr, so it may interleave past this section).
        assert "ValueError: No plugin to handle input format: acsm" in managed.logs()
        assert "ACSM files are Adobe loan tokens, not books" in section
        assert "Kept the original Unloaded Loan.acsm in processed_books/failed" in section
        assert "Unloaded Loan Book" not in managed.books()
        assert "Unloaded Loan.acsm" in managed.failed()
        assert not (managed.ingest / "Unloaded Loan.acsm").exists()

    def test_restart_registers_nothing_again(self, managed):
        before = sorted(p.name for p in (managed.calibre / "plugins").iterdir())
        managed.restart()
        boot = managed.boot_log(2)
        assert "[calibre-plugins] Registered" not in boot
        assert f"[calibre-plugins]   {PROBE}: enabled" in boot
        assert f"[calibre-plugins]   {FAKE_ACSM}: disabled" in boot  # the disable survived
        assert sorted(p.name for p in (managed.calibre / "plugins").iterdir()) == before

    def test_plugin_settings_never_reach_the_log(self, managed):
        assert SECRET in (managed.calibre / "customize.py.json").read_text()
        assert SECRET not in managed.logs()
