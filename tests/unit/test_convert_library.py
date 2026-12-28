"""scripts/convert_library.py: failed tools are reported as failures, each run
works in its own directory, and Cancel stops the running tool.

Ported from main-repo PRs #1552, #1581, #1582 and #1583 (splitsec2), rebuilt
on 5.0's flock lock and library writer."""

import ast
import importlib.util
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

pytestmark = pytest.mark.unit

# ebook-convert stand-in: fails (with its own message) for inputs named bad*,
# otherwise copies input to output and logs the call.
FAKE_CONVERT = """#!/bin/sh
echo "$@" >> "{log}"
case "$(basename "$1")" in
  bad*) echo "Traceback: this MOBI is corrupt"; exit 1;;
esac
printf 'converted' > "$2"
"""

# kepubify stand-in: kepubify --inplace --calibre --output DIR FILE.epub
FAKE_KEPUBIFY = """#!/bin/sh
echo "kepubify $@" >> "{log}"
for last; do :; done
out="$4"
name=$(basename "$last" .epub)
printf 'kepub' > "$out/$name.kepub"
"""


def _script(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


@pytest.fixture
def cl(tmp_path, monkeypatch):
    """convert_library loaded by path, with its import-time work pointed at tmp_path."""
    cfg = tmp_path / "config"
    for sub in ("converted", "failed", "imported"):
        (cfg / "processed_books" / sub).mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    calls.touch()
    _script(bin_dir / "ebook-convert", FAKE_CONVERT.format(log=calls))
    _script(bin_dir / "kepubify", FAKE_KEPUBIFY.format(log=calls))
    sys_tmp = tmp_path / "systmp"
    sys_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(sys_tmp))
    monkeypatch.setenv("CWA_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("CWA_TMP_DIR", str(tmp_path / "work" / "shared"))
    monkeypatch.setenv("CWA_CALIBRE_DIR", str(bin_dir))
    monkeypatch.setenv("CWA_KEPUBIFY_PATH", str(bin_dir / "kepubify"))
    (tmp_path / "work").mkdir()

    name = f"convert_library_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / "convert_library.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod, tmp_path, calls
    mod.cwa_lock.release("convert_library")
    mod.logger.removeHandler(mod.file_handler)
    mod.file_handler.close()


class FakeDB:
    def __init__(self):
        self.conversions, self.imports = [], []

    def conversion_add_entry(self, *a):
        self.conversions.append(a)

    def import_add_entry(self, *a):
        self.imports.append(a)


class FakeWriter:
    def __init__(self):
        self.added = []

    def add_format(self, book_id, path):
        assert os.path.exists(path), "the converted file must still exist at import"
        self.added.append((book_id, os.path.basename(path)))


def make_converter(mod, tmp_path, books, target="epub"):
    conv = object.__new__(mod.LibraryConverter)
    conv.args = None
    conv.verbose = False
    conv.db = FakeDB()
    conv.cwa_settings = {"auto_backup_conversions": False, "auto_backup_imports": False}
    conv.target_format = target
    conv.kindle_epub_fixer = False
    conv.current_book = 1
    conv.library_dir = str(tmp_path / "library") + "/"
    conv.shared_tmp_dir = mod.paths.conversion_tmp_dir() + "/"
    conv.tmp_conversion_dir = mod.make_private_tmp_dir(conv.shared_tmp_dir)
    conv.calibre_env = os.environ.copy()
    conv.to_convert = []
    for i, name in enumerate(books, start=1):
        folder = tmp_path / "library" / "Author" / f"Book {i} ({i})"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("source")
        conv.to_convert.append(str(folder / name))
    return conv


@pytest.fixture
def writer(cl, monkeypatch):
    mod = cl[0]
    w = FakeWriter()
    monkeypatch.setattr(mod, "library_writer", lambda *a, **k: w)
    return w


# --- failures are failures ------------------------------------------------------

def test_failed_tool_raises_with_its_output(cl):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, [])
    with pytest.raises(subprocess.CalledProcessError) as err:
        conv._run_streaming([sys.executable, "-c", "print('why it broke'); raise SystemExit(3)"])
    assert err.value.returncode == 3
    assert "why it broke" in conv._output_tail(err.value)


