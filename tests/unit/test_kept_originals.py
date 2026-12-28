# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The originals folder: books are imported once, as copies, and its files never change."""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_ingest_batch as ib  # noqa: E402
import cwa_ingest_jobs as ij  # noqa: E402
import kept_originals as ko  # noqa: E402
from cwa_db import CWA_DB  # noqa: E402

pytestmark = pytest.mark.unit


class Env:
    def __init__(self, tmp):
        self.tmp = tmp
        self.originals, self.ingest, self.library, self.config, self.run = (
            tmp / d for d in ("originals", "ingest", "library", "config", "run"))
        for d in (self.originals, self.ingest, self.library, self.config, self.run):
            d.mkdir()
        self.ignored = []

    def open(self):
        CWA_DB().close()
        self.store = ko.Store()
        self.copier = ko.Copier(self.store, str(self.originals), str(self.ingest), ij.is_supported,
                                lambda: self.ignored)

    def book(self, name, data=None, folder=None):
        p = (folder or self.originals) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(name.encode() if data is None else data)
        return p

    def round(self, restart=False):
        """One scan and its copies. Returns what arrived in the ingest folder."""
        time.sleep(0.01)     # past CWA_ORIGINALS_SETTLE, whatever the file system's clock tick
        if restart:
            self.store.con.close()
            self.open()
            self.copier.finish_interrupted()
        self.copier.settle_waiting()
        ko._drain(threading.Event(), self.store, self.copier, self.copier.scan())
        return self.arrived()

    def arrived(self):
        return sorted(str(p.relative_to(self.ingest)) for p in self.ingest.rglob("*")
                      if p.is_file() and not p.name.endswith(".cwa.json"))

    def ingest_all(self):
        """What ingest does with the files: takes them away."""
        for p in list(self.ingest.rglob("*")):
            if p.is_file():
                p.unlink()

    def status(self, name):
        return self.store.rows()[name]["status"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = Env(tmp_path)
    for k, v in {"CWA_CONFIG_DIR": e.config, "CWA_INGEST_DIR": e.ingest, "CWA_LIBRARY_DIR": e.library,
                 "CWA_ORIGINALS_DIR": e.originals, "CWA_RUNTIME_DIR": e.run,
                 "CWA_ORIGINALS_SETTLE": "0.001", "CWA_ORIGINALS_INTERVAL": "0.1"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    e.open()
    e.store.set_mode(ko.ON)
    yield e
    e.store.con.close()


def _state(folder):
    return {str(p.relative_to(folder)): (p.lstat().st_mtime_ns, p.lstat().st_mode, p.lstat().st_uid,
                                         p.lstat().st_ino, p.read_bytes() if p.is_file() else None)
            for p in folder.rglob("*")}


# ── importing once ────────────────────────────────────────────────────────
def test_a_book_is_copied_once_and_the_original_is_untouched(env):
    env.book("Author/Title/book.epub")
    before = _state(env.originals)
    assert env.round() == ["Author/Title/book.epub"]
    manifest = env.ingest / "Author/Title/book.epub.cwa.json"
    assert json.loads(manifest.read_text()) == {"action": "import", "kept_original": True}
    assert ib.import_manifest(str(manifest)[:-len(".cwa.json")])["kept_original"] is True
    assert env.round() == ["Author/Title/book.epub"]      # still waiting: not copied again
    env.ingest_all()
    assert env.round() == []
    assert env.round(restart=True) == []
    assert list(env.ingest.iterdir()) == []                # the subfolders it needed are gone
    assert _state(env.originals) == before


def test_a_read_only_folder_works(env):
    p = env.book("sub/book.epub")
    p.chmod(0o444)
    p.parent.chmod(0o555)
    try:
        assert env.round() == ["sub/book.epub"]
        assert os.access(env.ingest / "sub/book.epub", os.W_OK)
    finally:
        p.parent.chmod(0o755)


def test_moved_and_renamed_files_are_recognised(env):
    p = env.book("book.epub")
    env.round()
    env.ingest_all()
    (env.originals / "Sorted").mkdir()
    p.rename(env.originals / "Sorted" / "Better name.epub")
    assert env.round() == []
    assert list(env.store.rows()) == ["Sorted/Better name.epub"]


def test_a_second_copy_of_the_same_file_is_not_imported(env):
    env.book("a.epub", b"same bytes")
    env.round()
    env.ingest_all()
    env.book("b.epub", b"same bytes")
    env.book("c.epub", b"diff bytes")        # same size, another book
    assert env.round() == ["c.epub"]
    assert env.status("b.epub") == ko.SAME


def test_a_changed_file_is_listed_and_left_alone(env):
    p = env.book("book.epub", b"first")
    env.round()
    env.ingest_all()
    p.write_bytes(b"second edition")
    assert env.round() == []
    assert env.status("book.epub") == ko.CHANGED
    p.write_bytes(b"first")
    env.round()
    assert env.status("book.epub") == ko.IMPORTED


def test_a_new_date_alone_is_not_a_change(env):
    p = env.book("book.epub")
    env.round()
    env.ingest_all()
    os.utime(p, (1_000_000, 1_000_000))
    assert env.round() == []
    assert env.status("book.epub") == ko.IMPORTED


def test_import_again(env):
    env.book("book.epub")
    env.round()
    env.ingest_all()
    assert env.store.request_again("book.epub")
    assert env.round() == ["book.epub"]
    env.ingest_all()
    assert env.round() == []
    assert not env.store.request_again("unknown.epub")


@pytest.mark.parametrize("left", ["book.pdf", "book.epub", "20261223_071500_safety_timeout_book.pdf"])
def test_a_failed_import_is_listed_as_failed(env, left):
    failed = env.config / "processed_books" / "failed"
    failed.mkdir(parents=True)
    env.book(left, b"an older failure", folder=failed)
    os.utime(failed / left, (1_000_000, 1_000_000))
    env.book("book.pdf")
    env.round()
    env.ingest_all()
    env.round()
    assert env.status("book.pdf") == ko.IMPORTED
    env.store.request_again("book.pdf")
    env.round()
    env.ingest_all()
    env.book(left, b"this failure", folder=failed)
    assert env.round() == []
    assert env.status("book.pdf") == ko.FAILED



def test_a_failure_right_after_the_copy_counts(env):
    # The file system's clock runs a few ms behind: the failed file can look older than the copy.
    failed = env.config / "processed_books" / "failed"
    failed.mkdir(parents=True)
    env.book("book.pdf")
    env.round()
    env.ingest_all()
    copied = env.store.con.execute("SELECT CAST(strftime('%s', seen_at) AS INTEGER) FROM cwa_kept_originals").fetchone()[0]
    p = env.book("book.pdf", folder=failed)
    os.utime(p, (copied - 0.004, copied - 0.004))
    env.round()
    assert env.status("book.pdf") == ko.FAILED

# ── the first look at a folder ────────────────────────────────────────────
def test_a_folder_with_books_waits_for_an_answer(env):
    env.store.con.execute("DELETE FROM cwa_kept_originals_state")
    env.book("old.epub")
    assert env.round() == [] and env.store.mode() == ko.ASK
    env.store.set_mode(ko.ON)
    assert env.round() == ["old.epub"]


def test_new_books_only(env):
    env.store.con.execute("DELETE FROM cwa_kept_originals_state")
    old = env.book("old.epub")
    env.round()
    env.store.set_mode(ko.BASELINE)
    assert env.round() == [] and env.store.mode() == ko.ON
    env.book("new.epub")
    assert env.round() == ["new.epub"]
    old.rename(env.originals / "old renamed.epub")   # hashed since, so still known
    assert env.round() == ["new.epub"]


def test_an_empty_folder_starts_importing_by_itself(env):
    env.store.con.execute("DELETE FROM cwa_kept_originals_state")
    env.round()
    env.book("first.epub")
    assert env.round() == ["first.epub"]


def test_paused(env):
    env.store.set_mode(ko.PAUSED)
    env.book("book.epub")
    assert env.round() == []


# ── what is not a finished book ───────────────────────────────────────────
def test_files_still_being_written_wait(env, monkeypatch):
    monkeypatch.setenv("CWA_ORIGINALS_SETTLE", "30")
    env.book("book.epub")
    assert env.round() == []
    monkeypatch.setenv("CWA_ORIGINALS_SETTLE", "0.001")
    time.sleep(0.01)
    assert env.round() == ["book.epub"]


def test_a_clock_that_runs_ahead_does_not_block_a_file(env, monkeypatch):
    p = env.book("book.epub")
    ahead = time.time() + 3600
    os.utime(p, (ahead, ahead))
    monkeypatch.setenv("CWA_ORIGINALS_SETTLE", "0.05")
    assert env.round() == []
    time.sleep(0.06)
    assert env.round() == ["book.epub"]


def test_an_original_that_changes_during_the_copy_is_tried_again(env, monkeypatch):
    p = env.book("book.epub", b"half")
    real = ko.shutil.disk_usage

    def grow(path):
        p.write_bytes(b"half and the rest")
        return real(path)

    monkeypatch.setattr(ko.shutil, "disk_usage", grow)
    with pytest.raises(ko.Unstable):
        env.copier.take("book.epub")
    assert list(env.ingest.iterdir()) == [] and env.store.rows() == {}
    monkeypatch.setattr(ko.shutil, "disk_usage", real)
    env.round()
    assert (env.ingest / "book.epub").read_bytes() == b"half and the rest"


def test_hidden_empty_unsupported_and_ignored_files_are_left_out(env):
    env.ignored = ["pdf", "FBZ"]
    for name in (".stversions/old.epub", ".hidden.epub", "notes.nfo", "book.epub.part", "cover.jpg",
                 "book.pdf", "story.fb2.zip", "._mac.epub"):
        env.book(name)
    env.book("empty.epub", b"")
    os.mkfifo(env.originals / "pipe.epub")
    env.book("good.epub")
    assert env.round() == ["good.epub"]
    env.ignored = []            # not recorded, so taking a format back in picks them up
    assert env.round() == ["book.pdf", "good.epub", "story.fb2.zip"]


def test_names_cwa_db_cannot_hold_are_counted_not_fatal(env):
    fd = os.open(os.fsencode(env.originals) + b"/bad\xff.epub", os.O_CREAT | os.O_WRONLY)
    os.write(fd, b"x")
    os.close(fd)
    env.book("good.epub")
    assert env.round() == ["good.epub"]
    assert env.copier.unreadable == 1


def test_long_names_are_shortened_in_the_copy_only(env):
    name = "ü" * 122 + ".epub"
    env.book(name)
    (copy,) = env.round()
    assert copy.endswith(".epub") and len(copy.encode()) <= ko.MAX_STEM_BYTES + 5
    assert env.status(name) == ko.IMPORTED


# ── the ingest folder ─────────────────────────────────────────────────────
def test_never_overwrites_a_file_waiting_in_the_ingest_folder(env):
    env.book("book.epub", b"mine")
    env.book("book.epub", b"dropped by hand", folder=env.ingest)
    env.round()
    assert (env.ingest / "book.epub").read_bytes() == b"dropped by hand"
    env.ingest_all()
    env.round()
    assert (env.ingest / "book.epub").read_bytes() == b"mine"


def test_no_more_than_the_limit_waits_at_once(env, monkeypatch):
    monkeypatch.setattr(ko, "MAX_WAITING", 3)
    for i in range(8):
        env.book(f"{i}.epub")
    stop, most = threading.Event(), []

    def wait(_seconds):
        most.append(len(env.arrived()))
        env.ingest_all()

    monkeypatch.setattr(stop, "wait", wait)
    time.sleep(0.01)
    ko._drain(stop, env.store, env.copier, env.copier.scan())
    assert max(most) == 3
    assert len(env.store.rows()) == 8


def test_a_full_disk_stops_the_round_and_leaves_nothing_behind(env, monkeypatch):
    env.book("sub/book.epub")
    usage = shutil._ntuple_diskusage(100, 100, 0)
    monkeypatch.setattr(ko.shutil, "disk_usage", lambda _p: usage)
    time.sleep(0.01)
    assert ko._drain(threading.Event(), env.store, env.copier, env.copier.scan()) == "no_space"
    assert list(env.ingest.iterdir()) == [] and env.store.rows() == {}


def test_a_crash_before_the_rename_neither_loses_nor_repeats_the_book(env, monkeypatch):
    env.book("book.epub")

    def crash(*_a):
        raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(ko.os, "rename", crash)
        with pytest.raises(KeyboardInterrupt):
            env.round()
    assert env.arrived() == ["book.epub.uploading"]
    assert env.round(restart=True) == ["book.epub"]
    env.ingest_all()
    assert env.round(restart=True) == []


def test_a_copy_is_on_disk_before_it_counts_as_imported(env, monkeypatch):
    """Btrfs and XFS can leave a file empty that was renamed shortly before a power cut."""
    env.book("book.epub")
    known = []
    fsync = os.fsync
    monkeypatch.setattr(ko.os, "fsync", lambda fd: (known.append((os.fstat(fd).st_size, env.store.rows())), fsync(fd)))
    assert env.round() == ["book.epub"]
    assert known == [((env.ingest / "book.epub").stat().st_size, {})]


def test_the_per_file_import_backs_up_only_failures_of_a_kept_original(env, monkeypatch):
    import ingest_processor as ip
    kinds = {k: str(env.tmp / k) for k in ("imported", "converted", "failed")}
    monkeypatch.setattr(ip, "backup_destinations", kinds)
    nbp = ip.NewBookProcessor.__new__(ip.NewBookProcessor)
    nbp.kept_original = True
    book = env.book("book.pdf")
    for kind in kinds:
        nbp.backup(str(book), backup_type=kind)
    assert [k for k in kinds if os.path.exists(kinds[k])] == ["failed"]


# ── folders it must refuse ────────────────────────────────────────────────
@pytest.mark.parametrize("where", ["ingest", "library", "config", "ingest/sub", "."])
def test_refuses_a_folder_cwa_writes_to(env, monkeypatch, where):
    folder = env.tmp / where
    folder.mkdir(exist_ok=True)
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(folder))
    assert ko.folder_problem().startswith("overlaps:")


def test_folder_problem_missing_and_symlinked(env, monkeypatch):
    assert ko.folder_problem() is None
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(env.tmp / "nope"))
    assert ko.folder_problem() == "missing"
    (env.tmp / "link").symlink_to(env.library)
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(env.tmp / "link"))
    assert ko.folder_problem().startswith("overlaps:")


