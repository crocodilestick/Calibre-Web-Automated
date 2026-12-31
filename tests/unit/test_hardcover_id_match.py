# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Skip books with the same Hardcover ID: on the per-file path (ingest_processor) and in a batch
(cwa_ingest_jobs), with real EPUBs and a real library."""

import contextlib
import shutil
import sqlite3
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import cwa_ingest_batch as ib  # noqa: E402
import cwa_ingest_jobs as ij  # noqa: E402
import cwa_worker  # noqa: E402
import hardcover_id_match as him  # noqa: E402
import ingest_processor as ip  # noqa: E402
from cwa_jobs import JobStore  # noqa: E402

pytestmark = pytest.mark.unit

LONG_TITLE = "Caliban's War: Book 2 of the Expanse (Now a Prime Original Series)"
EPUB2_ID = '<dc:identifier opf:scheme="hardcover-id">{}</dc:identifier>'
EPUB3_ID = "<dc:identifier>hardcover-id:{}</dc:identifier>"
CONTAINER = ('<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
             '<rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')


def epub(path, title=LONG_TITLE, ids=EPUB2_ID.format("434434"), language="en", volume=None, version="2.0"):
    more = f"<dc:language>{language}</dc:language>" if language else ""
    if volume:
        more += '<meta name="calibre:series" content="The Expanse"/>'
        more += f'<meta name="calibre:series_index" content="{volume}"/>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("content.opf", f'<package xmlns="http://www.idpf.org/2007/opf" version="{version}" '
                   'xmlns:opf="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata>'
                   f"<dc:title>{title}</dc:title><dc:creator>James S. A. Corey</dc:creator>{ids}{more}"
                   "</metadata><manifest/><spine/></package>")
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A library whose book 1 is "Caliban's War", an EPUB in English, number 2 of its series."""
    folders = {name: tmp_path / name for name in ("config", "ingest", "run", "library", "work", "staging")}
    for folder in folders.values():
        folder.mkdir()
    shutil.copy(ROOT / "empty_library" / "metadata.db", folders["library"])
    with contextlib.closing(sqlite3.connect(folders["library"] / "metadata.db")) as con, con:
        con.execute("DELETE FROM sqlite_sequence")
    for key, value in {"CWA_CONFIG_DIR": folders["config"], "CWA_INGEST_DIR": folders["ingest"],
                       "CWA_RUNTIME_DIR": folders["run"], "CWA_LIBRARY_DIR": folders["library"],
                       "CWA_TMP_DIR": folders["work"], "CWA_LIBRARY_WRITER": "native",
                       "CWA_INGEST_BATCH_DIRTY_FILE": folders["config"] / "dirty",
                       "CWA_INGEST_STABLE_INTERVAL": "0.01"}.items():
        monkeypatch.setenv(key, str(value))
    for key in ("CWA_DB_PATH", "CWA_INGEST_BATCH", "CWA_INGEST_BATCH_LIMIT", "CWA_IMPORTS_SETTLED"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(ij, "notify_open_requests", lambda: None)
    monkeypatch.setattr(ib, "post_import_needed", lambda *a: False)
    settings = {**ib.read_settings(), "kindle_epub_fixer": False, "automerge": "ignore", him.SETTING: True}
    monkeypatch.setattr(ib, "read_settings", lambda: dict(settings))
    placed = []
    monkeypatch.setattr(ib.library_books, "record",
                        lambda app_db, db, entries: placed.extend((e["book_id"], e["existing"]) for e in entries))
    writer = ib.writer_module().get_writer(str(folders["library"]))
    library = SimpleNamespace(db=str(folders["library"] / "metadata.db"), writer=writer, settings=settings,
                              placed=placed, **folders)
    writer.add_books([{"path": str(epub(tmp_path / "library.epub")), "fmt": "EPUB", "title": "Caliban's War",
                       "authors": ["James S. A. Corey"], "languages": ["en"], "series": "The Expanse",
                       "series_index": 2, "identifiers": {"hardcover-id": "434434"}}], automerge="new_record")
    return library


def titles(env):
    with contextlib.closing(sqlite3.connect(env.db)) as con:
        return [row[0] for row in con.execute("SELECT title FROM books ORDER BY id")]


def set_aside(env):
    return sorted(p.name for p in (env.config / "processed_books" / "duplicates").glob("*/*"))


# ── both import paths ────────────────────────────────────────────────────────

def processor(env, monkeypatch, path):
    """The real one; only calibredb is replaced, by the native writer."""
    nbp = ip.NewBookProcessor.__new__(ip.NewBookProcessor)
    nbp.__dict__.update(
        filepath=str(path), filename=path.name, ingest_folder=str(env.ingest), metadata_db=env.db,
        library_dir=str(env.library), staging_dir=str(env.staging), tmp_conversion_dir=str(env.work / "conv"),
        calibre_env=None, target_format="epub", is_kindle_epub_fixer=False, import_busy=False, kept_original=False,
        uploaded_by=None, last_added_book_id=None, last_added_book_ids=[],
        last_import_was_duplicate=False, duplicate_of=None, format_book_id=None, format_added=False, failed_copy=False,
        original_sha256=None, ingest_ignored_formats=[], steps=[],
        cwa_settings={"auto_ingest_automerge": env.settings["automerge"], "auto_backup_imports": False,
                      him.SETTING: env.settings[him.SETTING]},
        db=SimpleNamespace(import_add_entry=lambda *a: None))

    def add_book(staged, automerge):
        item = ib.opf_fast().parse_epub(staged)
        item["fmt"] = Path(staged).suffix[1:].upper()
        result, = env.writer.add_books([item], automerge=automerge)
        return ip.AddResult(book_ids=[result["book_id"]], output="Added book ids: 1")
    nbp.library_writer = lambda: SimpleNamespace(add_book=add_book, exclusive=env.writer.exclusive)
    for step in ("fetch_metadata_if_enabled", "trigger_auto_send_if_enabled", "generate_book_checksums"):
        monkeypatch.setattr(nbp, step, lambda *a, step=step, **k: nbp.steps.append(step), raising=False)
    monkeypatch.setattr(ip.series_volumes, "read_volume", lambda *a: (None, None, None))
    monkeypatch.setattr(ip, "gdrive_sync_if_enabled", lambda: None)
    return nbp


def batch(env, monkeypatch, *names):
    store = JobStore(str(env.config / "cwa.db"))
    ids = [store.enqueue(ij.INGEST_KIND, {"path": str(env.ingest / name)}, lane="writer") for name in names]
    assert cwa_worker.Worker(db_path=str(env.config / "cwa.db"), lanes=["writer"]).run(once=True) == 0
    jobs = [store.get(i) for i in ids]
    store.close()
    assert [job.state for job in jobs] == ["done"] * len(names) and not list(env.ingest.iterdir())
    return [job.result for job in jobs]


@pytest.fixture(params=["per file", "batch"])
def imported(request, env, monkeypatch):
    """Import one file; whether it became a book of its own, checking what a skipped one leaves."""
    def go(name="new.epub", **book):
        path, before = epub(env.ingest / name, **book), titles(env)
        env.placed.clear()
        if request.param == "batch":
            result, = batch(env, monkeypatch, name)
        else:
            nbp = processor(env, monkeypatch, path)
            nbp.add_book_to_library(str(path))
            result = ip._outcome_of(nbp)
            assert nbp.may_leave_ingest() and (nbp.last_added_book_id is None) == nbp.last_import_was_duplicate
            assert bool(nbp.steps) != nbp.last_import_was_duplicate
        added = titles(env)[len(before):]
        if result.get("duplicate"):
            assert result["book_id"] == 1 and env.placed == [(1, True)] and set_aside(env) == [name]
        else:
            assert env.placed == [(result["book_id"], False)] and set_aside(env) == []
        assert titles(env)[:len(before)] == before and len(added) == (not result.get("duplicate"))
        return bool(added)
    return go


@pytest.mark.parametrize("book", [
    {},
    {"ids": EPUB3_ID.format("434434"), "version": "3.0"},
    {"ids": EPUB2_ID.format(" 434434 ")},
    {"language": "en-GB"},
    {"volume": 2},
    {"ids": EPUB2_ID.format("434434") + EPUB2_ID.format("5")},  # the first counts, as when it is added
])
def test_the_same_book_under_another_title_is_skipped(imported, book):
    assert not imported(**book)


@pytest.mark.parametrize("book", [
    {"language": "de"},                                     # a translation
    {"language": None},
    {"language": "und"},
    {"ids": ""},
    {"ids": EPUB2_ID.format("5")},
    {"ids": EPUB2_ID.format("5") + EPUB2_ID.format("434434")},
    {"ids": EPUB2_ID.format("434434,434434")},
    {"ids": EPUB2_ID.format("calibans-war")},
    {"ids": EPUB2_ID.replace("-id", "-edition").format("434434")},
    {"volume": 3},                                          # one of the two has a wrong ID
])
def test_any_other_book_is_added(imported, book):
    assert imported(**book)


@pytest.mark.parametrize("change", [{him.SETTING: False}, {"automerge": "new_record"}, {"automerge": "overwrite"}])
def test_only_when_on_and_the_library_copy_is_kept(env, imported, change):
    env.settings.update(change)
    assert imported()


@pytest.mark.parametrize("language", ["en", None])
def test_a_book_in_the_library_without_a_language_is_no_match(env, imported, language):
    with contextlib.closing(sqlite3.connect(env.db)) as con, con:
        con.execute("DELETE FROM books_languages_link")
    assert imported(language=language)


def test_a_format_the_library_lacks_is_added(env, imported):  # here the audiobook
    with contextlib.closing(sqlite3.connect(env.db)) as con, con:
        con.execute("UPDATE data SET format = 'M4B'")
    assert imported()


def test_a_file_that_cannot_be_kept_is_added(env, imported, monkeypatch):
    monkeypatch.setattr(ip.original_uploads, "quarantine", lambda path: None)
    assert imported()


def test_a_batch_with_nothing_left_to_import(env, monkeypatch, caplog):
    env.settings["kindle_epub_fixer"] = True
    epub(env.ingest / "new.epub")
    result, = batch(env, monkeypatch, "new.epub")
    assert result["duplicate"] and "preparing the batch failed" not in caplog.text


# ── one path only ────────────────────────────────────────────────────────────

def test_a_language_the_kindle_fixer_made_up_does_not_count(env, monkeypatch):
    env.settings["kindle_epub_fixer"] = True
    epub(env.ingest / "new.epub", language=None)
    result, = batch(env, monkeypatch, "new.epub")
    assert "duplicate" not in result and titles(env) == ["Caliban's War", LONG_TITLE]


def test_two_files_of_one_book_in_a_batch(env, monkeypatch):
    ids = EPUB2_ID.format("77")
    epub(env.ingest / "a.epub", title="Gate", ids=ids)
    epub(env.ingest / "b.epub", title="Gate: A Novel", ids=ids)
    epub(env.ingest / "c.epub", title="Das Tor", ids=ids, language="de")
    results = batch(env, monkeypatch, "a.epub", "b.epub", "c.epub")
    assert titles(env) == ["Caliban's War", "Gate", "Das Tor"]
    assert results[1]["duplicate"] and results[1]["book_id"] == results[0]["book_id"] == 2


def test_volumes_with_one_wrong_id_in_a_batch(env, monkeypatch):
    ids = EPUB2_ID.format("77")
    epub(env.ingest / "a.epub", title="Gate", ids=ids, volume=2)
    epub(env.ingest / "b.epub", title="Gate", ids=ids, volume=3)
    epub(env.ingest / "c.epub", title="Gate: A Novel", ids=ids, volume=3)
    results = batch(env, monkeypatch, "a.epub", "b.epub", "c.epub")
    assert [r["book_id"] for r in results] == [2, 3, 3] and results[2]["duplicate"]


def test_a_requested_download_that_was_skipped_is_in_the_library(env, monkeypatch):
    path = epub(env.ingest / "new.epub")
    path.with_name("new.epub.cwa.json").write_text('{"action": "import", "client_ref": "r1"}')
    nbp = processor(env, monkeypatch, path)
    monkeypatch.setattr(nbp, "is_file_in_use", lambda: True, raising=False)
    for step in ("use_book_name", "run_import_plugins", "refuse_drm_locked"):
        monkeypatch.setattr(nbp, step, lambda: False, raising=False)
    nbp.is_target_format = True
    monkeypatch.setattr(ip, "NewBookProcessor", lambda filepath: nbp)
    monkeypatch.setattr(ip, "initialize_runtime", lambda: True)
    finished = []
    monkeypatch.setattr(ip, "finish_import_request", lambda ref, manifest, book_id: finished.append((ref, book_id)))
    assert ip.process(str(path)) == 0
    assert finished == [("r1", 1)] and not path.exists() and set_aside(env) == ["new.epub"]


def test_an_original_that_stays_where_it_is_gets_no_second_copy(env, monkeypatch):
    path = epub(env.ingest / "new.epub")
    (env.ingest / "new.epub.cwa.json").write_text('{"action": "import", "kept_original": true}')
    result, = batch(env, monkeypatch, path.name)
    assert result["duplicate"] and set_aside(env) == []


def test_only_epubs_are_read(tmp_path):
    assert him.read(epub(tmp_path / "a.kepub"))["id"] == "434434"
    assert him.read(epub(tmp_path / "a.m4b")) is None
    (tmp_path / "broken.epub").write_bytes(b"no zip")
    assert him.read(tmp_path / "broken.epub") is None


def test_off_by_default():
    schema = (ROOT / "scripts" / "cwa_schema.sql").read_text()
    con = sqlite3.connect(":memory:")
    con.executescript(schema)
    con.execute("INSERT INTO cwa_settings DEFAULT VALUES")
    assert con.execute(f"SELECT {him.SETTING} FROM cwa_settings").fetchone() == (0,)


def test_a_batch_that_was_cut_off_is_finished_not_skipped(env, monkeypatch):
    """The library has the book of this very job, with the same ID."""
    epub(env.ingest / "new.epub", ids=EPUB2_ID.format("77"))
    add_books = ib.import_batch

    def killed(*args, **kwargs):
        add_books(*args, **kwargs)
        error = RuntimeError("the worker died here")
        error.retryable = True
        raise error
    monkeypatch.setattr(ib, "import_batch", killed)
    store = JobStore(str(env.config / "cwa.db"))
    job = store.enqueue(ij.INGEST_KIND, {"path": str(env.ingest / "new.epub")}, lane="writer")
    worker = cwa_worker.Worker(db_path=str(env.config / "cwa.db"), lanes=["writer"])
    assert worker.run(once=True) == 0 and store.get(job).state == "queued"
    monkeypatch.setattr(ib, "import_batch", add_books)
    store.con.execute("UPDATE cwa_jobs SET not_before = 0")
    assert cwa_worker.Worker(db_path=str(env.config / "cwa.db"), lanes=["writer"]).run(once=True) == 0
    result = store.get(job).result
    store.close()
    assert result["book_id"] == 2 and "duplicate" not in result
    assert titles(env) == ["Caliban's War", LONG_TITLE] and set_aside(env) == []
