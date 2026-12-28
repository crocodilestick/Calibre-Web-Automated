# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import glob
import os
import random
import io
import mimetypes
import time
import unicodedata
import re
import regex
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
import threading
import zipfile
import socket
from datetime import datetime, timedelta, timezone
import requests
import unidecode
from PIL import ExifTags, Image as PILImage, ImageOps
from uuid import uuid4

from flask import has_request_context, request, send_from_directory, make_response, abort, Response
from flask_babel import gettext as _
from flask_babel import lazy_gettext as N_
from flask_babel import get_locale
from .cw_login import current_user
from sqlalchemy.orm import object_session
from sqlalchemy.sql.expression import true, false, and_, or_, text, func
from sqlalchemy.exc import InvalidRequestError, OperationalError
from werkzeug.datastructures import FileStorage, Headers
from werkzeug.security import generate_password_hash
from markupsafe import escape
from urllib.parse import quote, urljoin, urlparse

try:
    from . import cw_advocate
    from .cw_advocate.exceptions import ProxyDisabledException, UnacceptableAddressException
    use_advocate = True
except ImportError as e:
    use_advocate = False
    advocate = requests
    UnacceptableAddressException = MissingSchema = BaseException
    class ProxyDisabledException(Exception):
        """Only advocate raises it."""

from .ereader_emails import parse_ereader_email, format_ereader_email
from . import calibre_db, cli_param
from .string_helper import strip_whitespaces
from .tasks.convert import TaskConvert
from . import logger, config, constants, db, drawn_cover, ub, fs, spa
from . import gdriveutils as gd
from .constants import (STATIC_DIR as _STATIC_DIR, CACHE_TYPE_THUMBNAILS, THUMBNAIL_TYPE_COVER, THUMBNAIL_TYPE_SERIES,
                        SUPPORTED_CALIBRE_BINARIES)
from .subproc_wrapper import process_wait, process_open

# Track books with pending thumbnail generation to prevent duplicate tasks:
# book id -> its task, a job id (CWA_TASKS=jobs), or None while it is being queued
_pending_thumbnail_books = {}
_pending_thumbnail_lock = threading.Lock()

import sys
sys.path.insert(1, '/app/calibre-web-automated/scripts/')
from cwa_db import CWA_DB
from .services import kept_tasks, task_jobs
from .services.worker import WorkerThread, STAT_FINISH_SUCCESS, wait_for
from .tasks.mail import TaskEmail
from .tasks.thumbnail import TaskClearCoverThumbnailCache, TaskGenerateCoverThumbnails
from .tasks.metadata_backup import TaskBackupMetadata
from .file_helper import get_temp_dir
from .utils import epub_xml
from .utils.epub_layout_meta import read_layout_metas, restore_layout_metas
from .epub_helper import get_content_opf, create_new_metadata_backup, updateEpub, replace_metadata
from .embed_helper import do_calibre_export
from .library.kepub_names import encoded_names, left_out, plain_names

log = logger.create()


def _directory_contains_only_nfs_placeholders(path):
    try:
        entries = os.listdir(path)
    except OSError:
        return False
    return bool(entries) and all(entry.startswith(".nfs") for entry in entries)

try:
    from wand.image import Image
    from wand.exceptions import MissingDelegateError
    use_IM = True
except (ImportError, RuntimeError) as e:
    log.debug('Cannot import Image, generating covers from non jpg files will not work: %s', e)
    use_IM = False
    MissingDelegateError = BaseException


# Convert existing book entry to new format
def convert_book_format(book_id, calibre_path, old_book_format, new_book_format, user_id,
                        ereader_mail=None, subject=None, blocking=False, starts=0, message=None):
    # It becomes the ending of a file name: "/../../x" would write outside the book's folder.
    if not re.fullmatch(r"[A-Za-z0-9]+", new_book_format):
        return _("%(format)s is not a book format", format=new_book_format)
    book = calibre_db.get_book(book_id)
    if not book:
        error_message = _("Book not found: %(book)s", book=book_id)
        log.error("convert_book_format: %s", error_message)
        return error_message
    data = calibre_db.get_book_format(book.id, old_book_format)
    if not data:
        error_message = _("%(format)s format not found for book id: %(book)d", format=old_book_format, book=book_id)
        log.error("convert_book_format: %s", error_message)
        return error_message
    file_path = os.path.join(calibre_path, book.path, data.name)
    if config.config_use_google_drive:
        if not gd.getFileFromEbooksFolder(book.path, data.name + "." + old_book_format.lower()):
            error_message = _("%(format)s not found on Google Drive: %(fn)s",
                              format=old_book_format, fn=data.name + "." + old_book_format.lower())
            return error_message
    else:
        if not os.path.exists(file_path + "." + old_book_format.lower()):
            error_message = _("%(format)s not found: %(fn)s",
                              format=old_book_format, fn=data.name + "." + old_book_format.lower())
            return error_message
    # read settings and append converter task to queue
    if ereader_mail:
        settings = config.get_mail_settings()
        if not subject or not subject.strip():
            subject = _('Send to eReader')
        settings['subject'] = subject
        settings['body'] = _('This Email has been sent via Calibre-Web Automated.')
    else:
        settings = dict()
    if not message:     # one that is queued again brings its own: the link needs a request
        link = '<a href="{}">{}</a>'.format(spa.address('book/{}'.format(book.id)), escape(book.title))  # prevent xss
        message = "{} -> {}: {}".format(old_book_format.upper(), new_book_format.upper(), link)
    settings['old_book_format'] = old_book_format
    settings['new_book_format'] = new_book_format
    # A device is waiting for this very file: it has the book then, and must not be sent it again.
    settings['for_a_download'] = blocking
    task = TaskConvert(file_path, book.id, message, settings, ereader_mail, user_id)
    if not blocking and not task_jobs.active():     # nobody waits for a blocking one after a restart
        task.kept = True
        kept_tasks.keep(task.id, starts, book_id=book_id, old_book_format=old_book_format,
                              new_book_format=new_book_format, user_id=user_id,
                              ereader_mail=ereader_mail, subject=subject and str(subject), message=message)
    WorkerThread.add(user_id, task)
    if blocking:
        finished, stat, error = wait_for(task, 120)
        if not finished:
            return _("Conversion timed out for book id: %(book)d", book=book_id)
        if stat != STAT_FINISH_SUCCESS:
            return error or _("Conversion failed for book id: %(book)d", book=book_id)
    return None


def queue_kept_tasks():
    """Conversions and emails of a web worker that is gone (services/kept_tasks.py)."""
    def add(email=False, **task):
        try:
            if email:
                task.pop("starts")
                return send_mail(convert=0, calibrepath=config.get_book_path(), **task)
            return convert_book_format(calibre_path=config.get_book_path(), **task)
        finally:
            calibre_db.session.close()
    return kept_tasks.queue_again(add)


def queue_book_email(user_id, task, book_format):
    """Queue a TaskEmail with a book, and keep it over a restart until it is being sent."""
    if not task_jobs.active():
        task.kept = True
        kept_tasks.keep(task.id, email=True, book_id=task.book_id, book_format=book_format,
                        ereader_mail=task.recipient, user_id=user_id, subject=str(task.subject))
    WorkerThread.add(user_id, task)


# Texts are not lazy translated as they are supposed to get send out as is
def send_test_mail(ereader_mail, user_name):
    for email in ereader_mail.split(','):
        email = strip_whitespaces(email)
        WorkerThread.add(user_name, TaskEmail(_('Calibre-Web Automated Test Email'), None, None,
                         config.get_mail_settings(), email, N_("Test Email"),
                                              _('This Email has been sent via Calibre-Web Automated.')))
    return


# Send registration email or password reset email, depending on parameter resend (False means welcome email)
def send_registration_mail(e_mail, user_name, default_password, resend=False):
    txt = "Hi %s!\r\n" % user_name
    if not resend:
        txt += "Your account at Calibre-Web Automated has been created.\r\n"
    txt += "Please log in using the following information:\r\n"
    txt += "Username: %s\r\n" % user_name
    txt += "Password: %s\r\n" % default_password
    txt += "Don't forget to change your password after your first login.\r\n"
    txt += "Regards,\r\n\r\n"
    txt += "Calibre-Web Automated"
    WorkerThread.add(None, TaskEmail(
        subject=_('Get Started with Calibre-Web Automated'),
        filepath=None,
        attachment=None,
        settings=config.get_mail_settings(),
        recipient=e_mail,
        task_message=N_("Registration Email for user: %(name)s", name=user_name),
        text=txt
    ))
    return


def check_send_to_ereader_with_converter(formats):
    book_formats = list()
    if 'MOBI' in formats and 'EPUB' not in formats:
        book_formats.append({'format': 'Epub',
                             'convert': 1,
                             'text': _('Convert %(orig)s to %(format)s and send to eReader',
                                       orig='Mobi',
                                       format='Epub')})
    if 'AZW3' in formats and 'EPUB' not in formats:
        book_formats.append({'format': 'Epub',
                             'convert': 2,
                             'text': _('Convert %(orig)s to %(format)s and send to eReader',
                                       orig='Azw3',
                                       format='Epub')})
    return book_formats


def check_send_to_ereader(entry):
    """
        returns all available book formats for sending to eReader
    """
    formats = list()
    book_formats = list()
    if len(entry.data):
        for ele in iter(entry.data):
            if ele.uncompressed_size < config.mail_size:
                formats.append(ele.format)
        if 'EPUB' in formats:
            book_formats.append({'format': 'Epub',
                                 'convert': 0,
                                 'text': _('Send %(format)s to eReader', format='Epub')})
        if 'PDF' in formats:
            book_formats.append({'format': 'Pdf',
                                 'convert': 0,
                                 'text': _('Send %(format)s to eReader', format='Pdf')})
        if 'AZW' in formats:
            book_formats.append({'format': 'Azw',
                                 'convert': 0,
                                 'text': _('Send %(format)s to eReader', format='Azw')})
        if config.config_converterpath:
            book_formats.extend(check_send_to_ereader_with_converter(formats))
        return book_formats
    else:
        log.error('Cannot find book entry %d', entry.id)
        return None


