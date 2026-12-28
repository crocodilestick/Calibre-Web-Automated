# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""cover_enforcer writing to disk: odd folder names, and ebook-polish failing."""

import contextlib
import importlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


def _import_cover_enforcer():
    return sys.modules.get("cover_enforcer") or importlib.import_module("cover_enforcer")


def _make_enforcer(ce, library):
    enforcer = ce.Enforcer.__new__(ce.Enforcer)
    enforcer.args = SimpleNamespace(verbose=False)
    enforcer.calibre_library = str(library)
    enforcer.split_library = None
    enforcer.supported_formats = ["epub", "azw3"]
    return enforcer


def test_a_title_is_never_run_as_a_command(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "Author" / "Money $(touch pwned) `touch pwned` (1)"
    folder.mkdir(parents=True)
    new = tmp_path / "new.opf"
    new.write_text("new")
    _make_enforcer(ce, tmp_path).replace_old_metadata(str(folder / "metadata.opf"), str(new))
    assert (folder / "metadata.opf").read_text() == "new"
    assert not (tmp_path / "pwned").exists()


def test_emptying_the_temp_folder_touches_nothing_else(tmp_path, monkeypatch):
    """A config folder with a space in its name, as outside Docker."""
    ce = _import_cover_enforcer()
    temp = tmp_path / "my config" / "metadata_temp"
    (temp / "sub").mkdir(parents=True)
    (temp / "a.opf").write_text("x")
    neighbour = tmp_path / "my"
    neighbour.mkdir()
    monkeypatch.setattr(ce, "metadata_temp_dir", str(temp))
    enforcer = _make_enforcer(ce, tmp_path)
    enforcer.empty_metadata_temp()
    assert list(temp.iterdir()) == [] and neighbour.is_dir()
    temp.rmdir()
    enforcer.empty_metadata_temp()


def _book_with_two_formats(ce, tmp_path, monkeypatch, polish):
    folder = tmp_path / "Author" / "Title (1)"
    folder.mkdir(parents=True)
    for ext in ("epub", "azw3"):
        (folder / f"Title - Author.{ext}").write_bytes(b"book")

    class FakeBook:
        def __init__(self, book_dir, file_path):
            self.file_path, self.book_id, self.title_author = file_path, "1", "Title - Author"
            self.file_format = file_path.rsplit(".", 1)[1]
            self.cover_path = str(folder / "cover.jpg")
            self.old_metadata_path = str(folder / "metadata.opf")
            self.new_metadata_path = str(tmp_path / "new.opf")

    (tmp_path / "new.opf").write_text("new")
    monkeypatch.setattr(ce, "Book", FakeBook)
    monkeypatch.setattr(ce, "metadata_temp_dir", str(tmp_path / "temp"))
    monkeypatch.setattr(ce, "read_layout_metas", None)
    monkeypatch.setattr(ce.time, "sleep", lambda s: None)
    monkeypatch.setattr(ce.subprocess, "run", polish)
    enforcer = _make_enforcer(ce, tmp_path)
    checked = []
    enforcer._recalculate_checksum_after_modification = lambda book_id, fmt, path: checked.append(fmt)
    return enforcer, str(folder), checked


def test_a_failed_polish_is_not_reported_as_done(tmp_path, monkeypatch, capsys):
    ce = _import_cover_enforcer()

    def polish(cmd, **kwargs):
        Path(cmd[-1]).write_bytes(b"polished")
        if cmd[-2].endswith(".epub"):
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        return SimpleNamespace(returncode=0, stderr="")

    enforcer, folder, checked = _book_with_two_formats(ce, tmp_path, monkeypatch, polish)
    with pytest.raises(RuntimeError, match="Title - Author.epub"):
        enforcer.enforce_cover(folder)
    assert checked == ["azw3"]          # the other format was still updated
    files = {p.name: p.read_bytes() for p in Path(folder).iterdir() if p.suffix != ".opf"}
    assert files == {"Title - Author.epub": b"book", "Title - Author.azw3": b"polished"}
    assert "DONE: 'Title - Author.epub'" not in capsys.readouterr().out


def test_the_book_is_whole_while_calibre_writes(tmp_path, monkeypatch):
    """ebook-polish empties its output file first. A restart at that moment left an empty book."""
    ce = _import_cover_enforcer()
    seen = []

    def polish(cmd, **kwargs):
        Path(cmd[-1]).write_bytes(b"")
        seen.append(Path(cmd[-2]).read_bytes())
        assert Path(cmd[-1]).suffix == Path(cmd[-2]).suffix  # calibre picks the format by it
        Path(cmd[-1]).write_bytes(b"polished")
        return SimpleNamespace(returncode=0, stderr="")

    enforcer, folder, __ = _book_with_two_formats(ce, tmp_path, monkeypatch, polish)
    (Path(folder) / "Title - Author.polishing.epub").write_bytes(b"left by a killed run")
    enforcer.enforce_cover(folder)
    assert seen == [b"book", b"book"]
    assert not list(Path(folder).glob("*.polishing.*"))


def test_two_formats_fit_in_the_job_timeout():
    import cwa_automation_jobs
    ce = _import_cover_enforcer()
    assert 2 * ce.POLISH_TIMEOUT < cwa_automation_jobs.ENFORCER_TIMEOUT


def test_the_newer_log_it_switched_to_is_removed_too(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()
    logs = tmp_path / "logs"
    logs.mkdir()
    for name in ("20261220120000-42.json", "20261220120005-42.json", "20261220120005-7.json"):
        (logs / name).write_text(json.dumps({"title": "T", "authors": "A"}))
    monkeypatch.setattr(ce, "change_logs_dir", str(logs))
    monkeypatch.setattr(sys, "argv", ["cover_enforcer.py", "--log", "20261220120000-42.json"])
    monkeypatch.setenv("CWA_ENFORCER_NO_SWEEP", "1")

    def init(self, args):
        self.args, self.enforcer_on = args, True
        self.db = SimpleNamespace(enforce_add_entry_from_log=lambda info: None)

    monkeypatch.setattr(ce.Enforcer, "__init__", init)
    monkeypatch.setattr(ce.Enforcer, "get_book_dir_from_log", lambda self, info: "x")
    monkeypatch.setattr(ce.Enforcer, "enforce_cover", lambda self, d: [SimpleNamespace(file_path="f")])
    with pytest.raises(SystemExit) as done:
        ce.main()
    assert done.value.code == 0
    assert [p.name for p in logs.iterdir()] == ["20261220120005-7.json"]


def test_an_edit_saved_during_the_polish_is_written_too(tmp_path, monkeypatch):
    """The legacy watcher's sweep: a newer log of the same book is work, not a leftover."""
    ce = _import_cover_enforcer()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "20261220120000-42.json").write_text(json.dumps({"title": "Old", "authors": "A", "book_id": "42"}))
    monkeypatch.setattr(ce, "change_logs_dir", str(logs))
    monkeypatch.setattr(sys, "argv", ["cover_enforcer.py", "--log", "20261220120000-42.json"])
    monkeypatch.delenv("CWA_ENFORCER_NO_SWEEP", raising=False)
    written = []

    def init(self, args):
        self.args, self.enforcer_on = args, True
        self.db = SimpleNamespace(enforce_add_entry_from_log=lambda info: written.append(info["title"]))

    def enforce(self, folder):
        if not written:
            (logs / "20261220120009-42.json").write_text(json.dumps({"title": "New", "authors": "A", "book_id": "42"}))
        return [SimpleNamespace(file_path="f")]

    monkeypatch.setattr(ce.Enforcer, "__init__", init)
    monkeypatch.setattr(ce.Enforcer, "get_book_dir_from_log", lambda self, info: "x")
    monkeypatch.setattr(ce.Enforcer, "nothing_to_write", lambda self, book_id, folder: False)
    monkeypatch.setattr(ce.Enforcer, "enforce_cover", enforce)
    try:
        ce.main()
    except SystemExit as done:
        assert not done.code
    assert written == ["Old", "New"]
    assert list(logs.iterdir()) == []


def test_a_removed_cover_is_not_put_back_into_the_file(tmp_path):
    ce = _import_cover_enforcer()
    con = sqlite3.connect(tmp_path / "metadata.db")
    con.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, has_cover BOOL)")
    con.execute("INSERT INTO books VALUES (1, 1)")
    con.commit()
    enforcer = _make_enforcer(ce, tmp_path)
    assert enforcer.has_cover("1")
    con.execute("UPDATE books SET has_cover = 0")
    con.commit()
    con.close()
    assert not enforcer.has_cover("1")
    assert enforcer.has_cover("99") and enforcer.has_cover(None)


