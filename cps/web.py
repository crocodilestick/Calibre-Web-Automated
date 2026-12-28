# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from . import paths as cwa_paths
import os
import pathlib
import mimetypes
import chardet  # dependency of requests
import re
import zipfile
import xml.etree.ElementTree as ET

from flask import Blueprint, jsonify
from flask import render_template, request, redirect, send_from_directory, send_file, make_response, abort, g
from flask import session as flask_session
from flask import current_app
from .cw_login import logout_user, current_user
from sqlalchemy.sql.expression import and_
from sqlalchemy.sql.functions import coalesce
from werkzeug.datastructures import Headers

from . import constants, logger, services, helper
from . import db, ub, config, app
from . import calibre_db
from .gdriveutils import getFileFromEbooksFolder, do_gdrive_download
from .helper import get_book_cover, get_series_cover_thumbnail, get_download_link
from .usermanagement import login_required_if_no_ano
from . import spa
from .usermanagement import user_login_required

# CWA Imports
import sqlite3
import time

import sys
sys.path.insert(1, cwa_paths.scripts_dir())

feature_support = {
    'ldap': bool(services.ldap),
    'goodreads': bool(services.goodreads_support),
    'kobo': bool(services.kobo),
    'hardcover' : bool(services.hardcover)
}

try:
    from . import oauth_bb
    # Import functions directly since they don't change
    register_user_with_oauth = oauth_bb.register_user_with_oauth
    logout_oauth_user = oauth_bb.logout_oauth_user

    feature_support['oauth'] = True
except ImportError:
    feature_support['oauth'] = False
    # Create a mock oauth_bb module for when OAuth is not available
    class MockOAuth:
        oauth_check = {}
        oauthblueprints = []
        @staticmethod
        def register_user_with_oauth(*args, **kwargs):
            return None
        @staticmethod  
        def logout_oauth_user(*args, **kwargs):
            return None
    oauth_bb = MockOAuth()
    register_user_with_oauth = oauth_bb.register_user_with_oauth
    logout_oauth_user = oauth_bb.logout_oauth_user

from functools import wraps

_start_time = time.time()

# What a browser shows as a page that can run scripts.
_SCRIPTABLE_TYPES = {"text/html", "application/xhtml+xml", "text/xml", "application/xml", "image/svg+xml"}

@app.after_request
def add_security_headers(resp):
    default_src = ([host.strip() for host in config.config_trustedhosts.split(',') if host] +
                   ["'self'", "'unsafe-inline'", "'unsafe-eval'"])
    csp = "default-src " + ' '.join(default_src)
    if request.endpoint == "web.read_book" and config.config_use_google_drive:
        csp +=" blob: "
    csp += "; font-src 'self' data:"
    if request.endpoint in ("web.read_book", "spa.serve"):
        csp += " blob: "
    csp += "; img-src 'self'"
    # The web app is one document, so this applies to all of its pages: metadata search
    # results and Hardcover matches show covers from other hosts.
    if request.endpoint == "spa.serve":
        csp += " https:"
    csp += " data:"
    if request.endpoint == "spa.serve":
        csp += " blob:"
    if config.config_use_google_drive:
        csp += " *"
    if request.endpoint == "web.read_book":
        csp += " blob: ; style-src-elem 'self' blob: 'unsafe-inline'; frame-src 'self' blob:"
    spa_hashes = getattr(g, "spa_script_hashes", None) if request.endpoint == "spa.serve" else None
    if spa_hashes is not None:
        # The web app shell: its EPUB reader renders books in same-origin blob iframes,
        # which inherit this policy. Only the app's own scripts may run there.
        csp += "; style-src-elem 'self' blob: 'unsafe-inline'; frame-src 'self' blob:"
        csp += "; script-src " + " ".join(default_src[:-2] + spa_hashes)
    csp += "; object-src 'none';"
    if request.endpoint == "web.serve_book" and resp.mimetype in _SCRIPTABLE_TYPES:
        # Someone uploaded this page: its scripts must not run as whoever opens it.
        csp += " sandbox;"
    resp.headers['Content-Security-Policy'] = csp
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['X-Frame-Options'] = 'SAMEORIGIN'
    resp.headers['X-XSS-Protection'] = '1; mode=block'
    resp.headers['Strict-Transport-Security'] = 'max-age=31536000';
    return resp


web = Blueprint('web', __name__)

log = logger.create()


# ################################### Login logic and rights management ###############################################