# Files are processed in the following order/priority:
# 1: If epub file is existing, it's directly send to eReader email,
# 2: If mobi file is existing, it's converted and send to eReader email,
# 3: If Pdf file is existing, it's directly send to eReader email
def send_mail(book_id, book_format, convert, ereader_mail, calibrepath, user_id, subject=None):
    """Send email with attachments"""
    book = calibre_db.get_book(book_id)

    if convert == 1:
        # returns None if success, otherwise errormessage
        return convert_book_format(book_id, calibrepath, 'mobi', book_format.lower(), user_id, ereader_mail, subject)
    if convert == 2:
        # returns None if success, otherwise errormessage
        return convert_book_format(book_id, calibrepath, 'azw3', book_format.lower(), user_id, ereader_mail, subject)

    if not subject or not subject.strip():
        subject = _("Send to eReader")

    for entry in iter(book.data):
        if entry.format.upper() == book_format.upper():
            converted_file_name = entry.name + '.' + book_format.lower()
            link = '<a href="/book/{}">{}</a>'.format(book_id, escape(book.title))
            email_text = N_("%(book)s send to eReader", book=link)
            for email in ereader_mail.split(','):
                email = strip_whitespaces(email)
                queue_book_email(user_id, TaskEmail(subject, book.path, converted_file_name,
                                                    config.get_mail_settings(), email,
                                                    email_text, _('This Email has been sent via Calibre-Web Automated.'), book.id),
                                 book_format)
            return None
    return _("The requested file could not be read. Maybe wrong permissions?")


def get_valid_filename(value, replace_whitespace=True, chars=128):
    """
    Return a sanitized filename (max length chars) mirroring shared sanitizer.
    Uses cps.utils.filename_sanitizer if available; falls back to legacy logic if import fails.
    """
    get_valid_filename_shared = None
    try:
        from cps.utils.filename_sanitizer import get_valid_filename_shared  # type: ignore
    except ModuleNotFoundError:
        # Attempt path adjustment (similar to scripts/cover_enforcer)
        try:  # pragma: no cover
            import sys as _sys, os as _os
            project_root = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), '..'))
            if project_root not in _sys.path:
                _sys.path.insert(0, project_root)
            from cps.utils.filename_sanitizer import get_valid_filename_shared  # type: ignore
        except Exception as ex:  # pragma: no cover
            log.debug('Shared filename sanitizer import failed (%s); using legacy implementation', ex)
            get_valid_filename_shared = None  # type: ignore
    except Exception as ex:  # pragma: no cover
        log.debug('Unexpected sanitizer import error (%s); using legacy implementation', ex)
        get_valid_filename_shared = None  # type: ignore

    if callable(get_valid_filename_shared):  # type: ignore
        try:
            return get_valid_filename_shared(
                value,
                replace_whitespace=replace_whitespace,
                chars=chars,
                unicode_filename=bool(config.config_unicode_filename)
            )
        except Exception as ex:  # pragma: no cover
            log.debug('Shared sanitizer execution failed (%s); falling back to legacy logic', ex)

    # Legacy local implementation (must mirror shared logic)
    if not isinstance(value, str):
        value = str(value) if value is not None else ""
    if value[-1:] == '.':
        value = value[:-1]+'_'
    value = value.replace("/", "_").replace(":", "_").strip('\0')
    value = unicodedata.normalize("NFC", value)
    if config.config_unicode_filename:
        try:
            value = (unidecode.unidecode(value))
        except Exception:  # pragma: no cover
            pass
    if replace_whitespace:
        value = re.sub(r'[*+:\\"/<>?]+', '_', value, flags=re.U)
        value = re.sub(r'[|]+', ',', value, flags=re.U)
    value = strip_whitespaces(value.encode('utf-8')[:chars].decode('utf-8', errors='ignore'))
    if not value:
        raise ValueError("Filename cannot be empty")
    return value


def split_authors(values):
    authors_list = []
    for value in values:
        authors = re.split('[&;]', value)
        for author in authors:
            commas = author.count(',')
            if commas == 1:
                author_split = author.split(',')
                authors_list.append(strip_whitespaces(author_split[1]) + ' ' + strip_whitespaces(author_split[0]))
            elif commas > 1:
                authors_list.extend([strip_whitespaces(x) for x in author.split(',')])
            else:
                authors_list.append(strip_whitespaces(author))
    return authors_list


def get_sorted_author(value):
    value2 = None
    try:
        if ',' not in value:
            regexes = [r"^(JR|SR)\.?$", r"^I{1,3}\.?$", r"^IV\.?$"]
            combined = "(" + ")|(".join(regexes) + ")"
            value = value.split(" ")
            if re.match(combined, value[-1].upper()):
                if len(value) > 1:
                    value2 = value[-2] + ", " + " ".join(value[:-2]) + " " + value[-1]
                else:
                    value2 = value[0]
            elif len(value) == 1:
                value2 = value[0]
            else:
                value2 = value[-1] + ", " + " ".join(value[:-1])
        else:
            value2 = value
    except Exception as ex:
        log.error("Sorting author %s failed: %s", value, ex)
        if isinstance(list, value2):
            value2 = value[0]
        else:
            value2 = value
    return value2


def edit_book_read_status(book_id, read_status=None):
    if not config.config_read_column:
        book = ub.session.query(ub.ReadBook).filter(and_(ub.ReadBook.user_id == int(current_user.id),
                                                         ub.ReadBook.book_id == book_id)).first()
        if book:
            if read_status is None:
                if book.read_status == ub.ReadBook.STATUS_FINISHED:
                    book.read_status = ub.ReadBook.STATUS_UNREAD
                else:
                    book.read_status = ub.ReadBook.STATUS_FINISHED
            else:
                book.read_status = ub.ReadBook.STATUS_FINISHED if read_status else ub.ReadBook.STATUS_UNREAD
        else:
            read_book = ub.ReadBook(user_id=current_user.id, book_id=book_id)
            read_book.read_status = ub.ReadBook.STATUS_FINISHED
            book = read_book
        if not book.kobo_reading_state:
            book.kobo_reading_state = ub.kobo_state_for(int(current_user.id), book_id)
        ub.session.merge(book)
        ub.session_commit("Book {} readbit toggled".format(book_id))
    else:
        try:
            calibre_db.create_functions(config)
            book = calibre_db.get_filtered_book(book_id, True)
            book_read_status = getattr(book, 'custom_column_' + str(config.config_read_column))
            if len(book_read_status):
                if read_status is None:
                    book_read_status[0].value = not book_read_status[0].value
                else:
                    book_read_status[0].value = read_status is True
                calibre_db.session.commit()
            else:
                cc_class = db.cc_classes[config.config_read_column]
                new_cc = cc_class(value=read_status or 1, book=book_id)
                calibre_db.session.add(new_cc)
                calibre_db.session.commit()
        except (KeyError, AttributeError, IndexError):
            log.error(
                "Custom Column No.{} does not exist in calibre database".format(config.config_read_column))
            return "Custom Column No.{} does not exist in calibre database".format(config.config_read_column)
        except (OperationalError, InvalidRequestError) as ex:
            calibre_db.session.rollback()
            log.error("Read status could not set: {}".format(ex))
            return _("Read status could not set: {}".format(ex.orig))
    return ""


def mirror_read_status_to_column(book_id, finished):
    """Copy a device-reported finished/unfinished state into the linked read column.

    With "Read status column" set, the web UI, OPDS and magic shelves read the
    calibre column, not ub.ReadBook, so a book KOReader or a Kobo reports as
    finished must land there too (#1469). Does nothing without a linked column.
    Returns True when the column changed. Never raises: progress is already saved.
    """
    column = config.config_read_column
    if not column:
        return False
    try:
        cc_class = db.cc_classes[column]
        current = calibre_db.session.query(cc_class).filter(cc_class.book == book_id).first()
        if current is not None:
            if bool(current.value) == bool(finished):
                return False
            current.value = bool(finished)
        elif finished:
            calibre_db.session.add(cc_class(value=True, book=book_id))
        else:
            return False
        calibre_db.session.commit()
        return True
    except KeyError:
        log.error("Custom Column No.%s does not exist in calibre database", column)
    except (OperationalError, InvalidRequestError) as ex:
        calibre_db.session.rollback()
        log.error("Read status column could not be set for book %s: %s", book_id, ex)
    return False


# Deletes a book from the local filestorage, returns True if deleting is successful, otherwise false
def file_path(book, data):
    """Where the file of one of a book's formats (a db.Data row) belongs."""
    return os.path.normpath(os.path.join(config.get_book_path(), book.path, data.name + "." + data.format.lower()))


def has_file(book, data):
    """Whether that file is there and not empty. Google Drive files are taken on trust."""
    if getattr(config, 'config_use_google_drive', False):
        return True
    try:
        return os.path.getsize(file_path(book, data)) > 0
    except OSError:
        return False


def _shares_folder(book):
    """Whether another book has the same folder, as in a library that was damaged or put together by hand."""
    try:
        return calibre_db.session.query(db.Books.id).filter(db.Books.path == book.path,
                                                            db.Books.id != book.id).first() is not None
    except Exception as ex:
        log.warning("Could not look up who else uses the folder of book %s: %s", book.id, ex)
        return False


def delete_book_file(book, calibrepath, book_format=None):
    if not book_format and _shares_folder(book):
        log.warning("Deleting book %s from the database only: another book uses its folder %s", book.id, book.path)
        return True, None
    # check that path is 2 elements deep, check that target path has no sub folders
    if book.path.count('/') == 1:
        path = os.path.join(calibrepath, book.path)
        if book_format:
            for file in os.listdir(path):
                if file.upper().endswith("."+book_format):
                    os.remove(os.path.join(path, file))
            return True, None
        else:
            if os.path.isdir(path):
                try:
                    for root, folders, files in os.walk(path):
                        for f in files:
                            os.unlink(os.path.join(root, f))
                        if len(folders):
                            log.warning("Deleting book {} failed, path {} has subfolders: {}".format(book.id,
                                        book.path, folders))
                            return True, _("Deleting bookfolder for book %(id)s failed, path has subfolders: %(path)s",
                                           id=book.id,
                                           path=book.path)
                    shutil.rmtree(path)
                except (IOError, OSError) as ex:
                    if _directory_contains_only_nfs_placeholders(path):
                        log.warning(
                            "Deleting book %s left NFS placeholder files in %s; continuing database cleanup",
                            book.id, path,
                        )
                        return True, None
                    log.error("Deleting book %s failed: %s", book.id, ex)
                    return False, _("Deleting book %(id)s failed: %(message)s", id=book.id, message=ex)
                authorpath = os.path.join(calibrepath, os.path.split(book.path)[0])
                if not os.listdir(authorpath):
                    try:
                        shutil.rmtree(authorpath)
                    except (IOError, OSError) as ex:
                        log.error("Deleting authorpath for book %s failed: %s", book.id, ex)
                return True, None

    log.error("Deleting book %s from database only, book path in database not valid: %s",
              book.id, book.path)
    return True, _("Deleting book %(id)s from database only, book path in database not valid: %(path)s",
                   id=book.id,
                   path=book.path)

