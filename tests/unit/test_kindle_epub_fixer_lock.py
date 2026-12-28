# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The EPUB fixer's single-run lock covers command-line runs only. Importing it (ingest,
convert-library, the job worker fixing one staged copy each) must work while another
fixer runs; it used to exit with code 2 at import, so ingests and convert-library runs
were cancelled whenever any fixer was busy."""

import fcntl
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

STUB = textwrap.dedent("""
    import sys, types
    sys.path.insert(0, {scripts!r})
    stub = types.ModuleType("cwa_db")
    class CWA_DB:
        def __init__(self): self.cwa_settings = {{"auto_backup_epub_fixes": 0}}
        def epub_fixer_add_entry(self, *a, **k): pass
    stub.CWA_DB = CWA_DB
    sys.modules["cwa_db"] = stub
""")


def _run(code, tmp_path, *args):
    env = dict(os.environ, TMPDIR=str(tmp_path), CWA_CONFIG_DIR=str(tmp_path / "cfg"))
    (tmp_path / "cfg").mkdir(exist_ok=True)
    return subprocess.run([sys.executable, "-c", STUB.format(scripts=str(SCRIPTS)) + code, *args],
                          env=env, capture_output=True, text=True, timeout=60)


def _hold(path):
    code = ("import fcntl,os,sys,time\n"
            "fd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT)\n"
            "fcntl.flock(fd,fcntl.LOCK_EX)\n"
            "print('held',flush=True)\n"
            "time.sleep(600)\n")
    proc = subprocess.Popen([sys.executable, "-c", code, str(path)], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc


@pytest.fixture
def running_fixer(tmp_path):
    holder = _hold(tmp_path / "kindle_epub_fixer.lock")  # a manual --all run, say
    yield
    holder.kill()
    holder.wait()


def test_import_works_while_another_fixer_runs(tmp_path, running_fixer):
    result = _run("import kindle_epub_fixer; print('imported', kindle_epub_fixer.EPUBFixer.__name__)",
                  tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "imported EPUBFixer" in result.stdout
    assert "CANCELLING" not in result.stdout


def test_a_second_command_line_run_still_exits_2(tmp_path, running_fixer):
    book = tmp_path / "b.epub"
    book.write_bytes(b"x")
    result = _run("import sys, kindle_epub_fixer; sys.argv = ['x', '--input_file', sys.argv[1]];"
                  " kindle_epub_fixer.main()", tmp_path, str(book))
    assert result.returncode == 2, result.stdout + result.stderr
    assert "already running" in result.stdout


def test_importing_does_not_wipe_the_last_run_log(tmp_path):
    log = tmp_path / "cfg" / "epub-fixer.log"
    (tmp_path / "cfg").mkdir()
    log.write_text("last manual run\n")
    result = _run("import kindle_epub_fixer", tmp_path)
    assert result.returncode == 0, result.stderr
    assert log.read_text().startswith("last manual run")