def _run_for_a_book(ce, tmp_path, monkeypatch, formats, has_folder=True):
    """Runs the script for an edit of book 42, whose folder holds only a PDF, while the library
    lists `formats` for it (None: no library). Returns (exit code, recorded entries, logs left)."""
    folder = tmp_path / "Author" / "Title (42)"
    if has_folder:
        folder.mkdir(parents=True)
        (folder / "Title - Author.pdf").write_bytes(b"pdf")
    if formats is not None:
        con = sqlite3.connect(tmp_path / "metadata.db")
        con.execute("CREATE TABLE data (id INTEGER PRIMARY KEY, book INTEGER, format TEXT)")
        con.executemany("INSERT INTO data (book, format) VALUES (?, ?)", [(42, f) for f in formats] + [(7, "EPUB")])
        con.commit()
        con.close()
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "20261220120000-42.json").write_text(json.dumps({"title": "Title", "authors": "Author"}))
    monkeypatch.setattr(ce, "change_logs_dir", str(logs))
    monkeypatch.setattr(sys, "argv", ["cover_enforcer.py", "--log", "20261220120000-42.json"])
    recorded = []

    def init(self, args):
        self.__dict__.update(vars(_make_enforcer(ce, tmp_path)))
        self.args, self.enforcer_on = args, True
        self.db = SimpleNamespace(enforce_add_entry_from_log=lambda info, **kw: recorded.append(kw))

    monkeypatch.setattr(ce.Enforcer, "__init__", init)
    monkeypatch.setattr(ce.Enforcer, "get_book_dir_from_log", lambda self, info: str(folder))
    with pytest.raises(SystemExit) as done:
        ce.main()
    return done.value.code, recorded, list(logs.iterdir())