def _same_file(path_a, path_b):
    try:
        return os.path.samefile(path_a, path_b)
    except OSError:
        return False


def rename_all_files_on_change(one_book, new_path, old_path, all_new_name, gdrive=False):
    for file_format in one_book.data:
        if gdrive and file_format.name == all_new_name:
            continue
        if not gdrive:
            if not os.path.exists(new_path):
                os.makedirs(new_path)
            
            old_file = os.path.join(old_path, file_format.name + '.' + file_format.format.lower())
            new_file = os.path.join(new_path, all_new_name + '.' + file_format.format.lower())
            
            # Skip if source and destination are the same
            if old_file == new_file:
                log.debug("Skipping file rename - source and destination are identical: %s", old_file)
                continue
            
            # Check if source file exists
            if not os.path.exists(old_file):
                log.warning("Source file not found for rename: %s", old_file)
                # Check if the file already has the new name (perhaps from a previous partial operation)
                if os.path.exists(new_file):
                    log.info("File already exists at destination: %s", new_file)
                    file_format.name = all_new_name
                    continue
                else:
                    log.error("Neither old nor new file exists - cannot rename %s to %s", old_file, new_file)
                    continue
            
            # A case-only rename on a case-insensitive share: both names are the same
            # file, so removing the "destination" would delete the book (#1694).
            # Rename through a temporary name instead.
            if _same_file(old_file, new_file):
                try:
                    tmp_file = new_file + ".cwa-rename"
                    os.rename(old_file, tmp_file)
                    os.rename(tmp_file, new_file)
                except OSError as ex:
                    log.error("Failed to rename file from %s to %s: %s", old_file, new_file, ex)
                    continue
                file_format.name = all_new_name
                continue

            # Check if destination already exists
            if os.path.exists(new_file) and old_file != new_file:
                log.warning("Destination file already exists, will overwrite: %s", new_file)
                try:
                    os.remove(new_file)
                except OSError as ex:
                    log.error("Could not remove existing destination file %s: %s", new_file, ex)
            
            # Attempt to rename the file
            try:
                shutil.move(old_file, new_file)
                log.debug("Successfully renamed %s to %s", old_file, new_file)
            except OSError as ex:
                log.error("Failed to rename file from %s to %s: %s", old_file, new_file, ex)
                # Try copy+delete as fallback for permission issues (e.g., network shares)
                try:
                    log.info("Attempting copy+delete fallback for %s", old_file)
                    shutil.copy2(old_file, new_file)
                    os.remove(old_file)
                    log.info("Successfully copied and removed old file: %s", old_file)
                except (OSError, IOError) as fallback_ex:
                    log.error("Copy+delete fallback also failed for %s: %s", old_file, fallback_ex)
                    # Don't update the database name if we failed to rename the file
                    continue
        else:
            g_file = gd.getFileFromEbooksFolder(old_path,
                                                file_format.name + '.' + file_format.format.lower())
            if g_file:
                gd.moveGdriveFileRemote(g_file, all_new_name + '.' + file_format.format.lower())
                gd.updateDatabaseOnEdit(g_file['id'], all_new_name + '.' + file_format.format.lower())
            else:
                log.error("File %s/%s.%s not found on Google Drive", old_path, file_format.name,
                          file_format.format.lower())
                continue

        # change name in Database
        file_format.name = all_new_name


def rename_author_dir_case(calibre_path, old_author_dir, new_author_dir):
    """On a share that ignores case, "jane austen" and "Jane Austen" are one folder: give it
    the new spelling. Elsewhere they are two, and move_book_to_author moves the books."""
    old_path, new_path = os.path.join(calibre_path, old_author_dir), os.path.join(calibre_path, new_author_dir)
    if old_author_dir != new_author_dir and _same_file(old_path, new_path):
        try:
            os.rename(old_path, new_path)
        except OSError as ex:
            log.warning("Could not rename author folder %s to %s: %s", old_path, new_path, ex)


def move_book_to_author(book, author, calibre_path, gdrive=False):
    """Move one book's folder to its first author's new folder and rename its files. Only this
    book moves: others in the old folder may not follow the author. On failure the book keeps
    its place."""
    title_dir = book.path.split('/')[1]
    author_dir = get_valid_filename(author, chars=96)
    file_name = get_valid_filename(book.title, chars=42) + ' - ' + get_valid_filename(author, chars=42)
    if gdrive:
        new_path = author_dir + '/' + title_dir
        if book.path != new_path:
            folder = gd.getFileFromEbooksFolder(book.path.split('/')[0], title_dir)
            if not folder:
                log.error("Book %s: %s not found on Google Drive", book.id, book.path)
                return
            gd.moveGdriveFolderRemote(folder, author_dir)
            book.path = new_path
            gd.updateDatabaseOnEdit(folder['id'], new_path)
        rename_all_files_on_change(book, new_path, new_path, file_name, gdrive=True)
        return
    path, new_path = os.path.join(calibre_path, book.path), os.path.join(calibre_path, author_dir, title_dir)
    if path != new_path:
        error = move_files_on_change(calibre_path, author_dir, title_dir, book, None, None, path)
        if error:
            log.error("Book %s stays in %s: %s", book.id, path, error)
            return
    rename_all_files_on_change(book, new_path, new_path, file_name)


# Moves files in file storage during author/title rename, or from temp dir to file storage
def update_dir_structure_file(book_id, calibre_path, original_filepath, new_author, db_filename):
    # get book database entry from id, if original path overwrite source with original_filepath
    local_book = calibre_db.get_book(book_id)
    _reload_location(local_book)
    old_place = _files_of(local_book, calibre_path)
    if original_filepath:
        path = original_filepath
    else:
        path = os.path.join(calibre_path, local_book.path)

    # Create (current) author_dir and title_dir from database
    author_dir = local_book.path.split('/')[0]
    title_dir = local_book.path.split('/')[1]

    new_title_dir = get_valid_filename(local_book.title, chars=96) + " (" + str(book_id) + ")"
    if new_author:
        new_author_dir = get_valid_filename(new_author, chars=96)
    else:
        new_author = new_author_dir = author_dir

    if title_dir != new_title_dir or author_dir != new_author_dir or original_filepath:
        error = move_files_on_change(calibre_path,
                                     new_author_dir,
                                     new_title_dir,
                                     local_book,
                                     db_filename,
                                     original_filepath,
                                     path)
        new_path = os.path.join(calibre_path, new_author_dir, new_title_dir).replace('\\', '/')
        all_new_name = get_valid_filename(local_book.title, chars=42) + ' - ' \
                       + get_valid_filename(new_author, chars=42)
        if error:
            return error
        # Book folder already moved, only files need to be renamed
        rename_all_files_on_change(local_book, new_path, new_path, all_new_name)
        if not original_filepath:
            new_place = _files_of(local_book, calibre_path)
            db.undo_on_rollback(object_session(local_book), lambda: _move_back(new_place, old_place))
    return False


def _reload_location(book):
    """Read the book's folder and file names again before moving them: another edit may have
    moved them since this request loaded the book. The flush takes SQLite's write lock, so no
    other edit can commit a move between here and this request's commit."""
    session = object_session(book)
    book.last_modified = datetime.now(timezone.utc)
    session.flush()
    session.refresh(book, ["path", "title"])
    for data in book.data:
        session.refresh(data, ["name"])


def _files_of(book, calibre_path):
    """(folder, its files' names in the order of book.data)"""
    return (os.path.join(calibre_path, book.path),
            [data.name + "." + data.format.lower() for data in book.data])


def _move_back(new_place, old_place):
    """The edit that moved a book was not saved, so the library still has the old folder and
    names: put the files back there, or the book could not be opened any more."""
    new_path, new_names = new_place
    old_path, old_names = old_place
    try:
        for new_name, old_name in zip(new_names, old_names):
            new_file, old_file = os.path.join(new_path, new_name), os.path.join(new_path, old_name)
            if new_file != old_file and os.path.exists(new_file):
                os.rename(new_file, old_file)
        if new_path != old_path and not os.path.exists(old_path):
            os.makedirs(os.path.dirname(old_path), exist_ok=True)
            shutil.move(new_path, old_path)
            if not os.listdir(os.path.dirname(new_path)):
                os.rmdir(os.path.dirname(new_path))
        log.warning("The edit was not saved; moved the book's files back to %s", old_path)
    except OSError as ex:
        log.error("Could not move the files of an edit that was not saved back from %s to %s: %s",
                  new_path, old_path, ex)


def upload_new_file_gdrive(book_id, first_author, title, title_dir, original_filepath, filename_ext):
    book = calibre_db.get_book(book_id)
    file_name = get_valid_filename(title, chars=42) + ' - ' + \
        get_valid_filename(first_author, chars=42) + filename_ext
    gdrive_path = os.path.join(get_valid_filename(first_author, chars=96),
                               title_dir + " (" + str(book_id) + ")")
    book.path = gdrive_path.replace("\\", "/")
    gd.uploadFileToEbooksFolder(os.path.join(gdrive_path, file_name).replace("\\", "/"), original_filepath)
    return False


