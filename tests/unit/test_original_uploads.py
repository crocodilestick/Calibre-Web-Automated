"""Prevent exact duplicate imports: SHA-256 of each imported file, checked on
the next upload. Port of main-repo PR #1627 (ya-breeze-agent), cut down to a
hash check on 5.0's per-file and batched ingest paths."""

import os
import re
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import original_uploads as ou  # noqa: E402

pytestmark = pytest.mark.unit


def _uploads_table_sql():
    schema = (ROOT / "scripts" / "cwa_schema.sql").read_text()
    return re.search(r"CREATE TABLE IF NOT EXISTS cwa_original_uploads\(.*?\);", schema, re.S).group(0)


@pytest.fixture
def dbs(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    (tmp_path / "config").mkdir()
    cwa = sqlite3.connect(tmp_path / "config" / "cwa.db")
    cwa.execute(_uploads_table_sql())
    cwa.commit()
    cwa.close()
    meta = tmp_path / "metadata.db"
    con = sqlite3.connect(meta)
    con.executescript("""
        CREATE TABLE library_id (id INTEGER PRIMARY KEY, uuid TEXT);
        INSERT INTO library_id (uuid) VALUES ('lib-1');
        CREATE TABLE books (id INTEGER PRIMARY KEY, uuid TEXT);
        CREATE TABLE data (id INTEGER PRIMARY KEY, book INTEGER, format TEXT);
        INSERT INTO books VALUES (7, 'uuid-7');
        INSERT INTO data (book, format) VALUES (7, 'EPUB');
    """)
    con.commit()
    con.close()
    return str(meta)


def _meta(dbs, sql, *args):
    con = sqlite3.connect(dbs)
    con.execute(sql, args)
    con.commit()
    con.close()


def test_setting_parsing():
    assert not ou.enabled({})
    assert not ou.enabled({ou.SETTING: 0})
    assert ou.enabled({ou.SETTING: 1})
    assert ou.enabled({ou.SETTING: "1"})


def test_always_on_with_several_libraries(tmp_path, monkeypatch):
    app_db = tmp_path / "app.db"
    monkeypatch.setattr(ou.paths, "app_db_path", lambda: str(app_db))
    assert not ou.enabled({})
    with sqlite3.connect(app_db) as con:
        con.execute("CREATE TABLE library (id INTEGER PRIMARY KEY)")
        con.execute("INSERT INTO library VALUES (1)")
    assert not ou.enabled({})
    with sqlite3.connect(app_db) as con:
        con.execute("INSERT INTO library VALUES (2)")
    assert ou.enabled({})


def test_hash_is_of_the_bytes(tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "renamed.pdf"
    a.write_bytes(b"same")
    b.write_bytes(b"same")
    assert ou.sha256_file(str(a)) == ou.sha256_file(str(b))
    b.write_bytes(b"sane")              # same size, different bytes
    assert ou.sha256_file(str(a)) != ou.sha256_file(str(b))


def test_recorded_file_is_known_while_the_book_has_the_format(dbs):
    assert ou.known_book("abc", dbs) is None
    assert ou.record("abc", 4, [7], "epub", "a.pdf", dbs) == 1
    assert ou.known_book("abc", dbs) == 7
    assert ou.known_book("other", dbs) is None


def test_deleted_format_or_book_lets_it_import_again(dbs):
    ou.record("abc", 4, [7], "EPUB", "a.pdf", dbs)
    _meta(dbs, "DELETE FROM data WHERE book = 7")
    assert ou.known_book("abc", dbs) is None


def test_a_new_book_reusing_the_id_does_not_match(dbs):
    ou.record("abc", 4, [7], "EPUB", "a.pdf", dbs)
    _meta(dbs, "UPDATE books SET uuid = 'someone-else' WHERE id = 7")
    assert ou.known_book("abc", dbs) is None


def test_another_library_does_not_match(dbs):
    ou.record("abc", 4, [7], "EPUB", "a.pdf", dbs)
    _meta(dbs, "UPDATE library_id SET uuid = 'lib-2'")
    assert ou.known_book("abc", dbs) is None


def test_unknown_book_is_not_recorded(dbs):
    assert ou.record("abc", 4, [999], "EPUB", "a.pdf", dbs) == 0


def test_unreadable_databases_mean_not_known(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "nowhere"))
    assert ou.known_book("abc", str(tmp_path / "missing.db")) is None
    assert ou.record("abc", 1, [7], "EPUB", "a", str(tmp_path / "missing.db")) == 0


def test_quarantine_keeps_a_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "config"))
    src = tmp_path / "book.pdf"
    src.write_bytes(b"x")
    kept = ou.quarantine(str(src))
    assert kept and Path(kept).read_bytes() == b"x"
    assert Path(kept).parent.parent == tmp_path / "config" / "processed_books" / "duplicates"
    assert src.exists()                 # the caller removes the source