def test_missing_tool_fails_the_book_not_the_run(cl):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, [])
    with pytest.raises(subprocess.CalledProcessError) as err:
        conv._run_streaming([str(tmp_path / "no-such-tool")])
    assert err.value.returncode == 127


def test_undecodable_output_does_not_end_the_run(cl):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, [])
    conv._run_streaming([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff\\xfe bad bytes\\n')"])


def test_only_a_tail_of_the_output_is_kept(cl):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, [])
    with pytest.raises(subprocess.CalledProcessError) as err:
        conv._run_streaming([sys.executable, "-c", "[print(i) for i in range(1000)]; raise SystemExit(1)"])
    lines = err.value.output.splitlines()
    assert len(lines) == 200 and lines[-1] == "999"


def test_a_failed_book_does_not_count_and_the_next_still_converts(cl, writer):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, ["bad.mobi", "good.mobi"])
    assert conv.convert_library() == 1
    assert writer.added == [("2", "good.epub")]
    log = Path(mod.convert_library_log_file).read_text()
    assert "bad.mobi was unsuccessful" in log
    assert "this MOBI is corrupt" in log           # the tool's own reason reaches the log
    assert "Conversion of bad.mobi to epub format successful" not in log


def test_run_summary_counts_failures(cl, writer, monkeypatch):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, ["bad.mobi", "good.mobi"])
    monkeypatch.setattr(mod, "LibraryConverter", lambda args: conv)
    monkeypatch.setattr(sys, "argv", ["convert_library.py"])
    monkeypatch.setattr(signal, "signal", lambda *a: None)
    with pytest.raises(SystemExit):
        mod.main()
    assert "1 of 2 books converted; 1 failed" in Path(mod.convert_library_log_file).read_text()


# --- kepub target (#1581) -----------------------------------------------------

def test_epub_goes_straight_to_kepubify(cl, writer):
    mod, tmp_path, calls = cl
    conv = make_converter(mod, tmp_path, ["book.epub"], target="kepub")
    assert conv.convert_library() == 1
    log = calls.read_text()
    assert "kepubify" in log and "--output" in log
    assert all(line.startswith("kepubify") for line in log.splitlines()), \
        "an EPUB must not go through ebook-convert first"
    assert writer.added == [("1", "book.kepub")]
    assert conv.db.conversions[0][1] == ".epub"     # logged format unchanged


def test_other_formats_convert_to_epub_first(cl, writer):
    mod, tmp_path, calls = cl
    conv = make_converter(mod, tmp_path, ["book.mobi"], target="kepub")
    assert conv.convert_library() == 1
    lines = calls.read_text().splitlines()
    assert "book.mobi" in lines[0] and not lines[0].startswith("kepubify")
    assert lines[1].startswith("kepubify")


def test_failed_intermediate_conversion_logs_the_reason(cl, writer):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, ["bad.mobi"], target="kepub")
    assert conv.convert_library() == 0
    log = Path(mod.convert_library_log_file).read_text()
    assert "Intermediate conversion of bad.mobi to epub was unsuccessful" in log
    assert "this MOBI is corrupt" in log
    assert writer.added == []


# --- its own working directory (#1552, #1583) -----------------------------------

def test_works_beside_the_shared_dir_and_survives_an_ingest_cleanup(cl, writer, monkeypatch):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, ["a.mobi", "b.mobi"])
    shared = Path(conv.shared_tmp_dir)
    private = Path(conv.tmp_conversion_dir)
    assert private.parent == shared.parent
    assert private.name.startswith(f".cwa_convert_library_{os.getpid()}_")

    # ingest_processor.py rmtree()s the shared dir after every import; mid-run
    # here, and the shared dir need not exist at all.
    real_add = writer.add_format

    def add_then_ingest_cleans(book_id, path):
        real_add(book_id, path)
        shutil.rmtree(shared, ignore_errors=True)
    monkeypatch.setattr(writer, "add_format", add_then_ingest_cleans)
    assert conv.convert_library() == 2


def test_working_dir_recreated_if_removed_mid_run(cl, writer, monkeypatch):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, ["a.mobi", "b.mobi"])
    real_add = writer.add_format

    def add_then_remove(book_id, path):
        real_add(book_id, path)
        shutil.rmtree(conv.tmp_conversion_dir)
    monkeypatch.setattr(writer, "add_format", add_then_remove)
    assert conv.convert_library() == 2