def update_dir_structure_gdrive(book_id, first_author):
    book = calibre_db.get_book(book_id)

    authordir = book.path.split('/')[0]
    titledir = book.path.split('/')[1]
    # new_authordir = rename_all_authors(first_author, renamed_author, gdrive=True)
    new_authordir = get_valid_filename(first_author, chars=96)
    new_titledir = get_valid_filename(book.title, chars=96) + " (" + str(book_id) + ")"

    if titledir != new_titledir:
        g_file = gd.getFileFromEbooksFolder(authordir, titledir)
        if g_file:
            gd.moveGdriveFileRemote(g_file, new_titledir)
            book.path = book.path.split('/')[0] + '/' + new_titledir
            gd.updateDatabaseOnEdit(g_file['id'], book.path)     # only child folder affected
        else:
            return _('File %(file)s not found on Google Drive', file=book.path)  # file not found

    if authordir != new_authordir:
        g_file = gd.getFileFromEbooksFolder(authordir, new_titledir)
        if g_file:
            gd.moveGdriveFolderRemote(g_file, new_authordir)
            book.path = new_authordir + '/' + book.path.split('/')[1]
            gd.updateDatabaseOnEdit(g_file['id'], book.path)
        else:
            return _('File %(file)s not found on Google Drive', file=authordir)  # file not found'''
    if titledir != new_titledir or authordir != new_authordir :
        all_new_name = get_valid_filename(book.title, chars=42) + ' - ' \
                       + get_valid_filename(new_authordir, chars=42)
        rename_all_files_on_change(book, book.path, book.path, all_new_name, gdrive=True)  # todo: Move filenames on gdrive
    return False


def move_files_on_change(calibre_path, new_author_dir, new_titledir, localbook, db_filename, original_filepath, path):
    new_path = os.path.join(calibre_path, new_author_dir, new_titledir)
    try:
        if original_filepath:
            if not os.path.isdir(new_path):
                os.makedirs(new_path)
            try:
                shutil.move(original_filepath, os.path.join(new_path, db_filename))
            except OSError as ex:
                log.error("Rename title from %s to %s failed with error: %s, trying copy+delete fallback",
                         path, new_path, ex)
                try:
                    shutil.copy2(original_filepath, os.path.join(new_path, db_filename))
                    os.remove(original_filepath)
                except (OSError, IOError) as fallback_ex:
                    log.error("Copy+delete fallback also failed: %s", fallback_ex)
                    raise
            log.debug("Moving title: %s to %s", original_filepath, new_path)
        else:
            # Case-only title change on a case-insensitive share: same folder, so
            # rename it through a temporary name instead of "merging" it (#1694).
            if path != new_path and _same_file(path, new_path):
                tmp_path = new_path.rstrip(os.sep) + ".cwa-rename"
                os.rename(path, tmp_path)
                os.rename(tmp_path, new_path)
            # Check new path is not valid path
            elif not os.path.exists(new_path):
                # move original path to new path
                log.debug("Moving title: %s to %s", path, new_path)
                try:
                    shutil.move(path, new_path)
                except OSError as ex:
                    log.error("Failed to move directory %s to %s: %s, trying copy tree approach", path, new_path, ex)
                    # Fallback: try to copy tree and then remove original
                    try:
                        shutil.copytree(path, new_path, dirs_exist_ok=True)
                        shutil.rmtree(path)
                    except (OSError, IOError) as fallback_ex:
                        log.error("Copy tree fallback also failed: %s", fallback_ex)
                        raise
            else:  # path is valid copy only files to new location (merge)
                log.info("Moving title: %s into existing: %s", path, new_path)
                # Take all files and subfolder from old path (strange command)
                for dir_name, __, file_list in os.walk(path):
                    for file in file_list:
                        src_file = os.path.join(dir_name, file)
                        dest_dir = new_path + dir_name[len(path):]
                        dest_file = os.path.join(dest_dir, file)
                        
                        # Create destination directory if it doesn't exist
                        if not os.path.exists(dest_dir):
                            os.makedirs(dest_dir)
                        
                        try:
                            shutil.move(src_file, dest_file)
                        except OSError as ex:
                            log.error("Failed to move file %s to %s: %s, trying copy+delete", src_file, dest_file, ex)
                            try:
                                shutil.copy2(src_file, dest_file)
                                os.remove(src_file)
                            except (OSError, IOError) as fallback_ex:
                                log.error("Copy+delete fallback failed for %s: %s", src_file, fallback_ex)
                                # Continue with other files even if one fails
                                continue
            
            # Try to remove old author directory if empty
            if os.path.exists(os.path.split(path)[0]) and not os.listdir(os.path.split(path)[0]):
                try:
                    shutil.rmtree(os.path.split(path)[0])
                except (IOError, OSError) as ex:
                    log.error("Deleting authorpath for book %s failed: %s", localbook.id, ex)
        
        # change location in database to new author/title path
        localbook.path = os.path.join(new_author_dir, new_titledir).replace('\\', '/')
    except OSError as ex:
        log.error_or_exception("Rename title from {} to {} failed with error: {}".format(path, new_path, ex))
        return _("Rename title from: '%(src)s' to '%(dest)s' failed with error: %(error)s",
                 src=path, dest=new_path, error=str(ex))
    return False


def rename_files_on_change(first_author,
                           renamed_author,
                           local_book,
                           original_filepath="",
                           path="",
                           calibre_path="",
                           gdrive=False):
    # Rename all files from old names to new names
    #try:
        #clean_author_database(renamed_author, calibre_path, gdrive=gdrive)
        #if first_author and first_author not in renamed_author:
        #    clean_author_database([first_author], calibre_path, local_book, gdrive)
        #if not gdrive and not renamed_author and not original_filepath and len(os.listdir(os.path.dirname(path))) == 0:
        #    shutil.rmtree(os.path.dirname(path))
    #except (OSError, FileNotFoundError) as ex:
    #    log.error_or_exception("Error in rename file in path {}".format(ex))
    #    return _("Error in rename file in path: {}".format(str(ex)))
    return False


def delete_book_gdrive(book, book_format):
    error = None
    if book_format:
        name = ''
        for entry in book.data:
            if entry.format.upper() == book_format:
                name = entry.name + '.' + book_format
        g_file = gd.getFileFromEbooksFolder(book.path, name, nocase=True)
    else:
        g_file = gd.getFileFromEbooksFolder(os.path.dirname(book.path), book.path.split('/')[1])
    if g_file:
        gd.deleteDatabaseEntry(g_file['id'])
        g_file.Trash()
    else:
        error = _('Book path %(path)s not found on Google Drive', path=book.path)  # file not found

    return error is None, error


def reset_password(user_id):
    existing_user = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
    if not existing_user:
        return 0, None
    if not config.get_mail_server_configured():
        return 2, None
    if not (existing_user.email or "").strip():
        return 3, existing_user.name
    try:
        password = generate_random_password(config.config_password_min_length)
        existing_user.password = generate_password_hash(password)
        ub.session.commit()
        send_registration_mail(existing_user.email, existing_user.name, password, True)
        return 1, existing_user.name
    except Exception:
        ub.session.rollback()
        return 0, None


def generate_random_password(min_length):
    min_length = max(8, min_length) - 4
    random_source = "abcdefghijklmnopqrstuvwxyz01234567890ABCDEFGHIJKLMNOPQRSTUVWXYZ!@#$%&*()?"
    # select 1 lowercase
    s = "abcdefghijklmnopqrstuvwxyz"
    password = [s[c % len(s)] for c in os.urandom(1)]
    # select 1 uppercase
    s = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    password.extend([s[c % len(s)] for c in os.urandom(1)])
    # select 1 digit
    s = "01234567890"
    password.extend([s[c % len(s)] for c in os.urandom(1)])
    # select 1 special symbol
    s = "!@#$%&*()?"
    password.extend([s[c % len(s)] for c in os.urandom(1)])

    # generate other characters
    password.extend([random_source[c % len(random_source)] for c in os.urandom(min_length)])

    # password_list = list(password)
    # shuffle all characters
    random.SystemRandom().shuffle(password)
    return ''.join(password)


def uniq(inpt):
    output = []
    inpt = [" ".join(inp.split()) for inp in inpt]
    for x in inpt:
        if x not in output:
            output.append(x)
    return output


def check_email(email):
    email = valid_email(email)
    if ub.session.query(ub.User).filter(func.lower(ub.User.email) == email.lower()).first():
        log.error("Found an existing account for this Email address")
        raise Exception(_("Found an existing account for this Email address"))
    return email


def check_username(username):
    username = strip_whitespaces(username)
    if ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).scalar():
        log.error("This username is already taken")
        raise Exception(_("This username is already taken"))
    return username


def valid_email(emails):
    """Validate a comma separated list of addresses, each optionally written as 'Label <address>'.
    Returns the normalized list, keeping labels."""
    valid_emails = []
    for email in emails.split(','):
        email = strip_whitespaces(email)
        # if email is not deleted
        if email:
            try:
                label, address = parse_ereader_email(email)
            except ValueError:
                log.error("Invalid Email address format for {}".format(email))
                raise Exception(_("Invalid Email address format"))
            valid_emails.append(format_ereader_email(label, address))
    return ",".join(valid_emails)

def valid_password(check_password):
    if config.config_password_policy:
        verify = ""
        if config.config_password_min_length > 0:
            verify += r"^(?=.{" + str(config.config_password_min_length) + ",}$)"
        if config.config_password_number:
            verify += r"(?=.*?\d)"
        if config.config_password_lower:
            verify += r"(?=.*?[\p{Ll}])"
        if config.config_password_upper:
            verify += r"(?=.*?[\p{Lu}])"
        if config.config_password_character:
            verify += r"(?=.*?[\p{Letter}])"
        if config.config_password_special:
            verify += r"(?=.*?[^\p{Letter}\s0-9])"
        match = regex.match(verify, check_password)
        if not match:
            raise Exception(_("Password doesn't comply with password validation rules"))
    return check_password
# ################################# External interface #################################


def update_dir_structure(book_id,
                         calibre_path,
                         first_author=None,     # change author of book to this author
                         original_filepath=None,
                         db_filename=None):
    if config.config_use_google_drive:
        return update_dir_structure_gdrive(book_id, first_author)
    else:
        return update_dir_structure_file(book_id,
                                         calibre_path,
                                         original_filepath,
                                         first_author,
                                         db_filename)


def delete_book(book, calibrepath, book_format):
    if not book_format:
        clear_cover_thumbnail_cache(book.id)  # here it breaks
        calibre_db.delete_dirty_metadata(book.id)
    if config.config_use_google_drive:
        return delete_book_gdrive(book, book_format)
    else:
        return delete_book_file(book, calibrepath, book_format)


