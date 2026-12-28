# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Ingest quick wins: macOS/NAS junk skipped (#1242, #431), .fb2.zip stored as .fbz (#59),
NAS copies of metadata.db ignored when looking for a library (#431)."""

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture
def ingest_processor(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.setenv("CWA_INGEST_BATCH_DIRTY_FILE", str(tmp_path / "batch_dirty"))
    import ingest_processor
    return ingest_processor


@pytest.mark.parametrize("path, junk", [
    ("/cwa-book-ingest/._Dune.epub", True),
    ("/cwa-book-ingest/.DS_Store", True),
    ("/cwa-book-ingest/__MACOSX/Dune.epub", True),
    ("/cwa-book-ingest/Shelf/@eaDir/Dune.epub/SYNOINDEX_MEDIA_INFO", True),
    ("/cwa-book-ingest/Dune.epub@SynoEAStream", True),
    ("/cwa-book-ingest/#recycle/Dune.epub", True),
    ("/cwa-book-ingest/Dune.epub", False),
    ("/cwa-book-ingest/.hidden author/Dune.epub", False),
    ("/cwa-book-ingest/Mac OS Guide.epub", False),
])
def test_system_metadata_files_are_skipped(ingest_processor, path, junk):
    assert ingest_processor.is_macos_metadata(path) is junk


def test_processor_returns_early_for_junk(ingest_processor, tmp_path, monkeypatch):
    junk = tmp_path / "._Dune.epub"
    junk.write_bytes(b"\x00\x05\x16\x07")
    monkeypatch.setattr(ingest_processor, "_acquire_ingest_lock",
                        lambda *a, **k: pytest.fail("junk must not reach the import"))
    ingest_processor.main(str(junk))
    assert junk.exists()  # left alone, not imported or deleted


def test_zipped_fb2_is_renamed_to_fbz_with_its_manifest(ingest_processor, tmp_path, monkeypatch):
    book = tmp_path / "Книга.fb2.zip"
    book.write_bytes(b"PK\x03\x04zipped fb2")
    manifest = tmp_path / "Книга.fb2.zip.cwa.json"
    manifest.write_text(json.dumps({"action": "import", "client_ref": "r1"}))
    seen = []

    def stop(*args, **kwargs):
        seen.append(sorted(p.name for p in tmp_path.iterdir()))
        return False  # as if another import held the lock: stop before importing

    monkeypatch.setattr(ingest_processor, "_acquire_ingest_lock", stop)
    assert ingest_processor.main(str(book)) == 2
    assert seen == [["Книга.fbz", "Книга.fbz.cwa.json"]]
    assert json.loads((tmp_path / "Книга.fbz.cwa.json").read_text())["client_ref"] == "r1"


def test_nas_copies_of_metadata_db_are_not_libraries(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import auto_library
    lib = tmp_path / "library"
    (lib / "@eaDir" / "metadata.db").mkdir(parents=True)
    (lib / "@eaDir" / "metadata.db" / "SYNOINDEX").write_bytes(b"x" * 9000)
    (lib / "#recycle").mkdir()
    (lib / "#recycle" / "metadata.db").write_bytes(b"x" * 9000)
    (lib / "metadata.db@SynoEAStream").write_bytes(b"x" * 9000)
    (lib / "metadata.db").write_bytes(b"x" * 100)
    al = object.__new__(auto_library.AutoLibrary)
    al.library_dir = str(lib)
    al.metadb_path = None
    assert al.check_for_existing_library() is True
    assert Path(al.metadb_path) == lib / "metadata.db"


@pytest.mark.parametrize("open_requests, posts", [("source", 1), ("title", 1), (None, 0)])
def test_open_requests_check_only_when_requests_wait(ingest_processor, monkeypatch, open_requests, posts):
    import cwa_external_downloads
    monkeypatch.setattr(cwa_external_downloads, "has_open", lambda: open_requests == "source")
    monkeypatch.setattr(cwa_external_downloads, "list_asked", lambda: [{}] if open_requests == "title" else [])
    sent = []
    monkeypatch.setattr(ingest_processor, "_post_internal_endpoint", lambda path, payload=None: sent.append((path, payload)))
    ingest_processor.notify_requests_waiting()
    assert len(sent) == posts
    if posts:
        assert sent[0] == ("/cwa-internal/external-download-imported", {"check_open": True})
