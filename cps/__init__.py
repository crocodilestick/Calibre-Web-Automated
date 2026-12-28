# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

__package__ = "cps"

import sys
import os
import mimetypes
import time

from flask import Flask, g, request, session
from .MyLoginManager import MyLoginManager
from flask_principal import Principal
from werkzeug.middleware.proxy_fix import ProxyFix

from . import logger
from . import constants
from . import paths as _cwa_paths

# Calibre tools started from the web process (conversions, exports, send to eReader)
# inherit these. Without calibre's settings folder they looked under HOME, /root in the
# container, and ran without the plugins (#623). As root, Qt WebEngine needs --no-sandbox
# or EPUB to PDF fails (#1247).
os.environ.update({k: v for k, v in _cwa_paths.calibre_env().items()
                   if k in ("QTWEBENGINE_CHROMIUM_FLAGS", "CALIBRE_CONFIG_DIRECTORY")})
# Our compose file used to ship this line filled in with the example text. It is no token.
if os.environ.get("HARDCOVER_TOKEN", "").strip().lower() == "your_hardcover_api_key_here":
    del os.environ["HARDCOVER_TOKEN"]
from .cli import CliParameter
from .reverseproxy import ReverseProxied
from .server import WebServer
from .dep_check import dependency_check
from .updater import Updater
from . import config_sql
from . import cache_buster
from . import ub, db, magic_shelf

try:
    from flask_limiter import Limiter
    limiter_present = True
except ImportError:
    limiter_present = False
try:
    from flask_wtf.csrf import CSRFProtect
    wtf_present = True
except ImportError:
    wtf_present = False


mimetypes.init()
mimetypes.add_type('application/xhtml+xml', '.xhtml')
mimetypes.add_type('application/epub+zip', '.epub')
mimetypes.add_type('application/epub+zip', '.kepub')
mimetypes.add_type('text/xml', '.fb2')
mimetypes.add_type('application/x-mobipocket-ebook', '.mobi')
mimetypes.add_type('application/x-mobipocket-ebook', '.prc')
mimetypes.add_type('application/vnd.amazon.ebook', '.azw')
mimetypes.add_type('application/x-mobi8-ebook', '.azw3')
mimetypes.add_type('application/vnd.comicbook-rar', '.cbr')
mimetypes.add_type('application/vnd.comicbook+zip', '.cbz')
mimetypes.add_type('application/x-cbt', '.cbt')
mimetypes.add_type('application/x-7z-compressed', '.cb7')
mimetypes.add_type('image/vnd.djvu', '.djv')
mimetypes.add_type('image/vnd.djvu', '.djvu')
mimetypes.add_type('application/mpeg', '.mpeg')
mimetypes.add_type('audio/mpeg', '.mp3')
mimetypes.add_type('audio/x-m4a', '.m4a')
mimetypes.add_type('audio/x-m4a', '.m4b')
mimetypes.add_type('audio/x-hx-aac-adts', '.aac')
mimetypes.add_type('audio/vnd.dolby.dd-raw', '.ac3')
mimetypes.add_type('video/x-ms-asf', '.asf')
mimetypes.add_type('audio/ogg', '.ogg')
mimetypes.add_type('application/ogg', '.oga')
mimetypes.add_type('text/css', '.css')
mimetypes.add_type('application/x-ms-reader', '.lit')
mimetypes.add_type('text/javascript; charset=UTF-8', '.js')
mimetypes.add_type('application/vnd.adobe.adept+xml', '.acsm')
mimetypes.add_type('application/vnd.amazon.ebook', '.kfx')
mimetypes.add_type('application/zip', '.kfx-zip')
mimetypes.add_type('application/x-zip-compressed-fb2', '.fbz')

log = logger.create()

app = Flask(__name__)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.environ.get('SESSION_COOKIE_SECURE', 'False').lower() == 'true',
    SESSION_COOKIE_SAMESITE='Lax',
    REMEMBER_COOKIE_SAMESITE='Strict',
    WTF_CSRF_SSL_STRICT=False,
    SESSION_COOKIE_NAME=os.environ.get('COOKIE_PREFIX', "") + "session",
    REMEMBER_COOKIE_NAME=os.environ.get('COOKIE_PREFIX', "") + "remember_token",
    TEMPLATES_AUTO_RELOAD=os.environ.get('DEVELOP_ON', 'False').lower() == 'true',
)

# Fix for running behind reverse proxy (e.g. nginx, apache, caddy, ...)
# Without it, url_for will generate http:// urls even if https:// is used
# Set TRUSTED_PROXY_COUNT to the number of proxies in your chain (default: 1)
# For CF Tunnel + reverse proxy, use TRUSTED_PROXY_COUNT=2
num_proxies = int(os.environ.get('TRUSTED_PROXY_COUNT', '1'))
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=num_proxies, x_proto=num_proxies, x_host=num_proxies, x_prefix=num_proxies)
log.info(f'ProxyFix configured to trust {num_proxies} proxy(ies) for X-Forwarded-* headers')