def get_cover_on_failure(book=None, resolution=None):
    """No cover to serve. The web app draws its own, so it gets a 404. E-readers (Kobo, OPDS)
    get the same cover as a picture."""
    path = request.path if has_request_context() else ""
    if book and ('/kobo/' in path or '/opds/' in path):
        height = 255 * (resolution or constants.COVER_THUMBNAIL_LARGE)
        cover = drawn_cover.for_book(book, height * 2 // 3)
        if cover:
            return Response(cover, mimetype="image/jpeg", headers={"Cache-Control": "no-cache"})
    return Response(status=404, headers={"Cache-Control": "no-cache"})


def get_book_cover(book_id, resolution=None):
    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True, load_relations=False)
    return get_book_cover_internal(book, resolution=resolution)


def get_book_cover_with_uuid(book_uuid, resolution=None):
    book = calibre_db.get_book_by_uuid(book_uuid)
    book = get_accessible_book(book.id) if book else None
    if not book:
        return  # allows kobo.HandleCoverImageRequest to proxy request
    return get_book_cover_internal(book, resolution=resolution)


def _thumbnail_current(thumbnail, book):
    """False when the book changed after the thumbnail was made (both stored as UTC)."""
    generated = getattr(thumbnail, 'generated_at', None)
    modified = getattr(book, 'last_modified', None)
    if generated is None or modified is None:
        return True
    try:
        return modified.replace(tzinfo=None) <= generated.replace(tzinfo=None)
    except (AttributeError, TypeError):
        return True


def _claim_thumbnails(book_id):
    """Mark the book's thumbnails as on their way. False when they already are."""
    with _pending_thumbnail_lock:
        if not _thumbnails_ended(_pending_thumbnail_books.get(book_id, _NOT_PENDING)):
            return False
        _pending_thumbnail_books[book_id] = None
        return True


_NOT_PENDING = object()


def _thumbnails_ended(pending):
    """Whether a mark says nothing any more. A task drops its own mark when it ends, but not
    one cancelled before it started, nor one that ran in the job worker's process."""
    if pending is _NOT_PENDING:
        return True
    if pending is None:
        return False
    if isinstance(pending, int):
        from .services import task_jobs
        return task_jobs.ended(pending)
    return pending.done_event.is_set()


def _queue_thumbnails(user, book_id, task_class, /, *args, **kwargs):
    """Queue the task of a claimed book. The claim comes first: the task drops it when it
    ends, which can be before WorkerThread.add returns."""
    try:
        task = task_class(*args, **kwargs)
        WorkerThread.add(user, task, hidden=True)
        with _pending_thumbnail_lock:
            if book_id in _pending_thumbnail_books:     # gone when the task has ended already
                job_id = getattr(task, "job_id", None)
                _pending_thumbnail_books[book_id] = task if job_id is None else job_id
        log.debug(f'Queued thumbnail generation for book {book_id}')
    except Exception as ex:
        _pending_thumbnail_books.pop(book_id, None)
        log.error(f'Failed to queue thumbnail generation for book {book_id}: {ex}')


def get_book_cover_internal(book, resolution=None):
    """Serve book cover with improved thumbnail generation fallback.

    When a thumbnail is requested but missing, generate it synchronously
    instead of falling back to the original cover.jpg.
    """
    if book and book.has_cover:

        # Send the book cover thumbnail if it exists in cache
        if resolution:
            cache = fs.FileSystem()
            # Check for both webp and jpg thumbnails, generate missing ones
            webp_thumb = get_book_cover_thumbnail_by_format(book, resolution, 'webp')
            jpg_thumb = get_book_cover_thumbnail_by_format(book, resolution, 'jpg')

            # Check if files actually exist on disk and are newer than the book. A
            # thumbnail older than the book belongs to an earlier cover, or to an
            # earlier book with the same id after a fresh library (#1339).
            webp_exists = (webp_thumb and _thumbnail_current(webp_thumb, book)
                           and cache.get_cache_file_exists(webp_thumb.filename, CACHE_TYPE_THUMBNAILS))
            jpg_exists = (jpg_thumb and _thumbnail_current(jpg_thumb, book)
                          and cache.get_cache_file_exists(jpg_thumb.filename, CACHE_TYPE_THUMBNAILS))

            # Generate missing thumbnails on-demand (skip for Kobo requests to avoid delays)
            if not webp_exists or not jpg_exists:
                try:
                    is_kobo_request = (has_request_context() and
                                     request.path and
                                     '/kobo/' in request.path)

                    # No cover file, no thumbnail: queueing would only fail, on every request
                    has_file = (config.config_use_google_drive or
                                os.path.isfile(os.path.join(config.get_book_path(), book.path, "cover.jpg")))
                    if not is_kobo_request and use_IM and has_file:
                        from .tasks.thumbnail import TaskGenerateCoverThumbnails

                        # Queue thumbnail generation task if not already pending (prevents duplicate tasks)
                        if _claim_thumbnails(book.id):
                            _queue_thumbnails(None, book.id, TaskGenerateCoverThumbnails, book_id=book.id)
                        
                        # Note: Thumbnails will be generated in background
                        # Current request will fall back to serving original cover.jpg
                except Exception as ex:
                    log.debug(f'Failed to prepare thumbnail generation for book {book.id}: {ex}')

            # E-readers (Kobo, OPDS: feed.xml says image/jpeg) often can't decode WebP, and a Kobo
            # keeps what it got. Until the jpg is made they get cover.jpg itself.
            path = request.path if has_request_context() else ""
            if '/kobo/' in path or '/opds/' in path:
                thumbnail_to_serve = jpg_thumb if jpg_exists else None
            else:
                thumbnail_to_serve = webp_thumb if webp_exists else (jpg_thumb if jpg_exists else None)
            if thumbnail_to_serve:
                return send_from_directory(cache.get_cache_file_dir(thumbnail_to_serve.filename, CACHE_TYPE_THUMBNAILS),
                                           thumbnail_to_serve.filename)

        # Send the book cover from Google Drive if configured
        if config.config_use_google_drive:
            try:
                if not gd.is_gdrive_ready():
                    return get_cover_on_failure(book, resolution)
                cover_file = gd.get_cover_via_gdrive(book.path)
                if cover_file:
                    return Response(cover_file, mimetype='image/jpeg')
                else:
                    log.error('{}/cover.jpg not found on Google Drive'.format(book.path))
                    return get_cover_on_failure(book, resolution)
            except Exception as ex:
                log.error_or_exception(ex)
                return get_cover_on_failure(book, resolution)

        # Send the book cover from the Calibre directory
        else:
            cover_file_path = os.path.join(config.get_book_path(), book.path)
            if os.path.isfile(os.path.join(cover_file_path, "cover.jpg")):
                return send_from_directory(cover_file_path, "cover.jpg")
            else:
                return get_cover_on_failure(book, resolution)
    else:
        return get_cover_on_failure(book, resolution)


def get_book_cover_thumbnail(book, resolution):
    if book and book.has_cover:
        return (ub.session
                .query(ub.Thumbnail)
                .filter(ub.Thumbnail.type == THUMBNAIL_TYPE_COVER)
                .filter(ub.Thumbnail.entity_id == book.id)
                .filter(ub.Thumbnail.resolution == resolution)
                .filter(or_(ub.Thumbnail.expiration.is_(None), ub.Thumbnail.expiration > datetime.now(timezone.utc)))
                .first())


def get_book_cover_thumbnail_by_format(book, resolution, format):
    """Get thumbnail for specific book, resolution, and format (webp/jpg)"""
    if book and book.has_cover:
        return (ub.session
                .query(ub.Thumbnail)
                .filter(ub.Thumbnail.type == THUMBNAIL_TYPE_COVER)
                .filter(ub.Thumbnail.entity_id == book.id)
                .filter(ub.Thumbnail.resolution == resolution)
                .filter(ub.Thumbnail.format == format)
                .filter(or_(ub.Thumbnail.expiration.is_(None), ub.Thumbnail.expiration > datetime.now(timezone.utc)))
                .first())


def get_series_thumbnail_on_failure(series_id, resolution):
    book = (calibre_db.session
        .query(db.Books)
        .join(db.books_series_link)
        .join(db.Series)
        .filter(db.Series.id == series_id)
        .filter(db.Books.has_cover == 1)
        .filter(calibre_db.not_held())
        .first())
    return get_book_cover_internal(book, resolution=resolution)


def get_series_cover_thumbnail(series_id, resolution=None):
    return get_series_cover_internal(series_id, resolution)


def get_series_cover_internal(series_id, resolution=None):
    # Send the series thumbnail if it exists in cache
    if resolution:
        thumbnail = get_series_thumbnail(series_id, resolution)
        if thumbnail:
            cache = fs.FileSystem()
            if cache.get_cache_file_exists(thumbnail.filename, CACHE_TYPE_THUMBNAILS):
                return send_from_directory(cache.get_cache_file_dir(thumbnail.filename, CACHE_TYPE_THUMBNAILS),
                                           thumbnail.filename)

    return get_series_thumbnail_on_failure(series_id, resolution)


def get_series_thumbnail(series_id, resolution):
    return (ub.session
        .query(ub.Thumbnail)
        .filter(ub.Thumbnail.type == THUMBNAIL_TYPE_SERIES)
        .filter(ub.Thumbnail.entity_id == series_id)
        .filter(ub.Thumbnail.resolution == resolution)
        .filter(or_(ub.Thumbnail.expiration.is_(None), ub.Thumbnail.expiration > datetime.now(timezone.utc)))
        .first())


# saves book cover from url
def _get_cover_download_limit():
    default_mb = 15
    max_mb = default_mb
    try:
        cwa_db = CWA_DB()
        max_mb = int(cwa_db.cwa_settings.get("cover_download_max_mb", default_mb))
    except Exception:
        max_mb = default_mb

    env_override = os.getenv("CWA_COVER_DOWNLOAD_MAX_BYTES")
    if env_override and env_override.isdigit():
        max_bytes = int(env_override)
        return max_bytes, round(max_bytes / (1024 * 1024), 1)

    max_mb = max(1, min(200, max_mb))
    return max_mb * 1024 * 1024, max_mb


class NoCover(str):
    """The message for a cover address that answers with a stand-in picture: asking again won't help."""