@pytest.mark.parametrize("sweep", ["0", "1"])
def test_an_edited_pdf_is_not_a_failure(tmp_path, monkeypatch, capsys, sweep):
    monkeypatch.setenv("CWA_ENFORCER_NO_SWEEP", sweep)
    assert _run_for_a_book(_import_cover_enforcer(), tmp_path, monkeypatch, ["PDF", "CBZ"]) == (0, [], [])
    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    assert len(lines) == 1 and "no EPUB or AZW3 file" in lines[0]


@pytest.mark.parametrize("formats", [["PDF", "EPUB"], ["AZW3"], [], None])
def test_a_missing_file_is_still_a_failure(tmp_path, monkeypatch, capsys, formats):
    """The library lists an EPUB or AZW3 that isn't in the folder, or can't say."""
    monkeypatch.setenv("CWA_ENFORCER_NO_SWEEP", "1")
    code, recorded, logs = _run_for_a_book(_import_cover_enforcer(), tmp_path, monkeypatch, formats)
    assert code == 1 and len(recorded) == 1 and logs == []
    assert "ERROR" in capsys.readouterr().out


def test_a_missing_folder_is_still_a_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_ENFORCER_NO_SWEEP", "1")
    code, recorded, logs = _run_for_a_book(_import_cover_enforcer(), tmp_path, monkeypatch, ["PDF"], has_folder=False)
    assert code == 1 and len(recorded) == 1 and logs == []


