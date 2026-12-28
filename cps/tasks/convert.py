# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import re
import glob
import shutil
import signal
import tempfile
from shutil import copyfile
from markupsafe import escape
from time import sleep, time
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError
from flask_babel import lazy_gettext as N_

from cps.services import kept_tasks
from cps.services.worker import CalibreTask, STAT_STARTED
from cps import db
from cps import logger, config
from cps.subproc_wrapper import process_open
from flask_babel import gettext as _
from cps.kobo_sync_status import resend_books
from cps.ub import init_db_thread
from cps.file_helper import get_temp_dir

from cps.tasks.mail import TaskEmail
from cps import gdriveutils, helper
from cps.constants import SUPPORTED_CALIBRE_BINARIES
from cps.library.kepub_names import encoded_names, plain_names
from cps.library.writer import WriterError, get_writer
from cps.paths import comic_args, no_stock_cover_args, parse_convert_args
from cps.string_helper import strip_whitespaces
from cps.utils import epub_xml

log = logger.create()

current_milli_time = lambda: int(round(time() * 1000))



def _record_origin(book_id, new_format, old_format):
    """Remember that this format was converted here, e.g. so a stale KEPUB can be
    rebuilt from its EPUB later (#1452)."""
    try:
        from cwa_db import CWA_DB
        CWA_DB().format_origin_set(book_id, new_format, old_format)
    except Exception as ex:
        log.debug("Could not record the origin of %s for book %s: %s", new_format, book_id, ex)


def _touch_book(local_db, book_id):
    """Mark the book changed, as calibre does when a format is added, so Kobo sync
    of selected shelves sends a book that just got a Kobo format (#323)."""
    local_db.session.query(db.Books).filter(db.Books.id == book_id).update(
        {db.Books.last_modified: datetime.now(timezone.utc)}, synchronize_session=False)


def _stored_path(local_db, book_id, book_format):
    """Where a format of the book is right now, without its extension; None if it has none.
    Asks the database, not the session: an edit may have renamed the folder meanwhile."""
    row = local_db.session.query(db.Books.path, db.Data.name).filter(
        db.Data.book == db.Books.id, db.Books.id == book_id,
        db.Data.format == book_format.upper()).first()
    return os.path.join(config.get_book_path(), row[0], row[1]) if row else None


