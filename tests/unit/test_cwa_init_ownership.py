# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Runs the real cwa-init ownership sections in bash.

The sections are cut from root/etc/s6-overlay/s6-rc.d/cwa-init/run, the
container paths are pointed at a temp dir, and chown, id and sqlite3 are
replaced by stubs that record what would have run.
"""

import json
import os
import shutil
import sqlite3
import stat
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
INIT = ROOT / "root" / "etc" / "s6-overlay" / "s6-rc.d" / "cwa-init" / "run"

if shutil.which("bash") is None:
    pytest.skip("bash not available", allow_module_level=True)


def _section(text, start, end):
    i = text.index(start)
    j = text.index(end, i)
    return text[i:j]


def _script(tmp):
    text = INIT.read_text()
    ownership = _section(text, "# Recursive ownership pass", "export CALIBRE_DBPATH=/config")
    ingest = _section(text, "# Ensure ingest directory exists", "# For Calibre Plugins")
    final_loop = _section(text, "declare -a requiredDirs", "#----")
    body = "\n".join([ownership, ingest, final_loop])
    # Point the container paths at the temp tree; longest first.
    for real, fake in (
        ("/app/calibre-web-automated", f"{tmp}/app/calibre-web-automated"),
        ("/calibre-library", f"{tmp}/calibre-library"),
        ("/cwa-book-ingest", f"{tmp}/cwa-book-ingest"),
        ("/config", f"{tmp}/config"),
        ("/usr/bin", f"{tmp}/usr/bin"),
    ):
        body = body.replace(real, fake)
    # The NETWORK_SHARE_MODE case patterns were rewritten too; that's intended.
    return body


def _stub(path, content):
    path.write_text(content)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def box(tmp_path):
    for d in ("config", "app/calibre-web-automated/cps/cache", "calibre-library", "cwa-book-ingest", "bin", "usr/bin"):
        (tmp_path / d).mkdir(parents=True)
    log = tmp_path / "calls.log"
    _stub(tmp_path / "bin" / "chown", f'#!/bin/sh\necho "chown $*" >> "{log}"\n')
    _stub(tmp_path / "bin" / "id", '#!/bin/sh\nif [ "$1" = "-u" ]; then echo "${FAKE_UID:-911}"; else echo "${FAKE_GID:-911}"; fi\n')
    _stub(tmp_path / "bin" / "sqlite3", f"""#!/usr/bin/env python3
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
cur = con.execute(sys.argv[2])
for row in cur.fetchall():
    print("|".join("" if v is None else str(v) for v in row))
con.commit()
""")
    for tool in ("kepubify", "ebook-convert", "calibredb"):
        _stub(tmp_path / "usr" / "bin" / tool, "#!/bin/sh\n")
    (tmp_path / "app" / "calibre-web-automated" / "dirs.json").write_text(json.dumps({
        "ingest_folder": f"{tmp_path}/cwa-book-ingest",
        "calibre_library_dir": f"{tmp_path}/calibre-library",
        "tmp_conversion_dir": f"{tmp_path}/config/.cwa_conversion_tmp",
    }))
    con = sqlite3.connect(tmp_path / "config" / "app.db")
    con.execute("CREATE TABLE settings (config_kepubifypath TEXT, config_converterpath TEXT, config_binariesdir TEXT)")
    con.execute("INSERT INTO settings VALUES ('', '', '')")
    con.commit()
    con.close()
    script = tmp_path / "init_part.sh"
    script.write_text(_script(tmp_path))
    return tmp_path, script, log


def _boot(box, **env):
    tmp, script, log = box
    if log.exists():
        log.unlink()
    full_env = {"PATH": f"{tmp}/bin:{os.environ['PATH']}", "HOME": str(tmp)}
    full_env.update(env)
    out = subprocess.run(["bash", str(script)], capture_output=True, text=True, env=full_env, timeout=60)
    assert out.returncode == 0, out.stderr
    calls = log.read_text().splitlines() if log.exists() else []
    return out.stdout, calls


def _recursive(calls, name):
    return [c for c in calls if c.startswith("chown -R") and c.rstrip().endswith(name)]


def test_first_boot_runs_full_pass_and_records_owner(box):
    tmp = box[0]
    out, calls = _boot(box)
    assert "Ownership pass over volumes will run" in out
    assert _recursive(calls, "/calibre-library")
    assert _recursive(calls, "/cwa-book-ingest")
    assert any(c.startswith("chown -R") and f"{tmp}/config" in c for c in calls)
    assert (tmp / "config" / ".cwa_ownership").read_text().strip() == "911:911"


def test_second_boot_skips_volumes_but_fixes_app(box):
    _boot(box)
    out, calls = _boot(box)
    assert "Volume ownership unchanged (911:911)" in out
    assert not _recursive(calls, "/calibre-library")
    assert not _recursive(calls, "/cwa-book-ingest")
    assert _recursive(calls, "/app/calibre-web-automated")
    # The folders themselves stay writable
    assert any(c.startswith("chown abc:abc") and c.endswith("/config") for c in calls)
    assert any(c.startswith("chown abc:abc") and c.endswith("/cwa-book-ingest") for c in calls)


def test_puid_change_runs_pass_again(box):
    _boot(box)
    out, calls = _boot(box, FAKE_UID="1000", FAKE_GID="1000")
    assert "Ownership pass over volumes will run" in out
    assert _recursive(calls, "/calibre-library")
    assert (box[0] / "config" / ".cwa_ownership").read_text().strip() == "1000:1000"


def test_fix_ownership_always_and_never(box):
    _boot(box)
    _, calls = _boot(box, CWA_FIX_OWNERSHIP="always")
    assert _recursive(calls, "/calibre-library")
    (box[0] / "config" / ".cwa_ownership").unlink()
    _, calls = _boot(box, CWA_FIX_OWNERSHIP="never")
    assert not _recursive(calls, "/calibre-library")
    assert not (box[0] / "config" / ".cwa_ownership").exists()


def test_network_share_mode_skips_volumes(box):
    out, calls = _boot(box, NETWORK_SHARE_MODE="true")
    assert not _recursive(calls, "/calibre-library")
    assert not any(c.startswith("chown -R") and c.endswith("/config") for c in calls)
    assert _recursive(calls, "/app/calibre-web-automated")


def test_failed_chown_is_not_recorded(box):
    tmp, script, log = box
    (tmp / "bin" / "chown").write_text(
        f'#!/bin/sh\necho "chown $*" >> "{log}"\ncase "$*" in *calibre-library*) exit 1;; esac\n')
    _boot(box)
    assert not (tmp / "config" / ".cwa_ownership").exists()


def test_no_binary_paths_written_at_boot():
    """The web app detects calibre, kepubify and unrar itself (cps/paths.py); cwa-init
    must not write paths into app.db again (a stale converter path hid calibre)."""
    text = INIT.read_text()
    for column in ("config_kepubifypath", "config_converterpath", "config_binariesdir"):
        assert column not in text
