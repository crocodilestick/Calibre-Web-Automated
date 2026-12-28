# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
from lxml import etree

from cps import config, db, gdriveutils, logger
from cps.services.worker import CalibreTask, STAT_CANCELLED, STAT_ENDED
from flask_babel import lazy_gettext as N_

from ..epub_helper import create_new_metadata_backup


class TaskBackupMetadata(CalibreTask):

    def __init__(self, export_language="en",
                 translated_title="Cover",
                 set_dirty=False,
                 task_message=N_('Backing up Metadata')):
        super(TaskBackupMetadata, self).__init__(task_message)
        self.log = logger.create()
        self.calibre_db = db.CalibreDB(expire_on_commit=False, init=True)
        self.export_language = export_language
        self.translated_title = translated_title
        self.set_dirty = set_dirty

    def run(self, worker_thread):
        if self.set_dirty:
            self.set_all_books_dirty()
        else:
            self.backup_metadata()

    def set_all_books_dirty(self):
        try:
            books = self.calibre_db.session.query(db.Books).all()
            for book in books:
                self.calibre_db.set_metadata_dirty(book.id)
            self.calibre_db.session.commit()
            self._handleSuccess()
        except Exception as ex:
            self.log.debug('Error adding book for backup: ' + str(ex))
            self._handleError('Error adding book for backup: ' + str(ex))
            self.calibre_db.session.rollback()
        self.calibre_db.session.close()

    def flag_books_without_backup(self):
        """Books a library came with may never have been flagged, and then they have no metadata.opf."""
        session = self.calibre_db.session
        flagged = {row.book for row in session.query(db.Metadata_Dirtied.book)}
        for book_id, path in session.query(db.Books.id, db.Books.path).all():
            folder = os.path.join(config.get_book_path(), path)
            if (book_id not in flagged and os.path.isdir(folder)
                    and not os.path.exists(os.path.join(folder, "metadata.opf"))):
                session.add(db.Metadata_Dirtied(book_id))
        session.commit()

    def backup_metadata(self):
        session = self.calibre_db.session
        try:
            if config.config_use_google_drive and not gdriveutils.is_gdrive_ready():
                raise Exception('Google Drive is configured but not ready')
            book_ids = [row.book for row in session.query(db.Metadata_Dirtied).all()]
            custom_columns = (session.query(db.CustomColumns)
                              .filter(db.CustomColumns.mark_for_delete == 0)
                              .filter(db.CustomColumns.datatype.notin_(db.cc_exceptions))
                              .order_by(db.CustomColumns.label).all())
            failed = []
            for i, book_id in enumerate(book_ids, start=1):
                # The end of the maintenance window or a cancel; the rest stay flagged for next time
                if self.stat in (STAT_CANCELLED, STAT_ENDED):
                    self.log.info("Metadata backup stopped after %s of %s books", i - 1, len(book_ids))
                    return
                error = self.backup_book(book_id, custom_columns)
                if error:
                    failed.append((book_id, error))
                self.progress = i / len(book_ids)
            if failed:
                self._handleError('Metadata backup failed for {} of {} books. Book {}: {}'.format(
                    len(failed), len(book_ids), *failed[0]))
            else:
                self._handleSuccess()
        except Exception as ex:
            session.rollback()
            self.log.error('Error creating metadata backup: %s', ex)
            self._handleError('Error creating metadata backup: ' + str(ex))
        finally:
            session.close()

    def backup_book(self, book_id, custom_columns):
        """Write one book's metadata.opf. Returns the error, or None.

        The flag is cleared before the book is read, so an edit made meanwhile flags it again.
        A book that can't be written gets its flag back and is tried again on the next run.
        """
        session = self.calibre_db.session
        session.query(db.Metadata_Dirtied).filter(db.Metadata_Dirtied.book == book_id).delete()
        session.commit()
        book = session.query(db.Books).filter(db.Books.id == book_id).one_or_none()
        if book is None:
            self.log.error("Book {} not found in database".format(book_id))
            return None
        try:
            self.open_metadata(book, custom_columns)
            return None
        except Exception as ex:
            self.log.error('Error creating metadata backup for book %s: %s', book_id, ex)
            session.rollback()
            self.calibre_db.set_metadata_dirty(book_id)
            session.commit()
            return str(ex)

    def open_metadata(self, book, custom_columns):
        # package = self.create_new_metadata_backup(book, custom_columns)
        package = create_new_metadata_backup(book, custom_columns, self.export_language, self.translated_title)
        if config.config_use_google_drive:
            if not gdriveutils.is_gdrive_ready():
                raise Exception('Google Drive is configured but not ready')

            gdriveutils.uploadFileToEbooksFolder(os.path.join(book.path, 'metadata.opf').replace("\\", "/"),
                                                 etree.tostring(package,
                                                                xml_declaration=True,
                                                                encoding='utf-8',
                                                                pretty_print=True).decode('utf-8'),
                                                 True)
        else:
            # ToDo: Handle book folder not found or not readable
            book_metadata_filepath = os.path.join(config.get_book_path(), book.path, 'metadata.opf')
            # prepare finalize everything and output
            doc = etree.ElementTree(package)
            try:
                with open(book_metadata_filepath, 'wb') as f:
                    doc.write(f, xml_declaration=True, encoding='utf-8', pretty_print=True)
            except Exception as ex:
                raise Exception('Writing Metadata failed with error: {} '.format(ex))

    @property
    def name(self):
        return "Metadata backup"

    # needed for logging
    def __str__(self):
        if self.set_dirty:
            return "Queue all books for metadata backup"
        else:
            return "Perform metadata backup"

    @property
    def is_cancellable(self):
        return True