def test_other_waiting_edits_of_a_pdf_are_not_failures_either(tmp_path, monkeypatch, capsys):
    ce = _import_cover_enforcer()
    con = sqlite3.connect(tmp_path / "metadata.db")
    con.execute("CREATE TABLE data (id INTEGER PRIMARY KEY, book INTEGER, format TEXT)")
    con.executemany("INSERT INTO data (book, format) VALUES (?, ?)", [(1, "PDF"), (2, "EPUB")])
    con.commit()
    con.close()
    logs = tmp_path / "logs"
    logs.mkdir()
    for book in (1, 2):
        (logs / f"20261220120000-{book}.json").write_text(json.dumps({"title": f"T{book}", "authors": "A"}))
    monkeypatch.setattr(ce, "change_logs_dir", str(logs))
    enforcer = _make_enforcer(ce, tmp_path)
    enforcer.db = SimpleNamespace(enforce_add_entry_from_log=lambda info, **kw: None)
    folder = tmp_path / "book"
    folder.mkdir()
    enforcer.get_book_dir_from_log = lambda info: str(folder)
    enforcer.check_for_other_logs()
    out = capsys.readouterr().out
    assert "Failed to enforce metadata for 'T2'" in out and "'T1'" not in out
    assert list(logs.iterdir()) == []


class FakeUpdater:
    """Stands in for the open calibre: polishes by writing the metadata.opf into the file."""

    def __init__(self, crash_on=()):
        self.reads, self.polished, self.crash_on, self.closed = [], [], set(crash_on), 0

    def write_opfs(self, library, ids, folder):
        self.reads.append(sorted(ids))
        for book_id in ids:
            (Path(folder) / f"{book_id}.opf").write_text(f"opf {book_id}")

    def polish(self, args, timeout):
        source, target = args[-2:]
        self.polished.append(Path(source).name)
        if any(name in source for name in self.crash_on):
            Path(target).write_bytes(b"half")
            raise sys.modules["cover_enforcer"].FileUpdaterError("calibre stopped")
        Path(target).write_text(Path(args[args.index("-o") + 1]).read_text())
        return SimpleNamespace(returncode=0, stderr="")

    def close(self):
        self.closed += 1


@pytest.fixture
def batch(tmp_path, monkeypatch):
    ce = _import_cover_enforcer()
    logs, lib = tmp_path / "logs", tmp_path / "lib"
    logs.mkdir()
    lib.mkdir()
    con = sqlite3.connect(lib / "metadata.db")
    con.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, path TEXT, has_cover BOOL)")
    con.execute("CREATE TABLE data (id INTEGER PRIMARY KEY, book INTEGER, format TEXT)")
    for n in range(1, 5):
        folder = lib / "A" / f"T{n} ({n})"
        folder.mkdir(parents=True)
        (folder / f"T{n} - A.epub").write_text("old")
        con.execute("INSERT INTO books VALUES (?, ?, 0)", (n, f"A/T{n} ({n})"))
    con.commit()
    con.close()
    app = sqlite3.connect(tmp_path / "app.db")
    app.execute("CREATE TABLE settings (config_calibre_split BOOL)")
    app.execute("INSERT INTO settings VALUES (0)")
    app.commit()
    app.close()
    monkeypatch.setattr(ce, "change_logs_dir", str(logs))
    monkeypatch.setattr(ce, "metadata_temp_dir", str(tmp_path / "temp"))
    monkeypatch.setattr(ce.paths, "library_dir", lambda: str(lib))
    monkeypatch.setattr(ce.paths, "app_db_path", lambda: str(tmp_path / "app.db"))
    monkeypatch.setattr(ce, "library_writer", lambda *a: SimpleNamespace(exclusive=contextlib.nullcontext))
    for name in ("read_layout_metas", "drop_cleared_metadata"):
        monkeypatch.setattr(ce, name, None)
    enforcer = _make_enforcer(ce, lib)
    enforcer.calibre_env, enforcer.enforcer_on, enforcer.unicode_filename = {}, True, False
    enforcer._recalculate_checksum_after_modification = lambda *a: None
    entries = []
    enforcer.db = SimpleNamespace(enforce_add_entry_from_log=lambda info, **kw: entries.append((info["book_id"], bool(kw))))

    def run(names, updater, seconds=60, waiting=()):
        for name in (*names, *waiting):
            if not (logs / name).exists():
                (logs / name).write_text(json.dumps({"title": "T", "authors": "A"}))
        monkeypatch.setattr(ce, "FileUpdater", lambda *a: updater)
        reports = []
        enforcer.enforce_logs(list(names), lambda *r: reports.append(r), seconds)
        assert updater.closed == 1 and enforcer.updater is None
        return reports

    return SimpleNamespace(run=run, logs=logs, entries=entries, ce=ce, enforcer=enforcer,
                           text=lambda n: (lib / "A" / f"T{n} ({n})" / f"T{n} - A.epub").read_text())