def download_required(f):
    @wraps(f)
    def inner(*args, **kwargs):
        if current_user.role_download():
            return f(*args, **kwargs)
        abort(403)

    return inner


def viewer_required(f):
    @wraps(f)
    def inner(*args, **kwargs):
        if current_user.role_viewer():
            return f(*args, **kwargs)
        abort(403)

    return inner


def cwa_get_library_location() -> str:
    return cwa_paths.library_dir()

def cwa_get_num_books_in_library() -> int:
    try:
        # Path to user's Calibre library's metadata.db
        db_path = os.path.join(cwa_get_library_location(), "metadata.db")
        # Connect to the SQLite database with simple retry for transient locks
        retries, count = 3, 0
        while retries:
            try:
                conn = sqlite3.connect(db_path, timeout=30)
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM books")
                count = cursor.fetchone()[0]
                conn.close()
                break
            except sqlite3.OperationalError as e:
                if 'locked' in str(e).lower() and retries > 1:
                    time.sleep(0.1)
                    retries -= 1
                    continue
                raise
        # Return the result
        return count
    except Exception:
        return 0


def read_books_page(page, are_read):
    """(books, pagination) the current user has read, or hasn't; for OPDS."""
    if not config.config_read_column:
        if are_read:
            db_filter = and_(ub.ReadBook.user_id == int(current_user.id),
                             ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED)
        else:
            db_filter = coalesce(ub.ReadBook.read_status, 0) != ub.ReadBook.STATUS_FINISHED
    else:
        try:
            if are_read:
                db_filter = db.cc_classes[config.config_read_column].value == True
            else:
                db_filter = coalesce(db.cc_classes[config.config_read_column].value, False) != True
        except (KeyError, AttributeError, IndexError):
            log.error("Custom Column No.{} does not exist in calibre database".format(config.config_read_column))
            return [], None

    entries, __, pagination = calibre_db.fill_indexpage(page, 0,
                                                            db.Books,
                                                            db_filter,
                                                            [],
                                                            True, config.config_read_column,
                                                            db.books_series_link,
                                                            db.Books.id == db.books_series_link.c.book,
                                                            db.Series, book_list=True)

    return entries, pagination


# ################################### Health Check ##################################################################

@web.route("/health/live")
def health_live():
    """Liveness only: answers as long as the web server can serve a request. Touches no
    database, so a slow or locked library can't make it fail. Used by cwa-web-watchdog."""
    return "ok", 200, {"Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store"}


@web.route("/health")
def health_check():
    uptime = time.time() - _start_time

    try:
        db_path = os.path.join(cwa_get_library_location(), "metadata.db")
        retries = 3
        while retries:
            try:
                # Read-only: a plain connect would create an empty metadata.db.
                conn = sqlite3.connect(pathlib.Path(os.path.abspath(db_path)).as_uri() + "?mode=ro", uri=True, timeout=30)
                cursor = conn.cursor()
                # Reads the schema and a page of books, so a missing or corrupt
                # library reports degraded (SELECT 1 never touches the file) (#1134).
                cursor.execute("SELECT id FROM books LIMIT 1")
                db_up = bool(config.db_configured)
                conn.close()
                break
            except sqlite3.OperationalError as e:
                if 'locked' in str(e).lower() and retries > 1:
                    time.sleep(0.1)
                    retries -= 1
                    continue
                raise
    except Exception:
        db_up = False

    return jsonify({
        "status": "ok" if db_up else "degraded",
        "uptime": uptime,
        "version": f"CWA/{constants.INSTALLED_VERSION}",
    }), 200 if db_up else 503


def auto_generic_oauth_allowed():
    """Whether a signed-out visitor on this host goes straight to Generic OAuth
    (CWA_OAUTH_AUTO_LOGIN_HOSTS), once per session. The classic home page and the
    web app's login page (/api/v1/auth/config?auto=1) both ask."""
    configured_hosts = {
        host.strip().lower()
        for host in os.environ.get("CWA_OAUTH_AUTO_LOGIN_HOSTS", "").split(",")
        if host.strip()
    }
    if not configured_hosts:
        return False
    host = request.host.lower()
    return (
        (host in configured_hosts or host.rsplit(":", 1)[0] in configured_hosts)
        and config.config_login_type == constants.LOGIN_OAUTH
        and "generic.login" in current_app.view_functions
        and not current_user.is_authenticated
        and not flask_session.get("_cwa_auto_oauth_attempted", False)
    )


# ################################### Download/Send ##################################################################


