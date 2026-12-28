# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import smtplib
import ssl
import threading
import socket
import mimetypes

from io import StringIO
from email.message import EmailMessage
from email.utils import formatdate, parseaddr, make_msgid
from email.generator import Generator
from flask_babel import lazy_gettext as N_

from cps.ereader_emails import bare_address
from cps.services.worker import CalibreTask, STAT_WAITING
from cps.services import gmail, kept_tasks
from cps.embed_helper import do_calibre_export
from cps.file_helper import get_temp_dir
from cps import send_title
from cps import logger, config
from cps import gdriveutils
from cps.string_helper import strip_whitespaces
import uuid

log = logger.create()

CHUNKSIZE = 8192


class _Utf8(str):
    """smtplib encodes the user name and password as ASCII, which fails on an umlaut.
    Servers take UTF-8 (RFC 4616), and ASCII is the same in both."""

    def encode(self, *_args):
        return str.encode(self, "utf-8")


# Class for sending email with ability to get current progress
class EmailBase:

    transferSize = 0
    progress = 0
    _logging_in = False

    def auth(self, mechanism, authobject, **kwargs):
        """Log in, keeping the exchange out of the debug log: it carries the user name and password,
        only base64 encoded, and AUTH LOGIN sends them on lines of their own."""
        log.debug('send: AUTH %s (login not logged)', mechanism)
        self._logging_in = True
        try:
            def answer(challenge=None):
                text = authobject() if challenge is None else authobject(challenge)
                return None if text is None else _Utf8(text)
            self.password = _Utf8(self.password)  # CRAM-MD5 encodes it itself
            return super().auth(mechanism, answer, **kwargs)
        finally:
            self._logging_in = False

    def data(self, msg):
        self.transferSize = len(msg)
        (code, resp) = smtplib.SMTP.data(self, msg)
        self.progress = 0
        return (code, resp)

    def send(self, strg):
        """Send `strg' to the server."""
        if not self._logging_in:
            log.debug_no_auth('send: {}'.format(strg[:300]))
        if hasattr(self, 'sock') and self.sock:
            try:
                if self.transferSize:
                    lock = threading.Lock()
                    lock.acquire()
                    self.transferSize = len(strg)
                    lock.release()
                    for i in range(0, self.transferSize, CHUNKSIZE):
                        # sendall: send() may take only part of the chunk when the connection
                        # is slow, and the rest would be missing from the book
                        if isinstance(strg, bytes):
                            self.sock.sendall((strg[i:i + CHUNKSIZE]))
                        else:
                            self.sock.sendall((strg[i:i + CHUNKSIZE]).encode('utf-8'))
                        lock.acquire()
                        self.progress = i
                        lock.release()
                else:
                    self.sock.sendall(strg.encode('utf-8'))
            except socket.error:
                self.close()
                raise smtplib.SMTPServerDisconnected('Server not connected')
        else:
            raise smtplib.SMTPServerDisconnected('please run connect() first')

    def _print_debug(self, *args):
        if not self._logging_in:
            log.debug(args)

    def getTransferStatus(self):
        if self.transferSize:
            lock2 = threading.Lock()
            lock2.acquire()
            value = int((float(self.progress) / float(self.transferSize))*100)
            lock2.release()
            return value / 100
        else:
            return 1


# Class for sending email with ability to get current progress, derived from emailbase class
class Email(EmailBase, smtplib.SMTP):

    def __init__(self, *args, **kwargs):
        smtplib.SMTP.__init__(self, *args, **kwargs)


# Class for sending ssl encrypted email with ability to get current progress, , derived from emailbase class
class EmailSSL(EmailBase, smtplib.SMTP_SSL):

    def __init__(self, *args, **kwargs):
        smtplib.SMTP_SSL.__init__(self, *args, **kwargs)