# ── the per-file path (ingest_processor.main) ────────────────────────────────

class _StubProcessor:
    """Just enough of NewBookProcessor for main() to reach the repeat check."""
    instances = []

    def __init__(self, filepath, settings, tmp):
        self.filepath = filepath
        self.filename = os.path.basename(filepath)
        self.last_import_was_duplicate, self.duplicate_of = False, None
        self.cwa_settings = dict(settings, ingest_timeout_minutes=1)
        self.ingest_ignored_formats = []
        self.metadata_db = str(tmp / "metadata.db")
        self.tmp_conversion_dir = str(tmp / "conv")
        self.original_sha256 = None
        self.kept_original = False
        self.original_size = 0
        self.last_added_book_id = None
        self.is_target_format = True
        self.import_busy = False
        self.imported = []
        self.deleted = False
        _StubProcessor.instances.append(self)

    def is_file_in_use(self):
        return True

    @property
    def book_file(self):
        return self.filepath

    def is_ignored(self):
        return Path(self.filename).suffix[1:].lower() in self.ingest_ignored_formats

    def use_book_name(self):
        pass

    def may_leave_ingest(self):
        return True

    def run_import_plugins(self):
        pass

    def refuse_drm_locked(self):
        return False

    def add_book_to_library(self, path, *a, **k):
        self.imported.append(path)

    def add_to_libraries(self, book_ids, existing=False):
        self.placed = (book_ids, existing)

    def delete_current_file(self):
        self.deleted = True
        os.remove(self.filepath)


@pytest.fixture
def per_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("CWA_INGEST_BATCH_DIRTY_FILE", str(tmp_path / "dirty"))
    import ingest_processor as ip
    monkeypatch.setattr(ip, "initialize_runtime", lambda: True)
    _StubProcessor.instances = []

    def run(settings, known=None):
        src = tmp_path / "ingest" / "book.pdf"
        src.parent.mkdir(exist_ok=True)
        src.write_bytes(b"pdf bytes")
        monkeypatch.setattr(ip, "NewBookProcessor", lambda fp: _StubProcessor(fp, settings, tmp_path))
        monkeypatch.setattr(ip.original_uploads, "known_book", lambda sha, db: known)
        assert ip.main(str(src)) == 0
        return _StubProcessor.instances[-1]
    return run, tmp_path


def test_per_file_repeat_is_set_aside(per_file):
    run, tmp_path = per_file
    nbp = run({ou.SETTING: 1}, known=7)
    assert nbp.imported == [] and nbp.deleted
    assert nbp.placed == ([7], True)  # the book already here joins the libraries
    assert len(list((tmp_path / "config" / "processed_books" / "duplicates").glob("*/book.pdf"))) == 1


def test_per_file_new_file_is_hashed_and_imported(per_file):
    run, _ = per_file
    nbp = run({ou.SETTING: 1}, known=None)
    assert nbp.imported and nbp.original_sha256 == ou.hashlib.sha256(b"pdf bytes").hexdigest()


def test_per_file_check_is_off_by_default(per_file):
    run, _ = per_file
    nbp = run({}, known=7)
    assert nbp.imported and nbp.original_sha256 is None


def test_record_many_remembers_file_names_with_or_without_a_hash(dbs):
    _meta(dbs, "INSERT INTO books VALUES (8, 'uuid-8')")
    n = ou.record_many([("", 10, 7, "epub", "a.epub"), ("ab" * 32, 11, 8, "EPUB", "b.epub"),
                        ("", 12, 99, "EPUB", "gone.epub")], dbs)
    assert n == 2                                            # book 99 is not in the library
    cwa = sqlite3.connect(Path(dbs).parent / "config" / "cwa.db")
    rows = cwa.execute("SELECT book_id, book_uuid, format, original_sha256, original_size, filename "
                       "FROM cwa_original_uploads ORDER BY book_id").fetchall()
    assert rows == [(7, "uuid-7", "EPUB", "", 10, "a.epub"), (8, "uuid-8", "EPUB", "ab" * 32, 11, "b.epub")]
    assert ou.record_many([], dbs) == 0