lm = MyLoginManager()

cli_param = CliParameter()

config = config_sql.ConfigSQL()

if wtf_present:
    csrf = CSRFProtect()
else:
    csrf = None

calibre_db = db.CalibreDB()

web_server = WebServer()

updater_thread = Updater()

if limiter_present:
    limiter = Limiter(key_func=True, headers_enabled=True, auto_check=False, swallow_errors=False)
else:
    limiter = None


def catch_up_with_saved_settings():
    """Read the settings again if another web worker saved them (cps/services/generation.py).
    True when they were read again."""
    from . import services
    from .services import generation
    if generation.behind(generation.CONFIG) is None:
        return False
    value = generation.current(generation.CONFIG)
    config.load()
    generation.mark_seen(generation.CONFIG, value)
    if services.goodreads_support:
        services.goodreads_support.connect(config.config_goodreads_api_key, config.config_use_goodreads)
    log.info("Settings changed in another worker; reloaded")
    return True


def _autodetect_subtitle_column():
    try:
        matches = calibre_db.session.query(db.CustomColumns).filter(
            db.CustomColumns.label == "subtitle",
            db.CustomColumns.mark_for_delete == 0,
            db.CustomColumns.datatype.in_(["text", "comments"])
        ).all()
        if len(matches) == 1:
            config.config_subtitle_column = matches[0].id
            config.save()
            log.info("[autoconfig] Set subtitle column to '%s' (id=%d)", matches[0].name, matches[0].id)
    except Exception as e:
        log.warning("[autoconfig] Subtitle column autodetection failed: %s", e)