def test_a_batch_reads_the_library_once_and_each_book_is_written_once(batch):
    old, new, other = "20261220120000-1.json", "20261220120009-1.json", "20261220120000-2.json"
    updater = FakeUpdater()
    # `new` waits too, but wasn't given to this batch
    assert batch.run([old, other], updater, waiting=[new]) == [(old, None, False), (other, None, False)]
    assert updater.reads == [[1, 2]] and len(updater.polished) == 2
    assert [batch.text(n) for n in (1, 2, 3)] == ["opf 1", "opf 2", "old"]
    assert list(batch.logs.iterdir()) == []
    assert batch.entries == [("1", False), ("2", False)]


def test_a_batch_stops_when_its_time_is_up(batch):
    names = [f"20261220120000-{n}.json" for n in (1, 2, 3)]
    assert batch.run(names, FakeUpdater(), seconds=0) == [(names[0], None, False)]
    assert sorted(p.name for p in batch.logs.iterdir()) == names[1:]


def test_calibre_crashing_on_one_book_leaves_the_others_alone(batch, monkeypatch):
    names = [f"20261220120000-{n}.json" for n in (1, 2, 3)]
    alone = []

    def run(cmd, **kwargs):
        alone.append(Path(cmd[-2]).name)
        return SimpleNamespace(returncode=1, stderr="broken file")

    monkeypatch.setattr(batch.ce.subprocess, "run", run)
    reports = batch.run(names, FakeUpdater(crash_on=["T2"]))
    assert [(name, bool(error)) for name, error, again in reports] == list(zip(names, (False, True, False)))
    assert alone == ["T2 - A.epub"]
    assert [batch.text(n) for n in (1, 2, 3)] == ["opf 1", "old", "opf 3"]
    assert batch.entries == [("1", False), ("2", True), ("3", False)]


def test_an_edit_in_the_same_second_is_not_lost(batch):
    """It overwrites the log that is being handled."""
    name = "20261220120000-1.json"
    updater = FakeUpdater()
    polish = updater.polish

    def edited_meanwhile(args, timeout):
        (batch.logs / name).write_text(json.dumps({"title": "Newer", "authors": "A"}))
        return polish(args, timeout)

    updater.polish = edited_meanwhile
    assert batch.run([name], updater) == [(name, None, True)]
    assert (batch.logs / name).exists()


def test_a_book_renamed_during_its_update_is_updated_in_its_new_folder(batch):
    updater = FakeUpdater()
    polish, lib = updater.polish, Path(batch.enforcer.calibre_library)
    moved = lib / "A" / "New (1)"

    def renamed_meanwhile(args, timeout):
        result = polish(args, timeout)
        if not moved.exists():
            (lib / "A" / "T1 (1)").rename(moved)
            with contextlib.closing(sqlite3.connect(lib / "metadata.db")) as con:
                con.execute("UPDATE books SET path = 'A/New (1)' WHERE id = 1")
                con.commit()
        return result

    updater.polish = renamed_meanwhile
    name = "20261220120000-1.json"
    assert batch.run([name], updater) == [(name, None, False)]
    assert (moved / "T1 - A.epub").read_text() == "opf 1"
    assert not list(lib.rglob("*polishing*")) and batch.entries == [("1", False)]