@pytest.fixture
def default(env, monkeypatch):
    """No folder set or mounted: CWA's own one below the config folder."""
    monkeypatch.delenv("CWA_ORIGINALS_DIR")
    monkeypatch.setattr(ko.paths, "DEFAULT_ORIGINALS_DIR", str(env.tmp / "mount"))
    return env.config / "originals"


def test_the_default_folder_is_created_and_allowed(env, default):
    assert ko.paths.originals_dir() == str(default)
    assert ko.folder_problem() == "missing"
    ko.create_default(ko.paths.originals_dir())
    assert ko.folder_problem() is None


def test_a_mounted_folder_wins_over_the_default(env, default):
    (env.tmp / "mount").mkdir()
    assert ko.paths.originals_dir() == str(env.tmp / "mount")


def test_only_the_default_folder_is_created(env, monkeypatch):
    missing = env.tmp / "not-mounted"
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(missing))
    ko.create_default(ko.paths.originals_dir())
    assert not missing.exists()


def test_a_default_folder_that_cannot_be_created_is_reported(env, default):
    env.config.joinpath("originals").write_text("a file is in the way")
    ko.create_default(ko.paths.originals_dir())
    assert ko.folder_problem() == "missing"


def test_the_default_folder_may_not_hold_the_library(env, default, monkeypatch):
    (default / "library").mkdir(parents=True)
    monkeypatch.setenv("CWA_LIBRARY_DIR", str(default / "library"))
    assert ko.folder_problem().startswith("overlaps:")