def create_app():
    if csrf:
        csrf.init_app(app)

    cli_param.init()

    ub.init_db(cli_param.settings_path)
    # pylint: disable=no-member
    encrypt_key, error = config_sql.get_encryption_key(os.path.dirname(cli_param.settings_path))

    needs_subtitle_autodetect = config_sql.load_configuration(ub.session, encrypt_key)
    config.init_config(ub.session, encrypt_key, cli_param)

    # Intelligent Security Configuration
    # Force SESSION_COOKIE_SECURE if OAuth is enabled OR if "Use via HTTPS" is checked
    # This ensures OAuth works (requires Secure cookies) while allowing HTTP for standard login if desired
    if config.config_login_type == constants.LOGIN_OAUTH or getattr(config, 'config_use_https', False):
        app.config['SESSION_COOKIE_SECURE'] = True
        app.config['REMEMBER_COOKIE_SECURE'] = True
        app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
        log.info("Enforcing SESSION_COOKIE_SECURE=True (OAuth enabled or HTTPS enforced)")
    else:
        # Fallback to environment variable or False
        app.config['SESSION_COOKIE_SECURE'] = os.environ.get('SESSION_COOKIE_SECURE', 'False').lower() == 'true'
        log.info(f"SESSION_COOKIE_SECURE set to {app.config['SESSION_COOKIE_SECURE']} (Standard/LDAP login)")

    # Set OAuth redirect host consistency
    if hasattr(config, 'config_oauth_redirect_host') and config.config_oauth_redirect_host:
        from urllib.parse import urlparse
        parsed = urlparse(config.config_oauth_redirect_host)
        if parsed.netloc:
            app.config['FORCE_HOST_FOR_REDIRECTS'] = parsed.netloc

    if error:
        log.error(error)

    ub.password_change(cli_param.user_credentials)

    if sys.version_info < (3, 0):
        log.info(
            '*** Python2 is EOL since end of 2019, this version of Calibre-Web is no longer supporting Python2, '
            'please update your installation to Python3 ***')
        print(
            '*** Python2 is EOL since end of 2019, this version of Calibre-Web is no longer supporting Python2, '
            'please update your installation to Python3 ***')
        web_server.stop(True)
        sys.exit(5)

    lm.login_view = '/login'  # a page of the web app
    lm.anonymous_user = ub.Anonymous
    lm.session_protection = 'strong' if config.config_session == 1 else "basic"

    from .calibre_init import init_calibre_db_from_config
    init_calibre_db_from_config(config, cli_param.settings_path)
    calibre_db.init_db()

    if needs_subtitle_autodetect and calibre_db.session is not None:
        _autodetect_subtitle_column()

    updater_thread.init_updater(config, web_server)
    # Perform dry run of updater and exit afterward
    if cli_param.dry_run:
        updater_thread.dry_run()
        sys.exit(0)
    updater_thread.start()
    requirements = dependency_check()
    for res in requirements:
        if res['found'] == "not installed":
            message = ('Cannot import {name} module, it is needed to run calibre-web, '
                       'please install it using "pip install {name}"').format(name=res["name"])
            log.info(message)
            print("*** " + message + " ***")
            web_server.stop(True)
            sys.exit(8)
    for res in requirements + dependency_check(True):
        log.info('*** "{}" version does not meet the requirements. '
                 'Should: {}, Found: {}, please consider installing required version ***'
                 .format(res['name'],
                         res['target'],
                         res['found']))
    app.wsgi_app = ReverseProxied(app.wsgi_app)

    if os.environ.get('FLASK_DEBUG'):
        cache_buster.init_cache_busting(app)
    log.info('Starting Calibre Web...')
    Principal(app)
    lm.init_app(app)
    app.secret_key = os.getenv('SECRET_KEY', config_sql.get_flask_session_key(ub.session))

    web_server.init_app(app, config)
    from .cw_babel import babel, get_locale
    if hasattr(babel, "localeselector"):
        babel.init_app(app)
        babel.localeselector(get_locale)
    else:
        babel.init_app(app, locale_selector=get_locale)

    # Initialize OAuth blueprints AFTER babel to ensure translations are loaded
    # Issue: OAuth blueprint generation was happening during module import (before babel init),
    # causing babel.list_translations() to return empty list and hiding language options
    if ub.oauth_support:
        try:
            from . import oauth_bb
            oauth_bb.init_oauth_blueprints()
            log.info("OAuth blueprints initialized successfully")
        except Exception as e:
            log.error("Failed to initialize OAuth blueprints: %s", e)

    from . import services

    if services.ldap:
        services.ldap.init_app(app, config)
    if services.goodreads_support:
        services.goodreads_support.connect(config.config_goodreads_api_key,
                                           config.config_use_goodreads)
    config.store_calibre_uuid(calibre_db, db.Library_Id)
    # Configure rate limiter
    # https://limits.readthedocs.io/en/stable/storage.html
    app.config.update(RATELIMIT_ENABLED=config.config_ratelimiter)
    if config.config_limiter_uri != "" and not cli_param.memory_backend:
        app.config.update(RATELIMIT_STORAGE_URI=config.config_limiter_uri)
        if config.config_limiter_options != "":
            app.config.update(RATELIMIT_STORAGE_OPTIONS=config.config_limiter_options)
    elif not cli_param.memory_backend:
        # Several web workers would each count in memory: share the counters in a file
        # so the login limit stays a limit (cps/services/limiter_storage.py).
        from .services import limiter_storage
        if limiter_storage.wanted():
            app.config.update(RATELIMIT_STORAGE_URI=limiter_storage.default_uri())
    try:
        limiter.init_app(app)
    except Exception as e:
        log.error('Wrong Flask Limiter configuration, falling back to default: {}'.format(e))
        app.config.update(RATELIMIT_STORAGE_URI=None)
        limiter.init_app(app)

    # Several web workers: catch up on a settings save or library reconnect that another
    # worker did (cps/services/generation.py). Runs before every other request hook.
    from .services import generation
    generation.mark_seen(generation.CONFIG)
    generation.mark_seen(generation.LIBRARY)

    from .spa import SessionInterface, is_file_request
    app.session_interface = SessionInterface()

    _library_file_check = [0.0]

    @app.before_request
    def _cwa_catch_up_with_other_workers():
        if is_file_request():
            return
        try:
            catch_up_with_saved_settings()
            if generation.behind(generation.LIBRARY) is not None:
                value = generation.current(generation.LIBRARY)
                calibre_db.reconnect_db(config, ub.app_DB_path, broadcast=False)
                generation.mark_seen(generation.LIBRARY, value)
                log.info("Library reconnected in another worker; reconnected here too")
            # a community metadata provider installed or removed in another worker
            search_metadata = sys.modules.get("cps.search_metadata")
            if search_metadata is not None:
                search_metadata.refresh_if_changed()
            now = time.monotonic()
            # Before every request that can change something: written to the old file, an edit
            # is lost, and the folder it renamed is one the new metadata.db doesn't know.
            if request.method not in ("GET", "HEAD", "OPTIONS") or now - _library_file_check[0] >= 2:
                _library_file_check[0] = now
                if calibre_db.library_file_replaced():
                    # Each worker sees the new file itself, so no broadcast.
                    log.info("metadata.db was replaced on disk; reconnecting")
                    calibre_db.reconnect_db(config, ub.app_DB_path, broadcast=False)
        except Exception as ex:
            log.error("Catching up with another worker failed: %s", ex)

    # Register scheduled tasks
    # Ensure a valid calibre_db session exists before handling each request
    @app.before_request
    def _cwa_ensure_db_session():
        if is_file_request():
            return
        from flask import g, request
        from .cw_login import current_user
        import time

        if config.config_allow_reverse_proxy_header_login:
            """
            Load user from reverse proxy authentication header if configured.
            Sets g.flask_httpauth_user early so that current_user proxy resolves correctly
            for user-specific settings like theme preferences.

            This must run before any blueprint before_request handlers that access current_user.
            """

            from . import usermanagement
            user = usermanagement.load_user_from_reverse_proxy_header(request)
            if user:
                g.flask_httpauth_user = user
            else:
                # Explicitly set to None to indicate we checked but found nothing
                g.flask_httpauth_user = None

        if current_user.is_authenticated:
            try:
                # Verify required tables exist before querying
                from sqlalchemy import inspect
                inspector = inspect(ub.session.bind)
                required_tables = ['magic_shelf', 'hidden_magic_shelf_templates']
                existing_tables = inspector.get_table_names()
                
                missing_tables = [t for t in required_tables if t not in existing_tables]
                if missing_tables:
                    log.error(f"Magic shelf tables missing from database: {missing_tables}. Run migration to create them.")
                    g.magic_shelves_access = []
                    return
                
                # Get hidden items for this user (both system templates and custom shelves)
                hidden_items = ub.session.query(
                    ub.HiddenMagicShelfTemplate.template_key,
                    ub.HiddenMagicShelfTemplate.shelf_id
                ).filter(
                    ub.HiddenMagicShelfTemplate.user_id == current_user.id
                ).all()
                
                hidden_template_keys = {item.template_key for item in hidden_items if item.template_key}
                hidden_shelf_ids = {item.shelf_id for item in hidden_items if item.shelf_id}
                
                # Get user's own shelves + public shelves (will filter hidden ones below)
                g.magic_shelves_access = ub.session.query(ub.MagicShelf).filter(
                    ub.shelves_shown(ub.MagicShelf, current_user)
                ).all()
                
                # Filter out hidden items
                from . import magic_shelf
                filtered_shelves = []
                for shelf in g.magic_shelves_access:
                    # Skip hidden system templates
                    if shelf.is_system and shelf.user_id == current_user.id:
                        # Find template key for this system shelf
                        template_key = None
                        for key, template in magic_shelf.SYSTEM_SHELF_TEMPLATES.items():
                            if template['name'] == shelf.name:
                                template_key = key
                                break
                        
                        # If template_key not found, this is an orphaned/deprecated system shelf
                        if template_key is None:
                            log.warning(f"System shelf '{shelf.name}' (ID: {shelf.id}) doesn't match any current template - may need migration")
                            # Show it anyway - migration should clean it up on next restart
                            filtered_shelves.append(shelf)
                            continue
                        
                        # Skip if hidden
                        if template_key in hidden_template_keys:
                            continue
                    
                    # Skip hidden custom public shelves (not owned by user)
                    if shelf.is_public == 1 and shelf.user_id != current_user.id:
                        if shelf.id in hidden_shelf_ids:
                            continue
                    
                    filtered_shelves.append(shelf)
                
                g.magic_shelves_access = filtered_shelves

                # Magic Shelf Count Caching
                # Counts from before the account became a child's are for other books.
                if 'magic_shelf_counts' not in session or \
                        session.get('magic_shelf_library') != current_user.limited():
                    session['magic_shelf_counts'] = {}
                    session['magic_shelf_library'] = current_user.limited()
                
                counts = session['magic_shelf_counts']
                cache_updated = False
                now = time.time()
                CACHE_DURATION = 300  # 5 minutes
                
                for shelf in g.magic_shelves_access:
                    shelf_id_str = str(shelf.id)
                    cached_data = counts.get(shelf_id_str)
                    
                    if cached_data and (now - cached_data.get('timestamp', 0) < CACHE_DURATION):
                        shelf.book_count = cached_data['count']
                    else:
                        count = magic_shelf.get_book_count_for_magic_shelf(shelf.id)
                        counts[shelf_id_str] = {'count': count, 'timestamp': now}
                        shelf.book_count = count
                        cache_updated = True
                
                if cache_updated:
                    session.modified = True

                try:
                    magic_shelf.sort_magic_shelves_for_user(g.magic_shelves_access, current_user)
                except Exception as e:
                    log.warning(f"Failed to sort magic shelves for user {current_user.id}: {e}")
            except Exception as e:
                log.error(f"Error populating magic shelves for user {current_user.id}: {str(e)}", exc_info=True)
                g.magic_shelves_access = []
        else:
            g.magic_shelves_access = []
        try:
            calibre_db.ensure_session()
        except Exception:
            # Failsafe: let route-level code handle specific DB errors
            pass

    @app.teardown_appcontext
    def shutdown_session(exception=None):
        db.release_request_session()
        if calibre_db.session_factory:
            calibre_db.session_factory.remove()

    from .schedule import start_scheduler_leader
    start_scheduler_leader(log, app)

    return app