class TaskConvert(CalibreTask):
    kept = False        # whether services/kept_tasks.py has a note of it
    stopped = False     # the server is shutting down, and its converter was told to stop too

    def __init__(self, file_path, book_id, task_message, settings, ereader_mail, user=None):
        super(TaskConvert, self).__init__(task_message)
        self.worker_thread = None
        self.file_path = file_path
        self.book_id = book_id
        self.title = ""
        self.settings = settings
        self.ereader_mail = ereader_mail
        self.user = user

        self.results = dict()

    @property
    def stat(self):
        return self._stat

    @stat.setter
    def stat(self, x):
        self._stat = x
        if self.kept and x == STAT_STARTED:
            kept_tasks.started(self.id)
        elif self.kept and self.dead and not self.stopped:
            kept_tasks.forget(self.id)

    def run(self, worker_thread):
        self.worker_thread = worker_thread
        if config.config_use_google_drive:
            worker_db = db.CalibreDB(expire_on_commit=False, init=True)
            cur_book = worker_db.get_book(self.book_id)
            self.title = cur_book.title
            data = worker_db.get_book_format(self.book_id, self.settings['old_book_format'])
            df = gdriveutils.getFileFromEbooksFolder(cur_book.path,
                                                     data.name + "." + self.settings['old_book_format'].lower())
            df_cover = gdriveutils.getFileFromEbooksFolder(cur_book.path, "cover.jpg")
            if df:
                datafile_cover = None
                datafile = os.path.join(config.get_book_path(),
                                        cur_book.path,
                                        data.name + "." + self.settings['old_book_format'].lower())
                if df_cover:
                    datafile_cover = os.path.join(config.get_book_path(),
                                                  cur_book.path, "cover.jpg")
                if not os.path.exists(os.path.join(config.get_book_path(), cur_book.path)):
                    os.makedirs(os.path.join(config.get_book_path(), cur_book.path))
                df.GetContentFile(datafile)
                if df_cover:
                    df_cover.GetContentFile(datafile_cover)
                worker_db.session.close()
            else:
                # ToDo Include cover in error handling
                error_message = _("%(format)s not found on Google Drive: %(fn)s",
                                  format=self.settings['old_book_format'],
                                  fn=data.name + "." + self.settings['old_book_format'].lower())
                worker_db.session.close()
                return self._handleError(error_message)

        filename = self._convert_ebook_format()
        if config.config_use_google_drive:
            os.remove(self.file_path + '.' + self.settings['old_book_format'].lower())
            if df_cover:
                os.remove(os.path.join(config.config_calibre_dir, cur_book.path, "cover.jpg"))

        if filename:
            if config.config_use_google_drive:
                # Upload files to gdrive
                gdriveutils.updateGdriveCalibreFromLocal()
                self._handleSuccess()
            if self.ereader_mail:
                # if we're sending to E-Reader after converting, create a one-off task and run it immediately
                # todo: figure out how to incorporate this into the progress
                try:
                    EmailText = N_(u"%(book)s send to E-Reader", book=escape(self.title))                    
                    for email in self.ereader_mail.split(','):
                        email = strip_whitespaces(email)
                        helper.queue_book_email(self.user, TaskEmail(self.settings['subject'],
                                                                     self.results["path"],
                                                                     filename,
                                                                     self.settings,
                                                                     email,
                                                                     EmailText,
                                                                     self.settings['body'],
                                                                     id=self.book_id,
                                                                     internal=True),
                                                self.settings['new_book_format'])
                except Exception as ex:
                    return self._handleError(str(ex))

    def _convert_ebook_format(self):
        error_message = None
        local_db = db.CalibreDB(expire_on_commit=False, init=True)
        book_id = self.book_id
        # The book may have been renamed while this task waited.
        file_path = self.file_path
        if not config.config_use_google_drive:
            file_path = _stored_path(local_db, book_id, self.settings['old_book_format']) or file_path
        format_old_ext = '.' + self.settings['old_book_format'].lower()
        format_new_ext = '.' + self.settings['new_book_format'].lower()

        # check to see if destination format already exists - or if book is in database
        # if it does - mark the conversion task as complete and return a success
        # this will allow to send to E-Reader workflow to continue to work
        if os.path.isfile(file_path + format_new_ext) or\
                local_db.get_book_format(self.book_id, self.settings['new_book_format']):
            log.info("Book id %d already converted to %s", book_id, format_new_ext)
            cur_book = local_db.get_book(book_id)
            self.title = cur_book.title
            self.results['path'] = cur_book.path
            self.results['title'] = self.title
            new_format = local_db.session.query(db.Data).filter(db.Data.book == book_id)\
                .filter(db.Data.format == self.settings['new_book_format'].upper()).one_or_none()
            if not new_format:
                new_format = db.Data(name=os.path.basename(file_path),
                                     book_format=self.settings['new_book_format'].upper(),
                                     book=book_id, uncompressed_size=os.path.getsize(file_path + format_new_ext))
                try:
                    local_db.session.merge(new_format)
                    _touch_book(local_db, book_id)
                    local_db.session.commit()
                except SQLAlchemyError as e:
                    local_db.session.rollback()
                    log.error("Database error: %s", e)
                    local_db.session.close()
                    self._handleError(N_("Oops! Database Error: %(error)s.", error=e))
                    return
            # The book has this format: a second run would replace it, and it may be a file
            # someone added. Only a file that has gone missing is made again.
            if os.path.isfile(file_path + format_new_ext):
                self._handleSuccess()
                local_db.session.close()
                return os.path.basename(file_path + format_new_ext)
        else:
            log.info("Book id %d - target format of %s does not exist. Moving forward with convert.",
                     book_id,
                     format_new_ext)

        # Converted in a folder of its own and moved to the book when it is complete, so a
        # restart leaves no half file with the book, and renaming the book does no harm.
        work_dir = tempfile.mkdtemp(prefix="convert_", dir=get_temp_dir())
        try:
            output = os.path.join(work_dir, "book" + format_new_ext)
            check, error_message = self._convert(local_db, file_path, output, format_old_ext, format_new_ext)
            if check is None:
                local_db.session.close()
                return
            if not config.config_use_google_drive:
                source = _stored_path(local_db, book_id, self.settings['old_book_format'])
                if check != 0 and source and source != file_path:
                    log.info("Book id %d was renamed while it was being converted, trying again", book_id)
                    file_path = source
                    check, error_message = self._convert(local_db, file_path, output,
                                                         format_old_ext, format_new_ext)
            if check == 0 and os.path.isfile(output):
                file_path = self._store(local_db, file_path, output, format_new_ext)
        except OSError as ex:
            check, error_message = 1, N_("Ebook-converter failed: %(error)s", error=ex)
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

        self.stopped = check == -signal.SIGTERM
        if check == 0:
            local_db.session.expire_all()
            cur_book = local_db.get_book(book_id)
            if os.path.isfile(file_path + format_new_ext):
                new_format = local_db.session.query(db.Data).filter(db.Data.book == book_id) \
                    .filter(db.Data.format == self.settings['new_book_format'].upper()).one_or_none()
                if not new_format:
                    new_format = db.Data(name=os.path.basename(file_path),
                                         book_format=self.settings['new_book_format'].upper(),
                                         book=book_id, uncompressed_size=os.path.getsize(file_path + format_new_ext))
                    try:
                        local_db.session.merge(new_format)
                        _touch_book(local_db, book_id)
                        local_db.session.commit()
                        _record_origin(book_id, self.settings['new_book_format'], self.settings['old_book_format'])
                        if (self.settings['new_book_format'].upper() in ['KEPUB', 'EPUB', 'EPUB3']
                                and not self.settings.get('for_a_download')):
                            ub_session = init_db_thread()
                            resend_books([book_id], session=ub_session)
                            ub_session.close()
                    except SQLAlchemyError as e:
                        local_db.session.rollback()
                        log.error("Database error: %s", e)
                        local_db.session.close()
                        self._handleError(error_message)
                        return
                self.results['path'] = cur_book.path
                self.title = cur_book.title
                self.results['title'] = self.title
                if not config.config_use_google_drive:
                    self._handleSuccess()
                return os.path.basename(file_path + format_new_ext)
            else:
                error_message = N_('%(format)s format not found on disk', format=format_new_ext.upper())
        local_db.session.close()
        log.info("ebook converter failed with error while converting book")
        if not error_message:
            error_message = N_('Ebook converter failed with unknown error')
        else:
            log.error(error_message)
        self._handleError(error_message)
        return

    def _convert(self, local_db, file_path, output, format_old_ext, format_new_ext):
        """(exit code, error message); the exit code is None when there is no converter."""
        # calibre writes KEPUB itself, so a missing kepubify (pip installs) no longer fails the task.
        if (config.config_kepubifypath and os.path.isfile(config.config_kepubifypath)
                and format_old_ext == '.epub' and format_new_ext == '.kepub'):
            return self._convert_kepubify(file_path, output, format_old_ext)
        # check if calibre converter-executable is existing
        converter = config.config_converterpath
        if not converter or not os.path.exists(converter):
            self._handleError(N_("Calibre ebook-convert %(tool)s not found", tool=converter or "(not installed)"))
            return None, None
        has_cover = local_db.get_book(self.book_id).has_cover
        return self._convert_calibre(file_path, output, format_old_ext, format_new_ext, has_cover)

    def _store(self, local_db, file_path, output, format_new_ext):
        """Put the converted file next to the book, wherever that is now. Returns its path
        without the extension."""
        for attempt in range(3):
            if not config.config_use_google_drive:
                file_path = _stored_path(local_db, self.book_id, self.settings['old_book_format']) or file_path
            unfinished = file_path + format_new_ext + ".tmp"
            try:
                copyfile(output, unfinished)
                os.replace(unfinished, file_path + format_new_ext)
                return file_path
            except FileNotFoundError:  # renamed since the line above asked
                if attempt == 2:
                    raise
                sleep(0.5)

    def _convert_kepubify(self, file_path, output, format_old_ext):
        filename = file_path + format_old_ext
        export_dir = None
        if config.config_embed_metadata and config.config_binariesdir:
            export_dir, exported = helper.do_calibre_export(self.book_id, format_old_ext[1:])
            if export_dir:
                filename = os.path.join(export_dir, exported + format_old_ext)
        try:
            return self._run_kepubify(filename, output)
        finally:
            if export_dir:
                shutil.rmtree(export_dir, ignore_errors=True)

    def _run_kepubify(self, filename, output):
        temp_file_path = tempfile.mkdtemp(prefix="kepub_", dir=os.path.dirname(output))
        quotes = [1, 3]
        try:
            command = [config.config_kepubifypath, plain_names(filename, temp_file_path), '-o', temp_file_path, '-i']
            p = process_open(command, quotes)
        except OSError as e:
            return 1, N_("Kepubify-converter failed: %(error)s", error=e)
        self.progress = 0.01
        while True:
            nextline = p.stdout.readlines()
            nextline = [x.strip('\n') for x in nextline if x != '\n']
            for line in nextline:
                log.debug(line)
            if p.poll() is not None:
                break

        # process returncode
        check = p.returncode

        # move file
        if check == 0:
            converted_file = glob.glob(os.path.join(glob.escape(temp_file_path), "*.kepub.epub"))
            if len(converted_file) != 1:
                return 1, N_("Converted file not found or more than one file in folder %(folder)s",
                             folder=temp_file_path)
            encoded_names(converted_file[0], filename)
            epub_xml.tidy(converted_file[0])
            os.replace(converted_file[0], output)
        return check, None

    def _convert_calibre(self, file_path, output, format_old_ext, format_new_ext, has_cover):
        path_tmp_opf = None
        try:
            # path_tmp_opf = self._embed_metadata()
            if config.config_embed_metadata:
                calibredb_binarypath = os.path.join(config.config_binariesdir, SUPPORTED_CALIBRE_BINARIES["calibredb"])
                my_env = os.environ.copy()
                if config.config_calibre_split:
                    my_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = os.path.join(config.config_calibre_dir, "metadata.db")
                    library_path = config.config_calibre_split_dir
                else:
                    library_path = config.config_calibre_dir

                # Through the library writer: it waits for any other calibredb on this
                # library instead of failing with "Another calibre program is running".
                try:
                    opf = get_writer(library_path, kind="calibredb", calibredb=calibredb_binarypath,
                                     env=my_env).show_metadata_opf(self.book_id)
                except WriterError as ex:
                    error_message = str(ex)
                    for ele in (ex.output or "").splitlines():
                        if ele.strip() and not ele.startswith('Traceback') and not ele.startswith('  File'):
                            error_message = N_("Calibre failed with error: %(error)s", error=ele)
                    return ex.returncode or 1, error_message
                path_tmp_opf = os.path.join(os.path.dirname(output), "metadata_" + str(uuid4()) + ".opf")
                with open(path_tmp_opf, 'wb') as fd:
                    fd.write(opf)
            quotes = [1, 2]
            command = [config.config_converterpath, (file_path + format_old_ext),
                       output, *no_stock_cover_args(format_new_ext),
                       *comic_args(format_old_ext, parse_convert_args(config.config_calibre))]
            quotes_index = len(command)
            if config.config_embed_metadata:
                quotes.append(quotes_index + 1)
                command.extend(['--from-opf', path_tmp_opf])
                cover_file = os.path.join(os.path.dirname(file_path), 'cover.jpg')
                # calibre gives up on the whole conversion when the file isn't there
                if has_cover and os.path.isfile(cover_file):
                    quotes.append(quotes_index + 3)
                    command.extend(['--cover', cover_file])
                quotes_index = len(command)
            if config.config_calibre:
                parameters = re.findall(r"(--[\w-]+)(?:(\s(?:(\".+\")|(?:.+?)))(?:\s|$))?",
                                        config.config_calibre, re.IGNORECASE | re.UNICODE)
                if parameters:
                    for param in parameters:
                        command.append(strip_whitespaces(param[0]))
                        quotes_index += 1
                        if param[1] != "":
                            parsed = strip_whitespaces(param[1]).strip("\"")
                            command.append(parsed)
                            quotes.append(quotes_index)
                            quotes_index += 1
            p = process_open(command, quotes, newlines=False)
        except OSError as e:
            return 1, N_("Ebook-converter failed: %(error)s", error=e)

        while p.poll() is None:
            nextline = p.stdout.readline()
            if isinstance(nextline, bytes):
                nextline = nextline.decode('utf-8', errors="ignore").strip('\r\n')
            if nextline:
                log.debug(nextline)
            # parse progress string from calibre-converter
            progress = re.search(r"(\d+)%\s.*", nextline)
            if progress:
                self.progress = int(progress.group(1)) / 100
                if config.config_use_google_drive:
                    self.progress *= 0.9

        # process returncode
        check = p.returncode
        calibre_traceback = p.stderr.readlines()
        error_message = ""
        for ele in calibre_traceback:
            ele = ele.decode('utf-8', errors="ignore").strip('\n')
            log.debug(ele)
            if not ele.startswith('Traceback') and not ele.startswith('  File'):
                error_message = N_("Calibre failed with error: %(error)s", error=ele)
        return check, error_message

    @property
    def name(self):
        return N_("Convert")

    def __str__(self):
        if self.ereader_mail:
            return "Convert Book {} and mail it to {}".format(self.book_id, self.ereader_mail)
        else:
            return "Convert Book {}".format(self.book_id)

    @property
    def is_cancellable(self):
        return False