def save_cover_from_url(url, book_path):
    max_cover_bytes, max_cover_mb = _get_cover_download_limit()
    img = None
    download_start = time.monotonic()
    try:
        # Douban's image CDN (doubanio.com) enforces hotlink protection and answers
        # with HTTP 418 unless a douban Referer is sent, which makes cover downloads
        # from the Douban metadata provider fail. Send the Referer for those hosts.
        if not cli_param.allow_localhost and not use_advocate:
            log.error("python module advocate is not installed but is needed")
            return False, _("Python module 'advocate' is not installed but is needed for cover uploads")
        # Redirects are followed one hop at a time so advocate checks every address (a
        # redirect could otherwise point at an internal host). Many cover URLs redirect:
        # LitRes www -> cdn, Open Library 302s (#1699).
        for _hop in range(6):
            req_headers = None
            if (urlparse(url).hostname or "").endswith("doubanio.com"):
                req_headers = {"Referer": "https://book.douban.com/"}
            if cli_param.allow_localhost:
                img = requests.get(url, timeout=(10, 30), allow_redirects=False, stream=True, headers=req_headers)
            else:
                img = cw_advocate.get(url, timeout=(10, 30), allow_redirects=False, stream=True, headers=req_headers)
            location = img.headers.get("location") if img.is_redirect else None
            if not location:
                break
            img.close()
            url = urljoin(url, location)
        else:
            log.error("Cover Download Error: too many redirects")
            return False, _("Error Downloading Cover")
        img.raise_for_status()
        # images.isbndb.com, where IBDb's covers are, sends a "Book cover not available" picture
        # with this header. Its size and bytes vary.
        if str(img.headers.get("x-image-not-found", "")).lower() == "true":
            log.info("No cover at %s, only a placeholder", url)
            return False, NoCover(_("Invalid cover file content"))

        content_length = img.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > max_cover_bytes:
            return False, _("Cover image exceeds maximum size of %(size)s MB", size=max_cover_mb)

        content = bytearray()
        for chunk in img.iter_content(chunk_size=8192):
            if not chunk:
                continue
            content.extend(chunk)
            if len(content) > max_cover_bytes:
                return False, _("Cover image exceeds maximum size of %(size)s MB", size=max_cover_mb)
        img._content = bytes(content)
        log.debug("Cover download ok: %s bytes in %.3fs", len(img._content), time.monotonic() - download_start)
        return save_cover(img, book_path)
    except (socket.gaierror,
            requests.exceptions.RequestException) as ex:
        # "Invalid host" can be the result of a redirect response, and a server can hang up halfway
        log.error(u'Cover Download Error %s', ex)
        return False, _("Error Downloading Cover")
    except MissingDelegateError as ex:
        log.info(u'File Format Error %s', ex)
        return False, _("Cover Format Error")
    except ProxyDisabledException:
        log.error("Covers can't be downloaded through a proxy (HTTP_PROXY / HTTPS_PROXY is set)")
        return False, _("Error Downloading Cover")
    except UnacceptableAddressException as e:
        log.error("Localhost or local network was accessed for cover upload")
        return False, _("You are not allowed to access localhost or the local network for cover uploads")
    finally:
        try:
            if img is not None:
                img.close()
        except Exception:
            pass


def save_cover_from_filestorage(filepath, saved_filename, img):
    # check if file path exists, otherwise create it, copy file to calibre path and delete temp file
    if not os.path.exists(filepath):
        try:
            os.makedirs(filepath)
        except OSError:
            log.error("Failed to create path for cover")
            return False, _("Failed to create path for cover")
    try:
        with fs.write_then_replace(os.path.join(filepath, saved_filename)) as tmp:
            # upload of jpg file without wand
            if isinstance(img, requests.Response):
                with open(tmp, 'wb') as f:
                    f.write(img.content)
            elif hasattr(img, "metadata"):
                # upload of jpg/png... via url
                img.save(filename=tmp)
                img.close()
            else:
                # upload of jpg/png... from hdd
                img.save(tmp)
    except (IOError, OSError):
        log.error("Cover-file is not a valid image file, or could not be stored")
        return False, _("Cover-file is not a valid image file, or could not be stored")
    return True, None


COVER_MIN_SIDE = 16     # px; shops answer with a 1x1 image when they have no cover


def _cover_kind(data):
    """The image format by its first bytes: servers often name the wrong type, or none."""
    if data.startswith(b"\xff\xd8"):
        return "jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if data.startswith(b"BM"):
        return "bmp"
    return None


def _is_turned(img):
    try:
        return img.getexif().get(ExifTags.Base.Orientation, 1) != 1
    except Exception:  # noqa: BLE001 - broken EXIF data says nothing about the picture
        return False


def _cover_as_jpeg(data):
    """(JPEG bytes, None), or (None, error message). calibre only knows JPEG covers."""
    kind = _cover_kind(data)
    if kind is None:
        log.error("Only jpg/jpeg/png/webp/bmp files are supported as coverfile")
        return None, _("Only jpg/jpeg/png/webp/bmp files are supported as coverfile")
    try:
        with PILImage.open(io.BytesIO(data), formats=[kind.upper()]) as img:
            if min(img.size) < COVER_MIN_SIDE:
                log.error("Cover is only %sx%s pixels, a placeholder", *img.size)
                return None, NoCover(_("Invalid cover file content"))
            turned = _is_turned(img)
            if kind == "jpeg" and not turned:
                return data, None       # kept byte for byte
            # A photo from a phone lies on its side and says so in its EXIF data, which
            # e-readers ignore and other formats lose on the way to JPEG
            if turned:
                img = ImageOps.exif_transpose(img)
            if img.mode.startswith("I"):    # 16 bits of grey: convert() makes nearly all of it white
                img = img.convert("I").point(lambda value: value * (1 / 257)).convert("L")
            # JPEG has no transparency: without a background it turns black
            layer = img.convert("RGBA")
            page = PILImage.new("RGB", layer.size, "white")
            page.paste(layer, mask=layer.getchannel("A"))
            out = io.BytesIO()
            profile = img.info.get("icc_profile") if img.mode in ("RGB", "RGBA") else None
            page.save(out, "JPEG", quality=92, icc_profile=profile)
            return out.getvalue(), None
    except (OSError, ValueError, SyntaxError, PILImage.DecompressionBombError) as ex:
        log.error("Invalid cover file content: %s", ex)
        return None, _("Invalid cover file content")


# saves book cover to gdrive or locally
def save_cover(img, book_path):
    data, message = _cover_as_jpeg(img.content if isinstance(img, requests.Response) else img.read())
    if data is None:
        return False, message
    img = FileStorage(io.BytesIO(data), filename="cover.jpg", content_type="image/jpeg")

    if config.config_use_google_drive:
        tmp_dir = get_temp_dir()
        ret, message = save_cover_from_filestorage(tmp_dir, "uploaded_cover.jpg", img)
        if ret is True:
            gd.uploadFileToEbooksFolder(os.path.join(book_path, 'cover.jpg').replace("\\", "/"),
                                        os.path.join(tmp_dir, "uploaded_cover.jpg"))
            log.info("Cover is saved on Google Drive")
            return True, None
        else:
            return False, message
    else:
        return save_cover_from_filestorage(os.path.join(config.get_book_path(), book_path), "cover.jpg", img)


def trigger_thumbnail_generation_for_book(book_id):
    """Trigger thumbnail generation for a book after cover changes."""
    try:
        from .tasks.thumbnail import TaskGenerateCoverThumbnails

        if use_IM:
            # Skip if already pending (prevents duplicate tasks)
            if _claim_thumbnails(book_id):
                _queue_thumbnails(current_user.name, book_id, TaskGenerateCoverThumbnails, book_id=book_id,
                                  task_message="Generating thumbnails after cover update")
    except Exception as ex:
        log.error(f'Failed to prepare thumbnail generation for book {book_id}: {ex}')


def save_cover_with_thumbnail_update(img, book_path, book_id=None):
    """Save cover and force thumbnail regeneration."""
    result, message = save_cover(img, book_path)

    # If cover save was successful and we have a book_id, force thumbnail regeneration
    # Use replace_cover_thumbnail_cache to ensure fresh thumbnails even if generation is pending
    if result and book_id:
        replace_cover_thumbnail_cache(book_id)

    return result, message


# Formats sent byte for byte even with "Embed metadata" on: calibre rewrites the whole
# PDF to change its metadata, which grew files 1.5 to 2.6 times (#1705) and ran on every
# download, timing out 200 MB books behind proxies (#1162).
NO_EMBED_FORMATS = frozenset({"pdf"})


def _embed_on_download(book_format):
    return bool(config.config_embed_metadata) and str(book_format).lower() not in NO_EMBED_FORMATS