@web.route("/cover/<int:book_id>")
@web.route("/cover/<int:book_id>/<string:resolution>")
@login_required_if_no_ano
def get_cover(book_id, resolution=None):
    resolutions = {
        'og': constants.COVER_THUMBNAIL_ORIGINAL,
        'sm': constants.COVER_THUMBNAIL_SMALL,
        'md': constants.COVER_THUMBNAIL_MEDIUM,
        'lg': constants.COVER_THUMBNAIL_LARGE,
    }
    cover_resolution = resolutions.get(resolution, None)
    return get_book_cover(book_id, cover_resolution)


@web.route("/series_cover/<int:series_id>")
@web.route("/series_cover/<int:series_id>/<string:resolution>")
@login_required_if_no_ano
def get_series_cover(series_id, resolution=None):
    resolutions = {
        'og': constants.COVER_THUMBNAIL_ORIGINAL,
        'sm': constants.COVER_THUMBNAIL_SMALL,
        'md': constants.COVER_THUMBNAIL_MEDIUM,
        'lg': constants.COVER_THUMBNAIL_LARGE,
    }
    cover_resolution = resolutions.get(resolution, None)
    return get_series_cover_thumbnail(series_id, cover_resolution)


@web.route("/robots.txt")
def get_robots():
    try:
        return send_from_directory(constants.STATIC_DIR, "robots.txt")
    except PermissionError:
        log.error("No permission to access robots.txt file.")
        abort(403)


def _is_valid_container_xml(container_bytes):
    try:
        ET.fromstring(container_bytes)
        return True
    except Exception:
        return False


def _sanitize_container_xml(container_bytes):
    try:
        text = container_bytes.decode("utf-8", errors="replace")
    except Exception:
        return container_bytes

    decl_pattern = re.compile(r"<\?xml[^>]*\?>")
    decls = list(decl_pattern.finditer(text))
    if len(decls) <= 1:
        return container_bytes

    first = decls[0]
    cleaned = text[:first.end()] + decl_pattern.sub("", text[first.end():])
    return cleaned.encode("utf-8")


def _get_fixed_epub_path(book_id, original_path):
    fix_dir = os.path.join(constants.CONFIG_DIR, "epub_fixes")
    try:
        os.makedirs(fix_dir, exist_ok=True)
    except Exception:
        return None

    try:
        mtime = int(os.path.getmtime(original_path))
    except Exception:
        mtime = 0
    return os.path.join(fix_dir, f"{book_id}_{mtime}.epub")


