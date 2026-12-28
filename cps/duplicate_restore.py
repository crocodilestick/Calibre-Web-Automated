# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The backups duplicate resolution makes of the copies it deletes, and putting one back.

A resolution writes processed_books/duplicate_resolutions/<time>_group_<hash>/book_<id>/, the
book's whole folder. Once a copy is back in the library its folder is renamed to
book_<id>.restored_<new id>, so the backup stays and can't be restored twice.
"""

import glob
import json
import os
import re

from lxml import etree

from . import calibre_db, config, constants, db, libraries, logger, paths as cwa_paths, ub
from .library.writer import get_writer

log = logger.create()

_RESTORED = re.compile(r"book_\d+\.restored_(\d+)$")
_BOOK_FORMATS = {ext.lower() for ext in constants.EXTENSIONS_UPLOAD} | constants.EXTENSIONS_AUDIO | {'doc', 'cbt'}
RESTORE_TIMEOUT = 300
LIBRARIES_FILE = "cwa_libraries.json"


def write_metadata(book, folder):
    """The book's details as the database has them, for a restore: the metadata.opf in its
    folder is up to a day old, and a fresh import has none yet."""
    from .epub_helper import create_new_metadata_backup
    try:
        columns = (calibre_db.session.query(db.CustomColumns)
                   .filter(db.CustomColumns.mark_for_delete == 0)
                   .filter(db.CustomColumns.datatype.notin_(db.cc_exceptions))
                   .order_by(db.CustomColumns.label).all())
        package = create_new_metadata_backup(book, columns, "en", "Cover")
        etree.ElementTree(package).write(os.path.join(folder, "metadata.opf"), xml_declaration=True,
                                         encoding="utf-8", pretty_print=True)
    except Exception as ex:
        log.warning("[cwa-duplicates] Could not write the details of book %s to its backup: %s", book.id, ex)


def _library_ids(book):
    return [library.id for library in libraries.of_book(book.id, ub.session.query(ub.Library).all())]


def write_libraries(book, folder):
    """Which libraries have the book and who added it, so a restore shows it to nobody new."""
    added = ub.session.query(ub.BookAdded).filter(ub.BookAdded.book_id == book.id,
                                                  ub.BookAdded.book_uuid == book.uuid).first()
    with open(os.path.join(folder, LIBRARIES_FILE), "w", encoding="utf-8") as f:
        json.dump({"libraries": _library_ids(book), "user_id": added.user_id if added else None,
                   "via": added.via if added else libraries.library_books.LOOSE}, f)


def _put_in_libraries(book_id, folder, kept_id):
    """The libraries the copy was in. A backup from before they were noted gets those of the book
    that was kept, which took them over."""
    try:
        with open(os.path.join(folder, LIBRARIES_FILE), encoding="utf-8") as f:
            saved = json.load(f)
    except FileNotFoundError:
        from .book_filter import whole_library
        with whole_library():
            kept = calibre_db.get_book(kept_id)
            saved = {"libraries": _library_ids(kept) if kept else []}
    known = {library_id for (library_id,) in ub.session.query(ub.Library.id)}
    ub.session.commit()  # record() writes app.db on a connection of its own
    place = libraries.library_books.Place(tuple(i for i in saved["libraries"] if i in known), (),
                                          saved.get("user_id"), saved.get("via") or libraries.library_books.LOOSE)
    libraries.library_books.record(ub.app_DB_path, libraries._metadata_db(), [{"book_id": book_id, "place": place}])


def backups(entry):
    """(folders still to restore, ids of the books already restored) of one resolution."""
    root = glob.escape(cwa_paths.processed_books_dir("duplicate_resolutions"))
    waiting, restored = [], []
    for book_id in entry["deleted_book_ids"]:
        pattern = os.path.join(root, "*_group_{}".format(entry["group_hash"][:8]), "book_{}".format(int(book_id)))
        waiting += glob.glob(pattern)
        restored += [int(_RESTORED.search(f).group(1)) for f in glob.glob(pattern + ".restored_*")
                     if _RESTORED.search(f)]
    return waiting, restored


def _writer():
    env = os.environ.copy()
    library = config.get_book_path()
    if config.config_calibre_split:
        env["CALIBRE_OVERRIDE_DATABASE_PATH"] = os.path.join(config.config_calibre_dir, "metadata.db")
    calibredb = os.path.join(config.config_binariesdir, constants.SUPPORTED_CALIBRE_BINARIES["calibredb"]) \
        if config.config_binariesdir else None
    return get_writer(library, kind="calibredb", calibredb=calibredb, env=env)


def restore_folder(folder, kept_id):
    """Add the book in a backup folder to the library again. Returns its new id."""
    writer = _writer()
    ids = writer.add_folder(folder, timeout=RESTORE_TIMEOUT).book_ids
    if not ids:
        raise RuntimeError("calibre added no book from {}".format(folder))
    book_id = ids[0]
    try:
        # calibre passes over files it doesn't take for books when it reads a folder, such as audio
        calibre_db.ensure_session()
        calibre_db.session.expire_all()
        present = {fmt.lower() for (fmt,) in calibre_db.session.query(db.Data.format).filter(db.Data.book == book_id)}
        for name in sorted(os.listdir(folder)):
            ext = os.path.splitext(name)[1][1:].lower()
            if ext in _BOOK_FORMATS and ext not in present:
                writer.add_format(book_id, os.path.join(folder, name), timeout=RESTORE_TIMEOUT)
                present.add(ext)
        _put_in_libraries(book_id, folder, kept_id)
    except Exception:
        writer.remove_books([book_id])  # half a book, and the next try would add another
        raise
    os.rename(folder, "{}.restored_{}".format(folder, book_id))
    return book_id