def do_download_file(book, book_format, client, data, headers):
    book_name = data.name
    download_name = filename = None
    metadata_was_embedded = False  # Track if we embedded metadata

    if config.config_use_google_drive:
        # startTime = time.time()
        df = gd.getFileFromEbooksFolder(book.path, data.name + "." + book_format)
        # log.debug('%s', time.time() - startTime)
        if df:
            if _embed_on_download(book_format) and (
                 (book_format == "kepub" and config.config_kepubifypath) or
                 (book_format != "kepub" and config.config_binariesdir)):
                output_path = os.path.join(config.config_calibre_dir, book.path)
                if not os.path.exists(output_path):
                    os.makedirs(output_path)
                output = os.path.join(config.config_calibre_dir, book.path, book_name + "." + book_format)
                gd.downloadFile(book.path, book_name + "." + book_format, output)
                if book_format == "kepub" and config.config_kepubifypath:
                    try:
                        filename, download_name = do_kepubify_metadata_replace(book, output)
                        metadata_was_embedded = True
                    except Exception as e:
                        log.error_or_exception(f"Failed to kepubify metadata for book {book.id}: {e}")
                        filename = os.path.dirname(output)
                        download_name = os.path.splitext(os.path.basename(output))[0]
                elif book_format != "kepub" and config.config_binariesdir:
                    filename, download_name = do_calibre_export(book.id, book_format)
                    metadata_was_embedded = bool(filename and download_name)
                    if not metadata_was_embedded:
                        log.warning("Could not embed metadata in book %s; sending the file as stored", book.id)
                        filename, download_name = os.path.dirname(output), book_name
            else:
                return gd.do_gdrive_download(df, headers)
        else:
            abort(404)
    else:
        filename = os.path.join(config.get_book_path(), book.path)
        if not os.path.isfile(os.path.join(filename, book_name + "." + book_format)):
            # ToDo: improve error handling
            log.error('File not found: %s', os.path.join(filename, book_name + "." + book_format))

        # A bare .kepub file is useless anywhere, so name it .kepub.epub for every client (#914).
        if book_format == "kepub":
            headers["Content-Disposition"] = headers["Content-Disposition"].replace(".kepub", ".kepub.epub")

        if book_format == "kepub" and config.config_kepubifypath and config.config_embed_metadata:
            try:
                filename, download_name = do_kepubify_metadata_replace(book, os.path.join(filename,
                                                                                          book_name + "." + book_format))
                metadata_was_embedded = True
            except Exception as e:
                log.error_or_exception(f"Failed to kepubify metadata for book {book.id}: {e}")
                filename = os.path.join(config.get_book_path(), book.path)
                download_name = book_name
        elif book_format != "kepub" and config.config_binariesdir and _embed_on_download(book_format):
            filename, download_name = do_calibre_export(book.id, book_format)
            metadata_was_embedded = bool(filename and download_name)
            if not metadata_was_embedded:
                # calibredb missing or failing: the stored file is still a valid download
                log.warning("Could not embed metadata in book %s; sending the file as stored", book.id)
                filename, download_name = os.path.join(config.get_book_path(), book.path), book_name

            # Rename the exported file to match the expected download name (from Content-Disposition)
            # This ensures KOReader calculates the checksum on the same file we calculated it on
            if filename and download_name:
                uuid_file = os.path.join(filename, download_name + "." + book_format)
                expected_file = os.path.join(filename, book_name + "." + book_format)

                if os.path.exists(uuid_file) and uuid_file != expected_file:
                    try:
                        # Remove the target file if it already exists
                        if os.path.exists(expected_file):
                            os.remove(expected_file)
                        # Rename UUID file to expected name
                        os.rename(uuid_file, expected_file)
                        download_name = book_name
                        log.info(f'Renamed exported file to match expected name: {book_name}.{book_format}')
                    except Exception as e:
                        log.error(f'Failed to rename exported file: {e}')
        else:
            download_name = book_name

    # Calculate and store checksum if metadata was embedded
    if metadata_was_embedded and filename and download_name:
        try:
            from .progress_syncing import calculate_and_store_checksum

            # Calculate checksum on the EXPORTED file (with embedded metadata)
            # This is what KOReader actually downloads and calculates the checksum for
            exported_file = os.path.join(filename, download_name + "." + book_format)

            if os.path.exists(exported_file):
                calculate_and_store_checksum(
                    book_id=book.id,
                    book_format=book_format,
                    file_path=exported_file  # Use exported file with embedded metadata!
                )
        except Exception as e:
            log.error(f"Failed to calculate/store checksum for book {book.id}: {e}")
            # Don't fail the download if checksum calculation fails

    response = make_response(send_from_directory(filename, download_name + "." + book_format))
    if metadata_was_embedded:
        # The response has the copy open and is its only reader.
        try:
            os.remove(os.path.join(filename, download_name + "." + book_format))
            if filename != get_temp_dir():
                os.rmdir(filename)
        except OSError as e:
            log.debug("Could not remove the exported copy of book %s: %s", book.id, e)
    # ToDo Check headers parameter
    for element in headers:
        response.headers[element[0]] = element[1]
    return response


def do_kepubify_metadata_replace(book, file_path):
    custom_columns = (calibre_db.session.query(db.CustomColumns)
                      .filter(db.CustomColumns.mark_for_delete == 0)
                      .filter(db.CustomColumns.datatype.notin_(db.cc_exceptions))
                      .order_by(db.CustomColumns.label).all())

    tree, cf_name = get_content_opf(file_path)
    package = create_new_metadata_backup(book, custom_columns, current_user.locale, _("Cover"), lang_type=2)
    content = replace_metadata(tree, package)
    tmp_dir = get_temp_dir()
    temp_file_name = str(uuid4())
    # open zipfile and replace metadata block in content.opf
    updateEpub(file_path, os.path.join(tmp_dir, temp_file_name + ".kepub"), cf_name, content)
    # The new metadata block replaces the old one; keep the fixed-layout entries (#1537)
    restore_layout_metas(os.path.join(tmp_dir, temp_file_name + ".kepub"), read_layout_metas(file_path))
    return tmp_dir, temp_file_name


##################################


def is_unar(rar_location):
    """True when the configured RAR tool is unar (The Unarchiver), False for unrar."""
    return os.path.basename(rar_location or "").lower().startswith("unar")


def set_rarfile_tool(rarfile_module, rar_location):
    """Point rarfile at the configured tool. It accepts unar or unrar, which take
    different arguments, so the path goes into the matching rarfile setting."""
    if not rar_location:
        return
    if is_unar(rar_location):
        rarfile_module.UNAR_TOOL = rar_location
    else:
        rarfile_module.UNRAR_TOOL = rar_location


def check_unar(unar_location):
    """Check the configured RAR tool (unar or unrar). Returns an error message or None."""
    if not unar_location:
        return

    if not os.path.exists(unar_location):
        return _('Unar binary file not found')

    try:
        pattern = r'unar v(\S+)' if is_unar(unar_location) else r'UNRAR (\S+)'
        value = process_wait([unar_location], pattern=pattern)
        if value:
            version = value.group(1)
            log.debug("RAR tool version %s", version)

    except (OSError, UnicodeDecodeError) as err:
        log.error_or_exception(err)
        return _('Error executing Unar')


def check_calibre(calibre_location):
    if not calibre_location:
        return

    if not os.path.exists(calibre_location):
        return _('Could not find the specified directory')

    if not os.path.isdir(calibre_location):
        return _('Please specify a directory, not a file')

    try:
        supported_binary_paths = [os.path.join(calibre_location, binary)
                                  for binary in SUPPORTED_CALIBRE_BINARIES.values()]
        binaries_available = [os.path.isfile(binary_path) for binary_path in supported_binary_paths]
        binaries_executable = [os.access(binary_path, os.X_OK) for binary_path in supported_binary_paths]
        if all(binaries_available) and all(binaries_executable):
            values = [process_wait([binary_path, "--version"], pattern=r'\(calibre (.*)\)')
                      for binary_path in supported_binary_paths]
            if all(values):
                version = values[0].group(1)
                log.debug("calibre version %s", version)
            else:
                return _('Calibre binaries not viable')
        else:
            ret_val = []
            missing_binaries = [path for path, available in
                               zip(SUPPORTED_CALIBRE_BINARIES.values(), binaries_available) if not available]

            missing_perms = [path for path, available in
                            zip(SUPPORTED_CALIBRE_BINARIES.values(), binaries_executable) if not available]
            if missing_binaries:
                ret_val.append(_('Missing calibre binaries: %(missing)s', missing=", ".join(missing_binaries)))
            if missing_perms:
                ret_val.append(_('Missing executable permissions: %(missing)s', missing=", ".join(missing_perms)))
            return ", ".join(ret_val)

    except (OSError, UnicodeDecodeError) as err:
        log.error_or_exception(err)
        return _('Error executing Calibre')


def json_serial(obj):
    """JSON serializer for objects not serializable by default json code"""

    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, timedelta):
        return {
            '__type__': 'timedelta',
            'days': obj.days,
            'seconds': obj.seconds,
            'microseconds': obj.microseconds,
        }
    raise TypeError("Type %s not serializable" % type(obj))


def tags_filters():
    negtags_list = current_user.list_denied_tags()
    postags_list = current_user.list_allowed_tags()
    neg_content_tags_filter = false() if negtags_list == [''] else db.Tags.name.in_(negtags_list)
    pos_content_tags_filter = true() if postags_list == [''] else db.Tags.name.in_(postags_list)
    return and_(pos_content_tags_filter, ~neg_content_tags_filter)


# checks if domain is in database (including wildcards)
# example SELECT * FROM @TABLE WHERE 'abcdefg' LIKE Name;
# from https://code.luasoftware.com/tutorials/flask/execute-raw-sql-in-flask-sqlalchemy/
# in all calls the email address is checked for validity
def check_valid_domain(domain_text):
    sql = r"SELECT * FROM registration WHERE (:domain LIKE domain ESCAPE '\' and allow = 1);"
    if not len(ub.session.query(ub.Registration).from_statement(text(sql)).params(domain=domain_text).all()):
        return False
    sql = r"SELECT * FROM registration WHERE (:domain LIKE domain ESCAPE '\' and allow = 0);"
    return not len(ub.session.query(ub.Registration).from_statement(text(sql)).params(domain=domain_text).all())


def _made_by_kepubify(kepub_path):
    """True when the KEPUB carries kepubify's style block, i.e. it was converted
    here rather than bought or hand-made."""
    try:
        with zipfile.ZipFile(kepub_path) as zf:
            for name in zf.namelist():
                if name.lower().endswith((".html", ".xhtml", ".htm")):
                    return b'kobostylehacks' in zf.read(name)
    except (OSError, zipfile.BadZipFile, KeyError):
        pass
    return False


def _kepub_is_stale(book, kepub_data):
    """A stored KEPUB converted from the book's EPUB that is older than the EPUB,
    the cover or the book's last metadata change (#1452), or that has chapters without Kobo spans."""
    epub_data = calibre_db.get_book_format(book.id, "EPUB")
    if not epub_data:
        return None
    base = os.path.join(config.get_book_path(), book.path)
    kepub_path = os.path.join(base, kepub_data.name + ".kepub")
    epub_path = os.path.join(base, epub_data.name + ".epub")
    if not (os.path.isfile(kepub_path) and os.path.isfile(epub_path)):
        return None
    try:
        origin = (CWA_DB().format_origins_for_books([book.id]).get(book.id, {}) or {}).get("KEPUB")
    except Exception:
        origin = None
    if origin and origin.upper() != "EPUB":
        return None  # converted from something else; leave it
    if not origin and not _made_by_kepubify(kepub_path):
        return None  # not ours: a bought or hand-made KEPUB is never replaced
    changed = [os.path.getmtime(epub_path)]
    cover_path = os.path.join(base, "cover.jpg")
    if os.path.isfile(cover_path):
        changed.append(os.path.getmtime(cover_path))
    if book.last_modified:
        modified = book.last_modified
        if modified.tzinfo is None:
            modified = modified.replace(tzinfo=timezone.utc)
        changed.append(modified.timestamp())
    # A couple of seconds of slack: the conversion itself bumps last_modified
    if os.path.getmtime(kepub_path) + 2 < max(changed):
        return epub_path, kepub_path
    if left_out(kepub_path, epub_path):
        return epub_path, kepub_path
    return None