def _repair_epub_container_if_needed(book_id, original_path):
    try:
        with zipfile.ZipFile(original_path, "r") as zin:
            container_bytes = zin.read("META-INF/container.xml")
            if _is_valid_container_xml(container_bytes):
                return None

        fixed_path = _get_fixed_epub_path(book_id, original_path)
        if not fixed_path:
            return None
        if os.path.exists(fixed_path):
            return fixed_path

        temp_path = fixed_path + ".tmp"
        with zipfile.ZipFile(original_path, "r") as zin, zipfile.ZipFile(temp_path, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "META-INF/container.xml":
                    data = _sanitize_container_xml(data)

                zi = zipfile.ZipInfo(item.filename)
                zi.date_time = item.date_time
                zi.compress_type = item.compress_type
                zi.external_attr = item.external_attr
                zi.internal_attr = item.internal_attr
                zi.extra = item.extra
                zi.comment = item.comment
                zout.writestr(zi, data, compress_type=item.compress_type)

        os.replace(temp_path, fixed_path)
        return fixed_path
    except KeyError:
        return None
    except Exception as ex:
        log.error("Failed to repair EPUB container.xml for book %s: %s", book_id, ex)
        return None


@web.route("/show/<int:book_id>/<book_format>", defaults={'anyname': 'None'})
@web.route("/show/<int:book_id>/<book_format>/<anyname>")
@login_required_if_no_ano
@viewer_required
def serve_book(book_id, book_format, anyname):
    book_format = book_format.split(".")[0]
    book = helper.get_accessible_book(book_id)
    data = calibre_db.get_book_format(book_id, book_format.upper()) if book else None
    if not data:
        return "File not in Database"
    range_header = request.headers.get('Range', None)

    if config.config_use_google_drive:
        try:
            headers = Headers()
            headers["Content-Type"] = mimetypes.types_map.get('.' + book_format, "application/octet-stream")
            if not range_header:
                log.info('Serving book: %s', data.name)
                headers['Accept-Ranges'] = 'bytes'
            df = getFileFromEbooksFolder(book.path, data.name + "." + book_format)
            return do_gdrive_download(df, headers, (book_format.upper() == 'TXT'))
        except AttributeError as ex:
            log.error_or_exception(ex)
            return "File Not Found"
    else:
        if book_format.upper() in ('EPUB', 'KEPUB'):
            original_path = os.path.join(config.get_book_path(), book.path, data.name + "." + book_format)
            fixed_path = _repair_epub_container_if_needed(book_id, original_path)
            if fixed_path:
                response = make_response(send_file(fixed_path, mimetype="application/epub+zip"))
                if not range_header:
                    log.info('Serving repaired book: %s', data.name)
                    response.headers['Accept-Ranges'] = 'bytes'
                return response
        if book_format.upper() == 'TXT':
            log.info('Serving book: %s', data.name)
            try:
                rawdata = open(os.path.join(config.get_book_path(), book.path, data.name + "." + book_format),
                               "rb").read()
                result = chardet.detect(rawdata)
                try:
                    text_data = rawdata.decode(result['encoding']).encode('utf-8')
                except UnicodeDecodeError as e:
                    log.error("Encoding error in text file {}: {}".format(book.id, e))
                    if "surrogate" in e.reason:
                        text_data = rawdata.decode(result['encoding'], 'surrogatepass').encode('utf-8', 'surrogatepass')
                    else:
                        text_data = rawdata.decode(result['encoding'], 'ignore').encode('utf-8', 'ignore')
                response = make_response(text_data)
                response.headers['Content-Type'] = 'text/plain; charset=utf-8'
                return response
            except FileNotFoundError:
                log.error("File Not Found")
                return "File Not Found"
        # enable byte range read of pdf
        response = make_response(
            send_from_directory(os.path.join(config.get_book_path(), book.path), data.name + "." + book_format))
        if not range_header:
            log.info('Serving book: %s', data.name)
            response.headers['Accept-Ranges'] = 'bytes'
        return response


@web.route("/download/<int:book_id>/<book_format>", defaults={'anyname': 'None'})
@web.route("/download/<int:book_id>/<book_format>/<anyname>")
@login_required_if_no_ano
@download_required
def download_link(book_id, book_format, anyname):
    client = "kobo" if "Kobo" in request.headers.get('User-Agent', '') else ""
    return get_download_link(book_id, book_format, client)


def log_email_activity(book_id, book_format):
    """Record a send-to-eReader in the CWA activity log; never fails the send."""
    try:
        from scripts.cwa_db import CWA_DB
        book = calibre_db.get_book(book_id)
        cwa_db = CWA_DB()
        cwa_db.log_activity(
            user_id=int(current_user.id),
            user_name=current_user.name,
            event_type='EMAIL',
            item_id=book_id,
            item_title=book.title if book else 'Unknown',
            extra_data=book_format.upper()
        )
    except Exception as e:
        log.debug(f"Failed to log email activity: {e}")


# ################################### Logout ##########################################################################


@web.route('/logout')
@user_login_required
def logout():
    if current_user is not None and current_user.is_authenticated:
        if feature_support['oauth'] and (config.config_login_type == 2 or config.config_login_type == 3):
            logout_oauth_user()
        ub.delete_user_session(current_user.id, flask_session.get('_id', ""))
        logout_user()

    # Clear login redirect count on logout to prevent false positives
    flask_session.pop('_login_redirect_count', None)

    log.debug("User logged out")
    return redirect(spa.address("login"))


# ################################### PDF and DjVu viewers ###############################################################

@web.route("/read/<int:book_id>/<book_format>")
def read_book(book_id, book_format):
    """The PDF and DjVu viewers, which the app's reader shows in a frame (?viewer=1). The address
    was the classic reader's, so without that it leads to the app's."""
    if not request.args.get("viewer"):
        return redirect(spa.address("read/{}".format(book_id), format=book_format.upper()))
    return _page_viewer(book_id, book_format.lower())


@login_required_if_no_ano
@viewer_required
def _page_viewer(book_id, book_format):
    if book_format not in ("pdf", "djvu", "djv"):
        abort(404)
    book = calibre_db.get_filtered_book(book_id)
    if not book:
        log.debug("Selected book is unavailable. File does not exist or is not accessible")
        abort(404)

    # The reader's API call has logged the read (cps/api/reader.py).
    if book_format == "pdf":
        return render_template('readpdf.html', pdffile=book_id, title=book.title)
    return render_template('readdjvu.html', djvufile=book_id, title=book.title, extension=book_format)