class TaskEmail(CalibreTask):
    kept = False        # whether services/kept_tasks.py has a note of it

    def __init__(self, subject, filepath, attachment, settings, recipient, task_message, text, id=0, internal=False):
        super(TaskEmail, self).__init__(task_message)
        self.subject = subject
        self.attachment = attachment
        self.settings = settings
        self.filepath = filepath
        self.recipient = recipient
        self.text = text
        self.asyncSMTP = None
        self.book_id = id
        self.results = dict()
        self.sent_title = None

    @property
    def stat(self):
        return self._stat

    @stat.setter
    def stat(self, x):
        self._stat = x
        if self.kept and x != STAT_WAITING:
            kept_tasks.forget(self.id)

    # from calibre code:
    # https://github.com/kovidgoyal/calibre/blob/731ccd92a99868de3e2738f65949f19768d9104c/src/calibre/utils/smtp.py#L60
    def get_msgid_domain(self):
        try:
            # Parse out the address from the From line, and then the domain from that
            from_email = parseaddr(self.settings["mail_from"])[1]
            msgid_domain = strip_whitespaces(from_email.partition('@')[2])
            # This can sometimes sneak through parseaddr if the input is malformed
            msgid_domain = strip_whitespaces(msgid_domain.rstrip('>'))
        except Exception:
            msgid_domain = ''
        return msgid_domain or 'calibre-web.com'

    def prepare_message(self):
        message = EmailMessage()
        # message = MIMEMultipart()
        message['From'] = self.settings["mail_from"]
        message['To'] = self.recipient
        message['Subject'] = self.subject
        message['Date'] = formatdate(localtime=True)
        message['Message-ID'] = make_msgid(domain=self.get_msgid_domain())
        message.set_content(self.text.encode('UTF-8'), "text", "plain")
        if self.attachment:
            # Admin title template (#285): the title written into the sent copy and used
            # for the attachment's file name (#1556). None keeps the book as it is.
            self.sent_title = send_title.title_for_book_id(getattr(config, "config_send_title_template", ""),
                                                           getattr(self, "book_id", 0))
            data = self._get_attachment(self.filepath, self.attachment)
            if data:
                # Set mimetype
                content_type, encoding = mimetypes.guess_type(self.attachment)
                if content_type is None or encoding is not None:
                    content_type = 'application/octet-stream'
                main_type, sub_type = content_type.split('/', 1)
                message.add_attachment(data, maintype=main_type, subtype=sub_type,
                                       filename=self._attachment_name())
            else:
                self._handleError("Attachment not found")
                return
        # Serialize headers up to the 998 character line limit. With the default 78 a
        # long file name is split into RFC 2231 continuations (filename*0*=...), which
        # some send-to-device services (PocketBook) don't read, so the mail arrives
        # "without documents" (#1309). Body parts are already encoded at 76 columns.
        message.policy = message.policy.clone(max_line_length=998)
        return message

    def run(self, worker_thread):
        try:
            # create MIME message
            msg = self.prepare_message()
            if not msg:
                return
            if self.settings['mail_server_type'] == 0:
                self.send_standard_email(msg)
            else:
                self.send_gmail_email(msg)
        except MemoryError as e:
            log.error_or_exception(e, stacklevel=3)
            self._handleError('MemoryError sending e-mail: {}'.format(str(e)))
        except (smtplib.SMTPException, smtplib.SMTPAuthenticationError) as e:
            log.error_or_exception(e, stacklevel=3)
            if hasattr(e, "smtp_error"):
                text = e.smtp_error.decode('utf-8').replace("\n", '. ')
            elif hasattr(e, "message"):
                text = e.message
            elif hasattr(e, "args"):
                if isinstance(e, smtplib.SMTPRecipientsRefused):
                    refused = []
                    for recipient, status in e.recipients.items():
                        code, msg = status
                        if isinstance(msg, bytes):
                            msg = msg.decode('utf-8', errors='ignore')
                        refused.append(f"{recipient}: {code} {msg}")
                    text = ", ".join(refused)
                else:
                    processed_args = []
                    for arg in e.args:
                        if isinstance(arg, bytes):
                            processed_args.append(arg.decode('utf-8', errors='ignore'))
                        else:
                            processed_args.append(str(arg))
                    text = '\n'.join(processed_args)
            else:
                text = ''
            self._handleError('Smtplib Error sending e-mail: {}'.format(text))
        except (socket.error) as e:
            log.error_or_exception(e, stacklevel=3)
            self._handleError('Socket Error sending e-mail: {}'.format(e.strerror or e))
        except Exception as ex:
            log.error_or_exception(ex, stacklevel=3)
            self._handleError('Error sending e-mail: {}'.format(ex))

    def send_standard_email(self, msg):
        use_ssl = int(self.settings.get('mail_use_ssl', 0))
        timeout = 600  # set timeout to 5mins
        use_unverified_context = os.getenv("SMTP_ALLOW_UNVERIFIED_SSL", "false").strip().lower() in ("1", "true", "yes", "on")

        # on python3 debugoutput is caught with overwritten _print_debug function
        log.debug("Start sending e-mail")
        if use_ssl == 2:
            context = ssl.create_default_context()
            if use_unverified_context:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            self.asyncSMTP = EmailSSL(self.settings["mail_server"], self.settings["mail_port"],
                                       timeout=timeout, context=context)
        else:
            self.asyncSMTP = Email(self.settings["mail_server"], self.settings["mail_port"], timeout=timeout)

        # link to logginglevel
        if logger.is_debug_enabled():
            self.asyncSMTP.set_debuglevel(1)
        if use_ssl == 1:
            context = ssl.create_default_context()
            if use_unverified_context:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            self.asyncSMTP.starttls(context=context)
        # Authenticate only with both a login and a password; a relay without
        # authentication answers "SMTP AUTH extension not supported" (#1141).
        if self.settings["mail_login"] and self.settings["mail_password_e"]:
            self.asyncSMTP.login(str(self.settings["mail_login"]), str(self.settings["mail_password_e"]))

        # Convert message to something to send
        fp = StringIO()
        gen = Generator(fp, mangle_from_=False)
        gen.flatten(msg)

        # Envelope recipient must be the bare address, the To header may carry a display name
        self.asyncSMTP.sendmail(self.settings["mail_from"], bare_address(self.recipient), fp.getvalue())
        try:
            self.asyncSMTP.quit()
        except (smtplib.SMTPException, OSError) as e:
            # The server has taken the mail; some hang up instead of saying goodbye.
            log.debug("E-mail: the server closed the connection after taking the mail: %s", e)
        self._handleSuccess()
        log.debug("E-mail send successfully")

    def send_gmail_email(self, message):
        gmail.send_messsage(self.settings.get('mail_gmail_token', None), message)
        self._handleSuccess()

    @property
    def progress(self):
        if self.asyncSMTP is not None:
            return self.asyncSMTP.getTransferStatus()
        else:
            return self._progress

    @progress.setter
    def progress(self, x):
        """This gets explicitly set when handle(Success|Error) are called. In this case, remove the SMTP connection"""
        if x == 1:
            self.asyncSMTP = None
            self._progress = x

    def _attachment_name(self):
        """The attachment's file name: the template title when one is set, else the stored name."""
        if not getattr(self, "sent_title", None):
            return self.attachment
        from cps.helper import get_valid_filename
        name = get_valid_filename(self.sent_title, replace_whitespace=False)
        if not name:
            return self.attachment
        ext = self.attachment[len(os.path.splitext(self.attachment)[0]):]
        return name + ext

    def _get_attachment(self, book_path, filename):
        """Bytes of the file to attach: a temporary copy with embedded metadata and the
        template title where those are on, and a drawn cover where the book has none;
        else the library file. The library file is never changed."""
        calibre_path = config.get_book_path()
        extension = os.path.splitext(filename)[1][1:]
        library_file = os.path.join(calibre_path, book_path, filename)
        temp_files = []
        try:
            if config.config_use_google_drive:
                df = gdriveutils.getFileFromEbooksFolder(book_path, filename)
                if not df:
                    return None
                if not os.path.exists(os.path.join(calibre_path, book_path)):
                    os.makedirs(os.path.join(calibre_path, book_path))
                df.GetContentFile(library_file)
                temp_files.append(library_file)
            datafile = library_file
            if config.config_binariesdir and config.config_embed_metadata:
                data_path, data_file = do_calibre_export(self.book_id, extension)
                if data_path and data_file:
                    export_file = os.path.join(data_path, data_file + "." + extension)
                    if os.path.isfile(export_file):
                        datafile = export_file
                        temp_files.extend((export_file, data_path))
                    else:
                        log.warning('Metadata export produced no file, sending without embedded metadata')
            title = getattr(self, "sent_title", None)
            cover = send_title.cover_for_book_id(getattr(self, "book_id", 0), datafile)
            if title or cover:
                titled = send_title.apply_title(config.config_binariesdir, datafile, title,
                                                get_temp_dir(), cover)
                if titled:
                    datafile = titled
                    temp_files.append(titled)
                elif title:
                    # Say so on the Tasks page, not only in the log.
                    self.message = "{} ({})".format(
                        self.message, N_("sent with its original title: calibre's ebook-meta is missing or failed"))
            with open(datafile, 'rb') as file_:
                return file_.read()
        except IOError as e:
            log.error_or_exception(e, stacklevel=3)
            log.error('The requested file could not be read. Maybe wrong permissions?')
            return None
        finally:
            for path in temp_files:
                try:
                    os.rmdir(path) if os.path.isdir(path) else os.remove(path)
                except OSError:
                    pass

    @property
    def name(self):
        return N_("E-mail")

    @property
    def is_cancellable(self):
        return False

    def __str__(self):
        return "E-mail {}, {}".format(self.name, self.subject)