def test_a_batch_writes_nothing_when_the_setting_is_off(batch):
    batch.enforcer.enforcer_on = False
    updater = FakeUpdater()
    name = "20261220120000-1.json"
    assert batch.run([name], updater) == [(name, None, False)]
    assert updater.reads == [] and batch.text(1) == "old" and list(batch.logs.iterdir()) == []


HELPER = """import json, os, sys, time
print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    args = json.loads(line)["args"]
    if args == ["die"]:
        os._exit(3)
    if args == ["hang"]:
        time.sleep(60)
    print(json.dumps({"code": 0, "output": str(os.getpid())}), flush=True)
"""


def test_the_open_calibre_is_replaced_after_a_crash_or_a_hang(tmp_path, monkeypatch):
    import cwa_file_updater
    script = tmp_path / "helper.py"
    script.write_text(HELPER)
    updater = cwa_file_updater.FileUpdater(sys.executable)
    updater.command = [sys.executable, str(script)]
    try:
        first = updater.polish(["a"], 20).stderr
        assert updater.polish(["b"], 20).stderr == first
        with pytest.raises(cwa_file_updater.FileUpdaterError):
            updater.polish(["die"], 20)
        second = updater.polish(["a"], 20).stderr
        assert second != first
        with pytest.raises(subprocess.TimeoutExpired):
            updater.polish(["hang"], 0.5)
        assert updater.polish(["a"], 20).stderr not in (first, second)

        # One that hangs while starting: the caller has to go on with the command line tools.
        updater.close()
        script.write_text("import time; time.sleep(60)")
        monkeypatch.setattr(cwa_file_updater, "START_TIMEOUT", 0.5)
        with pytest.raises(cwa_file_updater.FileUpdaterError):
            updater.polish(["a"], 20)
    finally:
        updater.close()


@pytest.mark.calibre
@pytest.mark.skipif(not shutil.which("calibre-debug"), reason="needs calibre")
def test_the_open_calibre_writes_what_the_command_line_tools_write(tmp_path):
    import cwa_file_updater
    sample = Path(__file__).resolve().parents[1] / "fixtures" / "sample_books" / "alice_in_wonderland.epub"
    lib, opfs, exported = tmp_path / "lib", tmp_path / "opfs", tmp_path / "exported"
    lib.mkdir()
    opfs.mkdir()

    def tool(*cmd):
        subprocess.run([*map(str, cmd)], check=True, capture_output=True, timeout=120)

    tool("calibredb", "add", sample, "--with-library", lib)
    tool("calibredb", "set_metadata", "1", "-f", 'title:Ünï & "q" <x>', "-f", "series:S", "-f", "series_index:2.5",
         "-f", "tags:a,b & c", "-f", "pubdate:1999-03-04", "--with-library", lib)
    tool("calibredb", "export", "--to-dir", exported, "1", "--with-library", lib)
    with contextlib.closing(cwa_file_updater.FileUpdater("calibre-debug")) as updater:
        updater.write_opfs(str(lib), [1, 99], str(opfs))
        assert [p.name for p in opfs.iterdir()] == ["1.opf"]
        opf = opfs / "1.opf"

        def without_cover(path):    # an export names the cover after the book; the library calls it cover.jpg
            return [line for line in path.read_text().splitlines() if 'type="cover"' not in line]

        assert without_cover(opf) == without_cover(next(exported.rglob("*.opf")))
        result = updater.polish(["-o", str(opf), "-U", str(sample), str(tmp_path / "open.epub")], 60)
        assert result.returncode == 0, result.stderr
        assert updater.polish(["-o", str(opf), "-U", str(opf), str(tmp_path / "bad.epub")], 60).returncode != 0
    tool("ebook-polish", "-o", opf, "-U", sample, tmp_path / "alone.epub")
    with zipfile.ZipFile(tmp_path / "open.epub") as a, zipfile.ZipFile(tmp_path / "alone.epub") as b:
        assert a.namelist() == b.namelist()
        for name in a.namelist():
            stamp = rb"\d{4}-\d\d-\d\dT[\d:.]+(Z|\+00:00)?"
            assert re.sub(stamp, b"", a.read(name)) == re.sub(stamp, b"", b.read(name)), name