def test_never_empties_the_shared_dir(cl, writer):
    mod, tmp_path, _ = cl
    conv = make_converter(mod, tmp_path, ["a.mobi"])
    shared = Path(conv.shared_tmp_dir)
    shared.mkdir(parents=True, exist_ok=True)
    (shared / "ingest-in-progress.epub").write_text("x")
    assert conv.convert_library() == 1
    assert (shared / "ingest-in-progress.epub").exists()


def test_leftovers_of_killed_runs_are_cleared(cl):
    mod, tmp_path, _ = cl
    shared = mod.paths.conversion_tmp_dir()
    stale = Path(shared).parent / ".cwa_convert_library_99999_abc"
    stale.mkdir(parents=True)
    Path(shared).mkdir(parents=True, exist_ok=True)
    (Path(shared) / "keep").write_text("x")
    fresh = mod.make_private_tmp_dir(shared)
    assert not stale.exists()
    assert Path(fresh).is_dir()
    assert (Path(shared) / "keep").exists()


def test_falls_back_to_system_temp_when_parent_is_unusable(cl):
    mod, tmp_path, _ = cl
    shared = str(tmp_path / "missing-parent" / "shared")
    path = mod.make_private_tmp_dir(shared)
    assert Path(path).parent == Path(tempfile.gettempdir())


# --- Cancel (#1582) -------------------------------------------------------------

_SIGTERM_CHILD = textwrap.dedent("""
    import importlib.util, os, signal, subprocess, sys, time
    sys.path.insert(0, sys.argv[1])
    spec = importlib.util.spec_from_file_location("cl", os.path.join(sys.argv[1], "convert_library.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    work = mod.make_private_tmp_dir(mod.paths.conversion_tmp_dir())
    signal.signal(signal.SIGTERM, mod._stop_on_sigterm)
    child = subprocess.Popen(["sleep", "600"])
    mod._current_child = child
    print(child.pid, work, flush=True)
    time.sleep(600)
""")


def test_sigterm_stops_the_tool_and_removes_the_working_dir(cl):
    mod, tmp_path, _ = cl
    mod.cwa_lock.release("convert_library")          # the child takes it
    env = dict(os.environ, TMPDIR=tempfile.gettempdir())
    p = subprocess.Popen([sys.executable, "-c", _SIGTERM_CHILD, str(SCRIPTS)],
                         stdout=subprocess.PIPE, text=True, env=env)
    try:
        pid, work = p.stdout.readline().split()
        assert Path(work).is_dir()
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=20) == 128 + signal.SIGTERM
        with pytest.raises(ProcessLookupError):   # the handler waited for it
            os.kill(int(pid), 0)
        assert not Path(work).exists()
    finally:
        if p.poll() is None:
            p.kill()


def test_importing_does_not_install_the_sigterm_handler(cl):
    assert signal.getsignal(signal.SIGTERM) is not cl[0]._stop_on_sigterm


# --- the web side of Cancel -----------------------------------------------------

def _load_remove_dirs():
    src = (ROOT / "cps" / "cwa_functions.py").read_text()
    fn = next(n for n in ast.parse(src).body
              if isinstance(n, ast.FunctionDef) and n.name == "remove_convert_library_tmp_dirs")
    ns = {"Path": Path, "os": os, "tempfile": tempfile, "shutil": shutil}
    exec(compile(ast.Module([fn], []), "cwa_functions.py", "exec"), ns)
    return ns["remove_convert_library_tmp_dirs"]


def test_cancel_cleanup_removes_only_that_run_and_leaves_the_shared_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "systmp"))
    (tmp_path / "systmp").mkdir()
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "ingest.epub").write_text("x")
    mine = tmp_path / ".cwa_convert_library_123_aa"
    fallback = tmp_path / "systmp" / ".cwa_convert_library_123_bb"
    other = tmp_path / ".cwa_convert_library_456_cc"
    for d in (mine, fallback, other):
        d.mkdir()
    _load_remove_dirs()(str(shared) + "/", 123)
    assert not mine.exists() and not fallback.exists()
    assert other.exists()
    assert (shared / "ingest.epub").exists()