@pytest.mark.parametrize("before, after", [(ko.ON, None), (ko.PAUSED, ko.PAUSED)])
def test_another_folder_asks_again(env, before, after):
    """The default folder switched itself on while empty; a full one mounted later must wait."""
    env.store.use_folder("/config/originals")
    env.store.set_mode(before)
    env.store.use_folder("/config/originals")
    assert env.store.mode() == before
    env.store.use_folder(str(env.originals))
    assert env.store.mode() == after
    env.book("old.epub")
    assert env.round() == []
    assert env.store.mode() == (after or ko.ASK)


@pytest.mark.parametrize("owner, book, network_share, handed_over", [
    (0, False, False, True),        # Docker made it: the host had no such folder
    (0, True, False, False),
    (1000, False, False, False),
    (0, False, True, False),
])
def test_startup_hands_over_only_a_new_empty_folder(tmp_path, monkeypatch, owner, book, network_share, handed_over):
    """A mounted folder's owner belongs to someone else. Both startup scripts agree."""
    import cwa_init
    root = tmp_path / "mounted"
    root.mkdir()
    if book:
        (root / "Emma.epub").write_bytes(b"x")
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(root))
    calls = []
    monkeypatch.setattr(cwa_init.os, "stat", lambda path: type("Stat", (), {"st_uid": owner}))
    ctx = type("Ctx", (), {"network_share": network_share, "chown": lambda self, *a: calls.append(a)})()
    cwa_init.hand_over_new_originals(ctx)
    monkeypatch.undo()
    assert calls == ([(str(root), False)] if handed_over else [])

    text = (ROOT / "root/etc/s6-overlay/s6-rc.d/cwa-init/run").read_text(encoding="utf-8")
    part = text[text.index('ORIGINALS_DIR="${'):text.index("# Ensure ingest directory exists")]
    out = subprocess.run(
        ["bash", "-c", f"stat() {{ echo {owner}; }}; chown() {{ echo chown \"$@\"; }}\n" + part.replace("2>/dev/null", "")],
        env={"PATH": os.environ["PATH"], "CWA_ORIGINALS_DIR": str(root),
             "NETWORK_SHARE_MODE": "true" if network_share else "false"},
        capture_output=True, text=True, check=True).stdout.strip()
    assert out == (f"chown abc:abc {root}" if handed_over else "")


def test_the_image_declares_no_originals_volume():
    """It would be a hidden volume in every container without the mount, used instead of the
    folder in /config."""
    assert "cwa-originals" not in (ROOT / "Dockerfile").read_text(encoding="utf-8")


# ── the loop ──────────────────────────────────────────────────────────────
def test_the_watcher_end_to_end(env):
    env.store.con.execute("DELETE FROM cwa_kept_originals_state")
    env.book("old.epub")
    stop = threading.Event()
    thread = threading.Thread(target=ko.run, args=(stop, ij.is_supported), daemon=True)
    thread.start()

    def wait_for(check):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            if check():
                return True
            time.sleep(0.02)
        return False

    try:
        assert wait_for(lambda: ko.read_status().get("found") == 1 and env.store.mode() == ko.ASK)
        assert env.arrived() == []
        env.store.set_mode(ko.ON)
        assert wait_for(lambda: env.arrived() == ["old.epub"])
        env.ingest_all()
        env.store.request_again("old.epub")
        assert wait_for(lambda: env.arrived() == ["old.epub"])
    finally:
        stop.set()
        thread.join(5)
    assert not thread.is_alive()