def _run_kepubify(epub_path, folder):
    """The KEPUB made in the folder. Raises OSError or SubprocessError."""
    subprocess.run([config.config_kepubifypath, plain_names(epub_path, folder), "-o", folder, "-i"],
                   check=True, capture_output=True, timeout=300)
    produced = glob.glob(os.path.join(glob.escape(folder), "*.kepub.epub"))
    if len(produced) != 1:
        raise OSError("kepubify produced {} files".format(len(produced)))
    encoded_names(produced[0], epub_path)
    epub_xml.tidy(produced[0])
    return produced[0]


@contextmanager
def passing_kepub(epub_path):
    """Path of a KEPUB that is gone afterwards, or None when kepubify can't make one. Its chapters
    are those of the KEPUB a device gets later: only the book's details can differ."""
    if not config.config_kepubifypath:
        yield None
        return
    folder = tempfile.mkdtemp(prefix="kepub_place_", dir=get_temp_dir())
    try:
        try:
            made = _run_kepubify(epub_path, folder)
        except (OSError, subprocess.SubprocessError) as ex:
            log.debug("No KEPUB from %s: %s", epub_path, ex)
            made = None
        yield made
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def refresh_stale_kepub(book, kepub_data):
    """Rebuild a stale stored KEPUB from the EPUB before it is sent (#1452). On any
    failure the old KEPUB is kept and sent."""
    try:
        stale = _kepub_is_stale(book, kepub_data)
    except Exception as ex:
        log.debug("KEPUB staleness check failed for book %s: %s", book.id, ex)
        return False
    if not stale:
        return False
    epub_path, kepub_path = stale
    tmp_dir = tempfile.mkdtemp(prefix="kepub_refresh_", dir=get_temp_dir())
    try:
        produced = _run_kepubify(epub_path, tmp_dir)
        # Copy next to the old file, then swap, so a reader never sees half a file
        shutil.copyfile(produced, kepub_path + ".tmp")
        os.replace(kepub_path + ".tmp", kepub_path)
        kepub_data.uncompressed_size = os.path.getsize(kepub_path)
        calibre_db.session.commit()
        log.info("Rebuilt stale KEPUB for book %s from its EPUB", book.id)
        return True
    except (OSError, subprocess.SubprocessError) as ex:
        log.warning("KEPUB refresh for book %s failed, sending the old one: %s", book.id, ex)
        try:
            calibre_db.session.rollback()
        except Exception:
            pass
        return False
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


_calibre_major_cache = {}


def _calibre_major(converter):
    """calibre's major version from ebook-convert --version, cached per binary (path, mtime)."""
    try:
        key = (converter, os.path.getmtime(converter))
    except OSError:
        return 0
    if key not in _calibre_major_cache:
        major = 0
        try:
            match = process_wait([converter, "--version"], pattern=r'\(calibre (\d+)')
            if match:
                major = int(match.group(1))
        except Exception as ex:
            log.debug("Could not read the calibre version of %s: %s", converter, ex)
        _calibre_major_cache[key] = major
    return _calibre_major_cache[key]


def kepub_available():
    """True when a KEPUB can be made from an EPUB: kepubify, or calibre 8 and later
    (older calibre, say a distro package on a pip install, cannot write KEPUB)."""
    if config.config_kepubifypath:
        return True
    converter = config.config_converterpath
    return bool(converter) and _calibre_major(converter) >= 8


def _keep_last_modified(book_id, value):
    """Put back a book's last_modified after an on-demand KEPUB conversion.

    Adding a format marks the book changed (#323). For a KEPUB made from the
    book's own EPUB nothing a device sees has changed, but a Kobo that just
    downloaded the book would be sent it again as changed on its next sync, and
    the Kobo then drops the copy it just downloaded, and the place in it.
    """
    if value is None:
        return
    try:
        calibre_db.session.query(db.Books).filter(db.Books.id == book_id).update(
            {db.Books.last_modified: value}, synchronize_session=False)
        calibre_db.session.commit()
    except Exception as ex:
        calibre_db.session.rollback()
        log.warning("Could not keep last_modified of book %s after the KEPUB conversion: %s", book_id, ex)


def get_accessible_book(book_id):
    """The book if the current user may open it, else None.

    Use this, not calibre_db.get_book, in any route that hands out a book's content: it
    applies the user's tag, column and language restrictions. Admins can open every book.
    """
    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
    if not book and getattr(current_user, 'role_admin', lambda: False)():
        log.debug("Admin fallback: unfiltered lookup of book id=%s", book_id)
        book = calibre_db.get_book(book_id)
    return book


def get_download_link(book_id, book_format, client):
    book_format = book_format.split(".")[0]
    book = get_accessible_book(book_id)

    if not book:
        log.error("Book id {} not found for downloading".format(book_id))
        abort(404)

    data1 = calibre_db.get_book_format(book.id, book_format.upper())
    if data1 and book_format == "kepub" and config.config_kepubifypath and not config.config_use_google_drive:
        refresh_stale_kepub(book, data1)
        # One made by an older version can hold a second XML declaration, and a Kobo won't open it.
        kepub_path = os.path.join(config.get_book_path(), book.path, data1.name + ".kepub")
        if epub_xml.tidy(kepub_path):
            log.info("Repaired the KEPUB of book %d", book.id)
    # calibre writes KEPUB too, so a pip install without kepubify still gets one
    if not data1 and book_format == "kepub" and kepub_available():
        data1 = calibre_db.get_book_format(book.id, "EPUB")
        if data1:
            log.info("KEPUB not found for book %d; converting on demand", book.id)
            kept = book.last_modified
            err = convert_book_format(book.id, config.get_book_path(), 'EPUB', 'KEPUB', None, blocking=True)
            if not err:
                _keep_last_modified(book.id, kept)
                data1 = calibre_db.get_book_format(book.id, "KEPUB")
            else:
                log.error("On-demand KEPUB conversion failed for book %d: %s", book.id, err)
                book_format = "epub"
    if not data1:
        log.error("Requested format %s for book id %s not found in database", book_format.upper(), book_id)
        abort(404)

    # collect downloaded books only for registered user and not for anonymous user
    if current_user.is_authenticated:
        ub.update_download(book_id, int(current_user.id))
        # CWA Stats Logging
        try:
            import json
            from flask import request
            
            # Detect source of download
            source = request.args.get('from', 'direct')
            referer = request.headers.get('Referer', '')
            if not source or source == 'direct':
                if '/search' in referer:
                    source = 'search'
                elif '/series' in referer:
                    source = 'series'
                elif '/author' in referer:
                    source = 'author'
                elif '/category' in referer:
                    source = 'category'
                elif '/book/' in referer:
                    source = 'book_detail'
                elif '/shelf' in referer:
                    source = 'shelf'
            
            cwa_db = CWA_DB()
            cwa_db.log_activity(
                user_id=current_user.id,
                user_name=current_user.name,
                event_type="DOWNLOAD",
                item_id=book_id,
                item_title=book.title,
                extra_data=json.dumps({'format': book_format, 'source': source})
            )
        except Exception as e:
            log.error(f"Failed to log download stats: {e}")

    file_name = book.title
    if len(book.authors) > 0:
        file_name = file_name + ' - ' + db._ordered_authors(book)[0].name
    file_name = get_valid_filename(file_name, replace_whitespace=False)
    headers = Headers()
    headers["Content-Type"] = mimetypes.types_map.get('.' + book_format, "application/octet-stream")
    headers["Content-Disposition"] = "attachment; filename=%s.%s; filename*=UTF-8''%s.%s" % (
        quote(file_name), book_format, quote(file_name), book_format)
    return do_download_file(book, book_format, client, data1, headers)


def clear_cover_thumbnail_cache(book_id):
    # Always allow clearing thumbnail cache
    # Remove from pending set when clearing cache (e.g., during book deletion)
    _pending_thumbnail_books.pop(book_id, None)
    WorkerThread.add(None, TaskClearCoverThumbnailCache(book_id), hidden=True)


def replace_cover_thumbnail_cache(book_id, book_path=None, last_modified=None):
    # Always allow replacing thumbnail cache
    # Remove from pending set to allow regeneration
    _pending_thumbnail_books.pop(book_id, None)
    # Try to queue clear task (not critical if it fails)
    try:
        WorkerThread.add(None, TaskClearCoverThumbnailCache(book_id), hidden=True)
    except Exception as e:
        log.error(f'Failed to queue thumbnail clear for book {book_id}: {e}')
    _claim_thumbnails(book_id)
    _queue_thumbnails(None, book_id, TaskGenerateCoverThumbnails, book_id, book_path=book_path,
                      last_modified=last_modified)


def delete_thumbnail_cache():
    WorkerThread.add(None, TaskClearCoverThumbnailCache(-1))


def add_book_to_thumbnail_cache(book_id):
    # Always generate thumbnails for new books
    # Ensure not in pending set (shouldn't be for new books, but defensive)
    _pending_thumbnail_books.pop(book_id, None)
    _claim_thumbnails(book_id)
    _queue_thumbnails(None, book_id, TaskGenerateCoverThumbnails, book_id)


def update_thumbnail_cache():
    # Always allow manual thumbnail cache updates
    task = TaskGenerateCoverThumbnails()
    WorkerThread.add(None, task)
    # Return task ID for tracking
    return task.id


def set_all_metadata_dirty():
    WorkerThread.add(None, TaskBackupMetadata(export_language=get_locale(),
                                              translated_title=_("Cover"),
                                              set_dirty=True,
                                              task_message=N_("Queue all books for metadata backup")),
                     hidden=False)

def get_internal_api_url(path):
    port = os.getenv('CWA_PORT_OVERRIDE', '8083').strip()
    if not port.isdigit():
        port = '8083'
    
    protocol = "http"
    certfile = config.get_config_certfile()
    keyfile = config.get_config_keyfile()
    if certfile and keyfile and os.path.isfile(certfile) and os.path.isfile(keyfile):
        protocol = "https"
        
    if not path.startswith("/"):
        path = "/" + path
        
    return f"{protocol}://127.0.0.1:{port}{path}"
