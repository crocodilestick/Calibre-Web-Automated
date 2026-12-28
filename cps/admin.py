# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import re
import json
import string
import requests
from datetime import datetime
from functools import wraps
from urllib.parse import urlparse
import shutil
import subprocess
import tempfile
import fcntl

from flask import Blueprint, flash, redirect, abort, request, g
from .cw_login import current_user
from flask_babel import gettext as _
from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError, OperationalError, InvalidRequestError
from sqlalchemy.sql.expression import func, or_, text

from . import paths as cwa_paths
from . import constants, logger, helper, services, cli_param
from . import db, libraries, calibre_db, ub, web_server, config, gdriveutils, \
    schedule
from .helper import check_email
from .embed_helper import get_calibre_binarypath
from .calibre_cli import get_calibre_cli_context
from .library import restore as library_restore
from .serve import tls_problem
from .library.writer import CalibredbWriter
from .progress_syncing import koreader_statistics
from .tasks.metadata_backup import TaskBackupMetadata
from .gdriveutils import is_gdrive_ready, gdrive_support
from . import spa
from .string_helper import strip_whitespaces

log = logger.create()

feature_support = {
    'ldap': bool(services.ldap),
    'goodreads': bool(services.goodreads_support),
    'kobo': bool(services.kobo),
    'hardcover' : bool(services.hardcover),
    'updater': constants.UPDATER_AVAILABLE,
    'gmail': bool(services.gmail),
    'scheduler': schedule.use_APScheduler,
    'gdrive': gdrive_support
}

try:
    import rarfile  # pylint: disable=unused-import

    feature_support['rar'] = True
except (ImportError, SyntaxError):
    feature_support['rar'] = False

try:
    from . import oauth_bb

    feature_support['oauth'] = True
except ImportError as err:
    log.debug('Cannot import Flask-Dance, login with Oauth will not work: %s', err)
    feature_support['oauth'] = False
    # Create a mock oauth_bb module with empty lists for when OAuth is not available
    class MockOAuth:
        oauthblueprints = []
        oauth_check = {}
    oauth_bb = MockOAuth()

admi = Blueprint('admin', __name__)


def admin_required(f):
    """
    Checks if current_user.role == 1
    """

    @wraps(f)
    def inner(*args, **kwargs):
        if current_user.role_admin():
            return f(*args, **kwargs)
        abort(403)

    return inner


@admi.before_app_request
def before_request():
    # Health checks must report the library's state, never be redirected to the
    # DB setup page with a 200 (#1134).
    if request.endpoint in ('web.health_check', 'web.health_live', 'api_v1.health'):
        return None
    # Safety net: if not configured but metadata.db now exists at default location, auto-set without redirect loop
    if not config.db_configured:
        try:
            default_metadata = '/calibre-library/metadata.db'
            if (not config.config_calibre_dir or not os.path.isfile(os.path.join(config.config_calibre_dir, 'metadata.db'))) \
                    and os.path.isfile(default_metadata):
                config.config_calibre_dir = os.path.dirname(default_metadata)
                log.info('[autoconfig] Late-detected calibre library at %s; updating config and rebuilding db session', config.config_calibre_dir)
                try:
                    config.save()
                except Exception as e:
                    log.error('Failed to save late autoconfig: %s', e)
                # Re-run calibre db setup so subsequent handlers see a configured DB
                from . import db as _db, cli_param as _cli_param
                _db.CalibreDB.update_config(config)
                _db.CalibreDB.setup_db(config.config_calibre_dir, _cli_param.settings_path)
        except Exception as e:
            log.error('Autoconfig safety net error: %s', e)
    # If config says DB is configured but session is unavailable, try to recover and force reconfig on failure
    if config.db_configured:
        try:
            calibre_db.ensure_session()
        except Exception as e:
            log.error("ensure_session failed in before_request: %s", e)
        if calibre_db.session is None:
            log.error("Calibre DB session unavailable; redirecting to DB configuration")
            config.db_configured = False
            flash(_("Calibre database unavailable. Please reconfigure the library path."), category="error")
    #try:
        #if not ub.check_user_session(current_user.id,
        #                             flask_session.get('_id')) and 'opds' not in request.path \
        #  and config.config_session == 1:
        #    logout_user()
    #except AttributeError:
    #    pass    # ? fails on requesting /ajax/emailstat during restart ?
    g.constants = constants
    g.google_site_verification = os.getenv('GOOGLE_SITE_VERIFICATION', '')
    g.allow_registration = config.config_public_reg
    g.allow_anonymous = config.config_anonbrowse
    g.allow_upload = config.config_uploading
    # Theme enforcement: light theme fully deprecated, force caliBlur (dark) in runtime
    try:
        g.current_theme = getattr(current_user, 'theme', config.config_theme)
        if current_user.is_anonymous and not hasattr(current_user, 'theme'):
            g.current_theme = config.config_theme
    except Exception:
        g.current_theme = getattr(config, 'config_theme', 1)
    g.current_theme = 1
    g.config_authors_max = config.config_authors_max
    # Without a library only logging in and the first setup work: the web app (its API answers
    # library_not_configured by itself), OAuth logins and the way back from Google Drive.
    if '/static/' not in request.path and not config.db_configured and \
        request.blueprint not in ('spa', 'api_v1', 'gdrive') and \
        not request.path.startswith('/login') and \
        request.endpoint != 'web.logout':
        return redirect(spa.address('setup'))


def stop_server(restart):
    """Stop (or restart) the server. The database connections stay open: this worker still answers
    requests until it exits."""
    web_server.stop(restart)


# method is available without login and not protected by CSRF to make it easy reachable, is per default switched off
# needed for docker applications, as changes on metadata.db from host are not visible to application
@admi.route("/reconnect", methods=['GET'])
def reconnect():
    if cli_param.reconnect_enable:
        calibre_db.reconnect_db(config, ub.app_DB_path)
        return json.dumps({})
    else:
        log.debug("'/reconnect' was accessed but is not enabled")
        abort(404)


def _read_release(path):
    try:
        with open(path, "r") as f:
            return f.read().strip()
    except Exception:
        return ""


def _source_checkout_version():
    """`git describe` of the checkout CWA runs from, for installs outside the Docker image."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not os.path.exists(os.path.join(root, ".git")):
        return ""
    try:
        out = subprocess.run(["git", "-c", "safe.directory=*", "-C", root, "describe", "--tags", "--always", "--dirty"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return f"{out.stdout.strip()} (source)" if out.returncode == 0 and out.stdout.strip() else ""


def _binary_version(found, pattern):
    """The version number out of converter.get_*_version() output, or that output as is."""
    found = str(found or "")  # converter's "not installed" is a lazy translation string
    match = re.search(pattern, found)
    return match.group(1) if match else found


def cwa_release_version():
    return _read_release("/app/CWA_RELEASE") or _source_checkout_version() or "Unknown"


def cwa_get_package_versions() -> tuple[str, str, str]:
    """CWA, Kepubify and Calibre versions.

    The Docker image writes /app/CWA_RELEASE, /app/KEPUBIFY_RELEASE and /CALIBRE_RELEASE at build
    time. Without them (a source install or the dev demo) ask git and the binaries themselves.
    """
    from . import converter
    cwa_version = cwa_release_version()
    kepubify_version = (_read_release("/app/KEPUBIFY_RELEASE")
                        or _binary_version(converter.get_kepubify_version(), r"kepubify\s+(v?[\d.]+)"))
    calibre_version = (_read_release("/CALIBRE_RELEASE")
                       or _binary_version(converter.get_calibre_version(), r"calibre\s+([\d.]+)"))
    return cwa_version, kepubify_version, calibre_version


def apply_view_configuration(to_save):
    """Apply the UI configuration form; returns an error message or None when saved."""
    _config_string(to_save, "config_calibre_web_title")
    _config_string(to_save, "config_columns_to_ignore")
    if _config_string(to_save, "config_title_regex"):
        calibre_db.create_functions(config)

    if not check_valid_read_column(to_save.get("config_read_column", "0")):
        log.debug("Invalid Read column")
        return _("Invalid Read Column")
    _config_int(to_save, "config_read_column")

    if not check_valid_subtitle_column(to_save.get("config_subtitle_column", "0")):
        log.debug("Invalid Subtitle column")
        return _("Invalid Subtitle Column")
    _config_int(to_save, "config_subtitle_column")

    if not check_valid_restricted_column(to_save.get("config_restricted_column", "0")):
        log.debug("Invalid Restricted Column")
        return _("Invalid Restricted Column")
    _config_int(to_save, "config_restricted_column")

    _config_int(to_save, "config_theme")
    _config_int(to_save, "config_random_books")
    _config_int(to_save, "config_books_per_page")
    _config_int(to_save, "config_authors_max")
    _config_string(to_save, "config_default_language")
    _config_string(to_save, "config_default_locale")

    config.config_default_role = constants.selected_roles(to_save)
    config.config_default_role &= ~constants.ROLE_ANONYMOUS

    config.config_default_show = sum(int(k[5:]) for k in to_save if k.startswith('show_') and not k.startswith('show_magic_shelf_') and not k.startswith('show_custom_shelf_'))
    if "Show_detail_random" in to_save:
        config.config_default_show |= constants.DETAIL_RANDOM

    config.save()
    log.debug("Calibre-Web Automated configuration updated")
    before_request()
    return None


def domain_pattern(domain):
    """The SQL LIKE pattern a registration domain is stored as ("*" and "?" wildcards). A "%", "_"
    or "\\" the admin typed stands for itself, so it gets a backslash (see check_valid_domain)."""
    return re.sub(r"[\\%_]", r"\\\g<0>", domain).replace('*', '%').replace('?', '_').lower()


def domain_display(pattern):
    """A stored registration domain with the wildcards the admin typed."""
    return re.sub(r"\\(.)|[%_]", lambda m: m[1] or {"%": "*", "_": "?"}[m[0]], pattern)


def ensure_allowed_domain():
    """If no allowed domain is left, allow every domain again (as after deleting the last one)."""
    if not ub.session.query(ub.Registration).filter(ub.Registration.allow == 1).count():
        new_domain = ub.Registration(domain="%.%", allow=1)
        ub.session.add(new_domain)
        ub.session_commit("Last Registering Domain deleted, added *.* as default")


def check_valid_read_column(column):
    if column != "0":
        if not calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.id == column) \
          .filter(and_(db.CustomColumns.datatype == 'bool', db.CustomColumns.mark_for_delete == 0)).all():
            return False
    return True


def check_valid_subtitle_column(column):
    if column != "0":
        if not calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.id == column) \
          .filter(and_(or_(db.CustomColumns.datatype == 'text', db.CustomColumns.datatype == 'comments'), db.CustomColumns.mark_for_delete == 0)).all():
            return False
    return True


def check_valid_restricted_column(column):
    if column != "0":
        if not calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.id == column) \
          .filter(and_(db.CustomColumns.datatype.in_(('text', 'enumeration')), db.CustomColumns.mark_for_delete == 0)).all():
            return False
    return True


def get_drives(current):
    drive_letters = []
    for d in string.ascii_uppercase:
        if os.path.exists('{}:'.format(d)) and current[0].lower() != d.lower():
            drive = "{}:\\".format(d)
            data = {"name": drive, "fullpath": drive, "type": "dir", "size": "", "sort": "_" + drive.lower()}
            drive_letters.append(data)
    return drive_letters


def _config_int(to_save, x, func=int):
    return config.set_from_dictionary(to_save, x, func)


def _config_checkbox(to_save, x):
    return config.set_from_dictionary(to_save, x, lambda y: y == "on", False)


def _config_checkbox_int(to_save, x):
    return config.set_from_dictionary(to_save, x, lambda y: 1 if (y == "on") else 0, 0)


def _config_string(to_save, x):
    return config.set_from_dictionary(to_save, x, lambda y: strip_whitespaces(y) if y else y)


def _configuration_gdrive_helper(to_save):
    gdrive_error = None
    if to_save.get("config_use_google_drive"):
        gdrive_secrets = {}

        if not os.path.isfile(gdriveutils.SETTINGS_YAML):
            config.config_use_google_drive = False

        if gdrive_support:
            gdrive_error = gdriveutils.get_error_text(gdrive_secrets)
        if "config_use_google_drive" in to_save and not config.config_use_google_drive and not gdrive_error:
            with open(gdriveutils.CLIENT_SECRETS, 'r') as settings:
                gdrive_secrets = json.load(settings)['web']
            if not gdrive_secrets:
                return _('client_secrets.json Is Not Configured For Web Application')
            gdriveutils.update_settings(
                gdrive_secrets['client_id'],
                gdrive_secrets['client_secret'],
                gdrive_secrets['redirect_uris'][0]
            )

    # always show Google Drive settings, but in case of error deny support
    new_gdrive_value = (not gdrive_error) and ("config_use_google_drive" in to_save)
    if config.config_use_google_drive and not new_gdrive_value:
        config.config_google_drive_watch_changes_response = {}
    config.config_use_google_drive = new_gdrive_value
    if _config_string(to_save, "config_google_drive_folder"):
        gdriveutils.deleteDatabaseOnChange()
    return gdrive_error


def _configuration_oauth_helper(to_save):
    reboot_required = False

    for element in oauth_bb.oauthblueprints:
        update = {}
        if element["provider_name"] == "generic":
            if to_save["config_generic_oauth_client_id"] != element["oauth_client_id"]:
                reboot_required = True
                update["oauth_client_id"] = to_save["config_generic_oauth_client_id"]
            if to_save["config_generic_oauth_client_secret"] != element["oauth_client_secret"]:
                reboot_required = True
                update["oauth_client_secret"] = to_save["config_generic_oauth_client_secret"]

            # Handle metadata URL (takes precedence over manual configuration)
            metadata_url = to_save.get("config_generic_oauth_metadata_url", "")
            if metadata_url != element.get("metadata_url", ""):
                reboot_required = True
                update["metadata_url"] = metadata_url

                # If metadata URL is provided, try to fetch endpoints
                if metadata_url:
                    try:
                        resp = requests.get(metadata_url, timeout=3, verify=constants.OAUTH_SSL_STRICT)
                        if resp.status_code == 200:
                            data = resp.json()
                            update["oauth_base_url"] = data.get("issuer", "")
                            update["oauth_authorize_url"] = data.get("authorization_endpoint", "")
                            update["oauth_token_url"] = data.get("token_endpoint", "")
                            update["oauth_userinfo_url"] = data.get("userinfo_endpoint", "")
                        else:
                            log.warning(f"Failed to fetch OAuth metadata: HTTP {resp.status_code}")
                    except requests.exceptions.Timeout:
                        log.warning("OAuth metadata fetch timed out - configuration saved but endpoints not auto-discovered")
                    except requests.exceptions.RequestException as ex:
                        log.warning(f"Failed to fetch OAuth metadata: {ex}")
                    except Exception as ex:
                        log.error(f"Unexpected error fetching OAuth metadata: {ex}")

            # Handle manual server URL (fallback or override)
            elif to_save["config_generic_oauth_server_url"] != element["oauth_base_url"]:
                reboot_required = True
                update["oauth_base_url"] = to_save["config_generic_oauth_server_url"]
                try:
                    resp = requests.get(
                        os.path.join(update["oauth_base_url"], ".well-known/openid-configuration"),
                        timeout=3,
                        verify=constants.OAUTH_SSL_STRICT
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        update["oauth_authorize_url"] = data.get("authorization_endpoint", "")
                        update["oauth_token_url"] = data.get("token_endpoint", "")
                        update["oauth_userinfo_url"] = data.get("userinfo_endpoint", "")
                    else:
                        log.warning(f"Failed to fetch OIDC configuration: HTTP {resp.status_code}")
                except requests.exceptions.Timeout:
                    log.warning("OIDC configuration fetch timed out - configuration saved but endpoints not auto-discovered")
                except requests.exceptions.RequestException as ex:
                    log.warning(f"Failed to fetch OIDC configuration: {ex}")
                except Exception as ex:
                    log.error(f"Unexpected error fetching OIDC configuration: {ex}")

            # Handle manual endpoint URLs if metadata URL is not used
            if not metadata_url:
                # Map form field names to database field names
                endpoint_mappings = {
                    "config_generic_oauth_auth_url": "oauth_authorize_url",
                    "config_generic_oauth_token_url": "oauth_token_url",
                    "config_generic_oauth_userinfo_url": "oauth_userinfo_url"
                }

                for form_field, db_field in endpoint_mappings.items():
                    if form_field in to_save and to_save[form_field] != element.get(db_field, ""):
                        reboot_required = True
                        update[db_field] = to_save[form_field]

            # Handle scope
            if to_save.get("config_generic_oauth_scope", "") != element.get("scope", ""):
                reboot_required = True
                update["scope"] = to_save.get("config_generic_oauth_scope", "")

            # Handle username mapper
            if to_save.get("config_generic_oauth_username_mapper", "") != element.get("username_mapper", ""):
                reboot_required = True
                update["username_mapper"] = to_save.get("config_generic_oauth_username_mapper", "")

            # Handle email mapper
            if to_save.get("config_generic_oauth_email_mapper", "") != element.get("email_mapper", ""):
                reboot_required = True
                update["email_mapper"] = to_save.get("config_generic_oauth_email_mapper", "")

            # Handle login button text
            if to_save.get("config_generic_oauth_login_button", "") != element.get("login_button", ""):
                reboot_required = True
                update["login_button"] = to_save.get("config_generic_oauth_login_button", "")

            if to_save["config_generic_oauth_admin_group"] != element["oauth_admin_group"]:
                reboot_required = True
                update["oauth_admin_group"] = to_save["config_generic_oauth_admin_group"]
        else:
            if to_save["config_" + str(element['id']) + "_oauth_client_id"] != element["oauth_client_id"]:
                reboot_required = True
                update["oauth_client_id"] = to_save["config_" + str(element['id']) + "_oauth_client_id"]
            if to_save["config_" + str(element['id']) + "_oauth_client_secret"] != element["oauth_client_secret"]:
                reboot_required = True
                update["oauth_client_secret"] = to_save["config_" + str(element['id']) + "_oauth_client_secret"]

        oauth_client_id = update.get("oauth_client_id", element["oauth_client_id"])
        oauth_client_secret = update.get("oauth_client_secret", element["oauth_client_secret"])
        update["active"] = 1 if oauth_client_id and oauth_client_secret else 0

        ub.session.query(ub.OAuthProvider).filter(ub.OAuthProvider.id == element['id']).update(update)

    return reboot_required, None


def _configuration_logfile_helper(to_save):
    reboot_required = False
    reboot_required |= _config_int(to_save, "config_log_level")
    reboot_required |= _config_string(to_save, "config_logfile")
    if not logger.is_valid_logfile(config.config_logfile):
        return reboot_required, \
               (_('Logfile Location is not Valid, Please Enter Correct Path'))

    reboot_required |= _config_checkbox_int(to_save, "config_access_log")
    reboot_required |= _config_string(to_save, "config_access_logfile")
    if not logger.is_valid_logfile(config.config_access_logfile):
        return reboot_required, \
               (_('Access Logfile Location is not Valid, Please Enter Correct Path'))
    return reboot_required, None


def _configuration_ldap_helper(to_save):
    reboot_required = False
    reboot_required |= _config_int(to_save, "config_ldap_port")
    reboot_required |= _config_int(to_save, "config_ldap_authentication")
    reboot_required |= _config_string(to_save, "config_ldap_dn")
    reboot_required |= _config_string(to_save, "config_ldap_serv_username")
    reboot_required |= _config_string(to_save, "config_ldap_user_object")
    reboot_required |= _config_string(to_save, "config_ldap_group_object_filter")
    reboot_required |= _config_string(to_save, "config_ldap_group_members_field")
    reboot_required |= _config_string(to_save, "config_ldap_member_user_object")
    reboot_required |= _config_checkbox(to_save, "config_ldap_openldap")
    _config_checkbox(to_save, "config_ldap_auto_create_users")
    reboot_required |= _config_int(to_save, "config_ldap_encryption")
    reboot_required |= _config_string(to_save, "config_ldap_cacert_path")
    reboot_required |= _config_string(to_save, "config_ldap_cert_path")
    reboot_required |= _config_string(to_save, "config_ldap_key_path")
    _config_string(to_save, "config_ldap_group_name")

    address = urlparse(to_save.get("config_ldap_provider_url", ""))
    to_save["config_ldap_provider_url"] = (address.hostname or address.path).strip("/")
    reboot_required |= _config_string(to_save, "config_ldap_provider_url")

    if to_save.get("config_ldap_serv_password_e", "") != "":
        reboot_required |= 1
        config.set_from_dictionary(to_save, "config_ldap_serv_password_e")
    config.save()

    if not config.config_ldap_provider_url \
      or not config.config_ldap_port \
      or not config.config_ldap_dn \
      or not config.config_ldap_user_object:
        return reboot_required, (_('Please Enter a LDAP Provider, '
                                                        'Port, DN and User Object Identifier'))

    if config.config_ldap_authentication > constants.LDAP_AUTH_ANONYMOUS:
        if config.config_ldap_authentication > constants.LDAP_AUTH_UNAUTHENTICATE:
            if not config.config_ldap_serv_username or not bool(config.config_ldap_serv_password_e):
                return reboot_required, (_('Please Enter a LDAP Service Account and Password'))
        else:
            if not config.config_ldap_serv_username:
                return reboot_required, (_('Please Enter a LDAP Service Account'))

    if config.config_ldap_group_object_filter:
        if config.config_ldap_group_object_filter.count("%s") != 1:
            return reboot_required, \
                   (_('LDAP Group Object Filter Needs to Have One "%s" Format Identifier'))
        if config.config_ldap_group_object_filter.count("(") != config.config_ldap_group_object_filter.count(")"):
            return reboot_required, (_('LDAP Group Object Filter Has Unmatched Parenthesis'))

    if config.config_ldap_user_object.count("%s") != 1:
        return reboot_required, \
               (_('LDAP User Object Filter needs to Have One "%s" Format Identifier'))
    if config.config_ldap_user_object.count("(") != config.config_ldap_user_object.count(")"):
        return reboot_required, (_('LDAP User Object Filter Has Unmatched Parenthesis'))

    if to_save.get("ldap_import_user_filter") == '0':
        config.config_ldap_member_user_object = ""
    else:
        if config.config_ldap_member_user_object.count("%s") != 1:
            return reboot_required, \
                   (_('LDAP Member User Filter needs to Have One "%s" Format Identifier'))
        if config.config_ldap_member_user_object.count("(") != config.config_ldap_member_user_object.count(")"):
            return reboot_required, (_('LDAP Member User Filter Has Unmatched Parenthesis'))

    if config.config_ldap_cacert_path or config.config_ldap_cert_path or config.config_ldap_key_path:
        if not (os.path.isfile(config.config_ldap_cacert_path) and
                os.path.isfile(config.config_ldap_cert_path) and
                os.path.isfile(config.config_ldap_key_path)):
            return reboot_required, \
                   (_('LDAP CACertificate, Certificate or Key Location is not Valid, '
                                           'Please Enter Correct Path'))
    return reboot_required, None


def apply_smtp_settings(to_save):
    """The SMTP part of the mail settings form; the password only changes when one is sent."""
    _config_int(to_save, "mail_port")
    _config_int(to_save, "mail_use_ssl")
    if to_save.get("mail_password_e", ""):
        _config_string(to_save, "mail_password_e")
    _config_int(to_save, "mail_size", lambda y: int(y) * 1024 * 1024)
    config.mail_server = strip_whitespaces(to_save.get('mail_server', ""))
    config.mail_from = strip_whitespaces(to_save.get('mail_from', ""))
    config.mail_login = strip_whitespaces(to_save.get('mail_login', ""))


def apply_scheduled_tasks_configuration(to_save):
    """Apply the scheduled tasks form; on success save and re-register the tasks.

    Returns the list of error messages (empty on success).
    """
    errors = []
    if 0 <= int(to_save.get("schedule_start_time")) <= 23:
        _config_int(to_save, "schedule_start_time")
    else:
        errors.append(_("Invalid start time for task specified"))
    if 0 < int(to_save.get("schedule_duration")) <= 60:
        _config_int(to_save, "schedule_duration")
    else:
        errors.append(_("Invalid duration for task specified"))
    _config_checkbox(to_save, "schedule_generate_book_covers")
    _config_checkbox(to_save, "schedule_metadata_backup")
    _config_checkbox(to_save, "schedule_reconnect")

    if not errors:
        try:
            config.save()

            # Cancel any running tasks
            schedule.end_scheduled_tasks()

            # Re-register tasks with new settings
            schedule.register_scheduled_tasks(config.schedule_reconnect)
        except IntegrityError:
            ub.session.rollback()
            log.error("An unknown error occurred while saving scheduled tasks settings")
            errors.append(_("Oops! An unknown error occurred. Please try again later."))
        except OperationalError:
            ub.session.rollback()
            log.error("Settings DB is not Writeable")
            errors.append(_("Settings DB is not Writeable"))
    return errors


def ldap_import_create_user(user, user_data):
    user_login_field = extract_dynamic_field_from_filter(user, config.config_ldap_user_object)

    try:
        username = user_data[user_login_field][0].decode('utf-8')
    except KeyError as ex:
        log.error("Failed to extract LDAP user: %s - %s", user, ex)
        message = _(u'Failed to extract at least One LDAP User')
        return 0, message

    # check for duplicate username
    if ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).first():
        # if ub.session.query(ub.User).filter(ub.User.name == username).first():
        log.warning("LDAP User  %s Already in Database", user_data)
        return 0, None

    ereader_mail = ''
    if 'mail' in user_data:
        useremail = user_data['mail'][0].decode('utf-8')
        if len(user_data['mail']) > 1:
            ereader_mail = user_data['mail'][1].decode('utf-8')

    else:
        log.debug('No Mail Field Found in LDAP Response')
        useremail = username + '@email.com'

    try:
        # check for duplicate email
        useremail = check_email(useremail)
    except Exception as ex:
        log.warning("LDAP Email Error: {}, {}".format(user_data, ex))
        return 0, None
    content = ub.User()
    content.name = username
    content.password = ''  # dummy password which will be replaced by ldap one
    content.email = useremail
    content.kindle_mail = ereader_mail
    content.default_language = config.config_default_language
    content.locale = config.config_default_locale
    content.role = config.config_default_role
    content.sidebar_view = config.config_default_show
    content.allowed_tags = config.config_allowed_tags
    content.denied_tags = config.config_denied_tags
    content.allowed_column_value = config.config_allowed_column_value
    content.denied_column_value = config.config_denied_column_value
    ub.session.add(content)
    try:
        ub.session.commit()
        return 1, None  # increase no of users
    except Exception as ex:
        log.warning("Failed to create LDAP user: %s - %s", user, ex)
        ub.session.rollback()
        message = _(u'Failed to Create at Least One LDAP User')
        return 0, message


def run_ldap_import():
    """Import the members of the configured LDAP group as users.

    Returns {"error": message or None (nothing could be imported), "imported": count,
    "skipped": users already present, "failures": [{"user", "message", "shown"}]};
    "shown" marks the messages the classic page reports (it shows the last one).
    """
    result = {"error": None, "imported": 0, "skipped": 0, "failures": []}
    try:
        new_users = services.ldap.get_group_members(config.config_ldap_group_name)
    except (services.ldap.LDAPException, TypeError, AttributeError, KeyError) as e:
        log.error_or_exception(e)
        result["error"] = _(u'Error: %(ldaperror)s', ldaperror=e)
        return result
    if not new_users:
        log.debug('LDAP empty response')
        result["error"] = _(u'Error: No user returned in response of LDAP server')
        return result

    for username in new_users:
        if isinstance(username, bytes):
            user = username.decode('utf-8')
        else:
            user = username
        if '=' in user:
            # if member object field is empty take user object as filter
            if config.config_ldap_member_user_object:
                query_filter = config.config_ldap_member_user_object
            else:
                query_filter = config.config_ldap_user_object
            try:
                user_identifier = extract_user_identifier(user, query_filter)
            except Exception as ex:
                log.warning(ex)
                result["failures"].append({"user": user, "message": str(ex), "shown": False})
                continue
        else:
            user_identifier = user
            query_filter = None
        try:
            user_data = services.ldap.get_object_details(user=user_identifier, query_filter=query_filter)
        except AttributeError as ex:
            log.error_or_exception(ex)
            result["failures"].append({"user": user, "message": str(ex), "shown": False})
            continue
        if user_data:
            user_count, message = ldap_import_create_user(user, user_data)
            if message:
                result["failures"].append({"user": user, "message": message, "shown": True})
            elif user_count:
                result["imported"] += user_count
            else:
                result["skipped"] += 1
        else:
            log.warning("LDAP User: %s Not Found", user)
            result["failures"].append({"user": user, "shown": True,
                                       "message": _(u'At Least One LDAP User Not Found in Database')})
    return result


def _db_simulate_change(param):
    to_save = dict()
    incoming = param.get('config_calibre_dir', config.config_calibre_dir or '')
    incoming = strip_whitespaces(re.sub(r'[\\/]metadata\.db$', '', incoming, flags=re.IGNORECASE))
    # Fallback: if nothing provided and default metadata exists, assume /calibre-library
    if not incoming and os.path.isfile('/calibre-library/metadata.db'):
        incoming = '/calibre-library'
    to_save['config_calibre_dir'] = incoming
    db_valid, db_change = calibre_db.check_valid_db(to_save["config_calibre_dir"],
                                                    ub.app_DB_path,
                                                    config.config_calibre_uuid)
    db_change = bool(db_change and config.config_calibre_dir)
    return db_change, db_valid


def apply_db_configuration(to_save):
    """Validate and apply the library (database) configuration form.

    Returns (error message or None, gdrive error, warning or None); the caller reports
    the error and reloads the configuration.
    """
    db_change = False
    form = dict(to_save)
    gdrive_error = None
    warning = None

    incoming = to_save.get('config_calibre_dir')
    if incoming is None:
        log.warning("DB config update missing config_calibre_dir; using current config value")
        incoming = config.config_calibre_dir or ''
    incoming = re.sub(r'[\\/]metadata\.db$', '', incoming, flags=re.IGNORECASE)
    if not incoming and os.path.isfile('/calibre-library/metadata.db'):
        incoming = '/calibre-library'
    to_save['config_calibre_dir'] = incoming
    db_valid = False
    try:
        db_change, db_valid = _db_simulate_change(form)

        # gdrive_error drive setup
        gdrive_error = _configuration_gdrive_helper(to_save)
    except (OperationalError, InvalidRequestError) as e:
        ub.session.rollback()
        log.error_or_exception("Settings Database error: {}".format(e))
        return _("Oops! Database Error: %(error)s.", error=e.orig), gdrive_error, None
    try:
        metadata_db = os.path.join(to_save.get('config_calibre_dir', ''), "metadata.db")
        if config.config_use_google_drive and is_gdrive_ready() and not os.path.exists(metadata_db):
            gdriveutils.downloadFile(None, "metadata.db", metadata_db)
            db_change = True
    except Exception as ex:
        return '{}'.format(ex), gdrive_error, None
    config.config_calibre_split = to_save.get('config_calibre_split', 0) == "on"
    if config.config_calibre_split:
        split_dir = to_save.get("config_calibre_split_dir") or ""
        if not split_dir or not os.path.exists(split_dir):
            return _("Books path not valid"), gdrive_error, None
        else:
            _config_string(to_save, "config_calibre_split_dir")

    if db_change or not db_valid or not config.db_configured \
      or config.config_calibre_dir != to_save["config_calibre_dir"]:
        if not os.path.exists(metadata_db) or not to_save['config_calibre_dir']:
            return _('DB Location is not Valid, Please Enter Correct Path'), gdrive_error, None
        else:
            calibre_db.setup_db(to_save['config_calibre_dir'], ub.app_DB_path)
        config.store_calibre_uuid(calibre_db, db.Library_Id)
        # if db changed -> delete shelfs, delete download books, delete read books, kobo sync...
        if db_change:
            log.info("Calibre Database changed, all Calibre-Web Automated info related to old Database gets deleted")
            ub.session.query(ub.Downloads).delete()
            ub.session.query(ub.ArchivedBook).delete()
            ub.session.query(ub.ReadBook).delete()
            ub.session.query(ub.BookShelf).delete()
            ub.session.query(ub.Bookmark).delete()
            ub.session.query(ub.KoboReadingState).delete()
            ub.session.query(ub.KoboBookmark).delete()
            ub.session.query(ub.KoboStatistics).delete()
            ub.session.query(ub.KoboSyncedBooks).delete()
            ub.session.query(ub.KoboSentBook).delete()
            ub.session.query(ub.KoboHadBook).delete()
            helper.delete_thumbnail_cache()
            ub.session_commit()
            # deleted visibilities based on custom column and tags
            config.config_restricted_column = 0
            config.config_denied_tags = ""
            config.config_allowed_tags = ""
            config.config_columns_to_ignore = ""
            config.config_denied_column_value = ""
            config.config_allowed_column_value = ""
            config.config_read_column = 0
        _config_string(to_save, "config_calibre_dir")
        calibre_db.update_config(config)
        if not os.access(os.path.join(config.config_calibre_dir, "metadata.db"), os.W_OK):
            warning = _("DB is not Writeable")
    calibre_db.update_config(config)
    config.save()
    return None, gdrive_error, warning


def _cloudflare_access_error(to_save):
    """Check the submitted Cloudflare Access fields. Return an error message, or None.

    This only reads. A refused save does not roll back values already set on config
    (load() finds nothing to copy back once the settings row has been committed), so
    the fields are validated here before _config_string applies them.
    """
    team = strip_whitespaces(to_save.get("config_reverse_proxy_access_team_domain",
                                         config.config_reverse_proxy_access_team_domain) or "")
    aud = strip_whitespaces(to_save.get("config_reverse_proxy_access_aud",
                                        config.config_reverse_proxy_access_aud) or "")
    if bool(team) != bool(aud):
        return _('Cloudflare Access verification needs both a team domain and an AUD tag')
    # A wrong team domain would refuse every header login, so check it can serve
    # signing keys before saving. Only when it changed, so other saves don't call out.
    if team and team != (config.config_reverse_proxy_access_team_domain or ""):
        from . import cloudflare_access
        problem = cloudflare_access.team_domain_problem(team)
        if problem:
            return _('Could not get signing keys from that Cloudflare Access team domain: %(error)s', error=problem)
    return None


def apply_basic_configuration(to_save):
    """Apply the basic configuration form.

    Returns (error message or None, restart required, warning text); on success the
    settings are saved and, when a restart is required, the server restart is triggered.
    """
    reboot_required = False
    try:
        reboot_required |= _config_string(to_save, "config_trustedhosts")
        reboot_required |= _config_string(to_save, "config_keyfile")
        if config.config_keyfile and not os.path.isfile(config.config_keyfile):
            return _('Keyfile Location is not Valid, Please Enter Correct Path'), False, None

        reboot_required |= _config_string(to_save, "config_certfile")
        if config.config_certfile and not os.path.isfile(config.config_certfile):
            return _('Certfile Location is not Valid, Please Enter Correct Path'), False, None
        if config.config_certfile and config.config_keyfile:
            problem = tls_problem(config.config_certfile, config.config_keyfile)
            if problem:
                return _("This certificate and key can't be used: %(error)s", error=problem), False, None

        _config_checkbox_int(to_save, "config_uploading")
        _config_checkbox_int(to_save, "config_unicode_filename")
        _config_checkbox_int(to_save, "config_embed_metadata")
        # Reboot on config_anonbrowse with enabled ldap, as decoraters are changed in this case
        reboot_required |= (_config_checkbox_int(to_save, "config_anonbrowse")
                            and config.config_login_type == constants.LOGIN_LDAP)
        _config_checkbox_int(to_save, "config_public_reg")
        _config_checkbox_int(to_save, "config_register_email")
        reboot_required |= _config_checkbox_int(to_save, "config_kobo_sync")
        if not to_save.get("config_external_port", "").strip():
            config.config_external_port = None
        else:
            _config_int(to_save, "config_external_port")
        _config_checkbox_int(to_save, "config_kobo_proxy")
        _config_int(to_save, "config_kobo_pages_cc")
        _config_int(to_save, "config_kobo_words_cc")
        _config_checkbox_int(to_save, "config_hardcover_sync")
        _config_int(to_save, "config_kobo_subtitle_cc")
        _config_string(to_save, "config_kobo_subtitle_prefix")
        _config_string(to_save, "config_kobo_subtitle_suffix")

        if "config_upload_formats" in to_save:
            to_save["config_upload_formats"] = ','.join(
                helper.uniq([x.strip().lower() for x in to_save["config_upload_formats"].split(',')]))
            _config_string(to_save, "config_upload_formats")

        _config_string(to_save, "config_calibre")
        # calibre, kepubify and unar/unrar are detected, not configured (cps/paths.py)

        reboot_required |= _config_int(to_save, "config_login_type")

        # LDAP configurator
        if config.config_login_type == constants.LOGIN_LDAP:
            reboot, message = _configuration_ldap_helper(to_save)
            if message:
                return message, False, None
            reboot_required |= reboot

        # Remote login configuration
        _config_checkbox(to_save, "config_remote_login")
        if not config.config_remote_login:
            ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.token_type == 0).delete()

        # Goodreads configuration
        _config_checkbox(to_save, "config_use_goodreads")
        _config_string(to_save, "config_goodreads_api_key")
        if services.goodreads_support:
            services.goodreads_support.connect(config.config_goodreads_api_key,
                                               config.config_use_goodreads)

        # Hardcover configuration
        _config_checkbox(to_save, "config_hardcover_sync")
        _config_checkbox(to_save, "config_hardcover_annotations_sync")
        _config_string(to_save, "config_hardcover_token")

        _config_int(to_save, "config_updatechannel")

        # Reverse proxy login configuration
        _config_checkbox(to_save, "config_allow_reverse_proxy_header_login")
        _config_string(to_save, "config_reverse_proxy_login_header_name")
        _config_checkbox(to_save, "config_reverse_proxy_auto_create_users")

        # Validate the Cloudflare Access fields before applying them, see _cloudflare_access_error()
        access_error = _cloudflare_access_error(to_save)
        if access_error:
            return access_error, False, None
        _config_string(to_save, "config_reverse_proxy_access_team_domain")
        _config_string(to_save, "config_reverse_proxy_access_aud")

        # Validate reverse proxy configuration
        if config.config_reverse_proxy_auto_create_users and not config.config_allow_reverse_proxy_header_login:
            return _('Auto-create users cannot be enabled without enabling reverse proxy authentication'), False, None

        if config.config_reverse_proxy_auto_create_users and not config.config_reverse_proxy_login_header_name:
            return _('Auto-create users requires a valid reverse proxy header name'), False, None

        # OAuth configuration
        oauth_redirect_host_changed = False
        if "config_oauth_redirect_host" in to_save:
            old_host = getattr(config, 'config_oauth_redirect_host', '')
            new_host = to_save["config_oauth_redirect_host"].strip()

            # Validate OAuth redirect host format if provided
            if new_host:
                try:
                    # Add https:// if no scheme is provided
                    if not new_host.startswith(('http://', 'https://')):
                        new_host = f"https://{new_host}"
                        to_save["config_oauth_redirect_host"] = new_host

                    # Parse the URL to validate it
                    parsed = urlparse(new_host)
                    if not parsed.netloc:
                        return _('Invalid OAuth Redirect Host format. Please include the full URL with protocol (e.g., https://your-domain.com)'), False, None

                    # Warn if URL contains a path (could cause redirect URI issues)
                    if parsed.path and parsed.path != '/':
                        return _('OAuth Redirect Host should not include a path. Use only the base URL (e.g., https://your-domain.com)'), False, None

                except Exception:
                    return _('Invalid OAuth Redirect Host format. Please include the full URL with protocol (e.g., https://your-domain.com)'), False, None

            if old_host != new_host:
                oauth_redirect_host_changed = True

        _config_string(to_save, "config_oauth_redirect_host")

        if config.config_login_type == constants.LOGIN_OAUTH:
            reboot, message = _configuration_oauth_helper(to_save)
            if message:
                return message, False, None
            reboot_required |= reboot or oauth_redirect_host_changed

        # logfile configuration
        reboot, message = _configuration_logfile_helper(to_save)
        if message:
            return message, False, None
        reboot_required |= reboot

        # security configuration
        _config_checkbox(to_save, "config_disable_standard_login")
        _config_checkbox(to_save, "config_enable_oauth_group_admin_management")
        _config_checkbox(to_save, "config_check_extensions")
        _config_checkbox(to_save, "config_password_policy")
        _config_checkbox(to_save, "config_password_number")
        _config_checkbox(to_save, "config_password_lower")
        _config_checkbox(to_save, "config_password_upper")
        _config_checkbox(to_save, "config_password_character")
        _config_checkbox(to_save, "config_password_special")
        if 0 < int(to_save.get("config_password_min_length", "0")) < 41:
            _config_int(to_save, "config_password_min_length")
        else:
            return _('Password length has to be between 1 and 40'), False, None
        reboot_required |= _config_int(to_save, "config_session")
        reboot_required |= _config_checkbox(to_save, "config_ratelimiter")
        reboot_required |= _config_string(to_save, "config_limiter_uri")
        reboot_required |= _config_string(to_save, "config_limiter_options")

    except (OperationalError, InvalidRequestError) as e:
        ub.session.rollback()
        log.error_or_exception("Settings Database error: {}".format(e))
        return _("Oops! Database Error: %(error)s.", error=e.orig), False, None

    config.save()
    if reboot_required:
        web_server.stop(True)

    return None, reboot_required, None


def _forget_requests(user):
    """Requests and followed web stories live in cwa.db: drop a deleted account's requests, or CWA
    would go on looking for its books, and give its stories to the administrator who deleted it."""
    try:
        import cwa_external_downloads
        import cwa_series_news
        import cwa_web_stories
        from cwa_db import CWA_DB
        cwa_external_downloads.forget_user(user.id)
        cwa_series_news.forget_user(user.id)
        cwa_web_stories.hand_over(user.id, current_user.id, current_user.name)
        CWA_DB().forget_user(user.id)
    except Exception as ex:  # noqa: BLE001 - the account is gone either way
        log.error("Could not tidy up the requests of deleted user {}: {}".format(user.id, ex))


def _delete_user(content):
    if ub.session.query(ub.User).filter(ub.User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN,
                                        ub.User.id != content.id).count():
        if content.name != "Guest":
            libraries.forget_user(content, heir_id=current_user.id)
            # Delete all books in shelfs belonging to user, all shelfs of user, downloadstat of user, read status
            # and user itself
            ub.session.query(ub.ReadBook).filter(content.id == ub.ReadBook.user_id).delete()
            ub.session.query(ub.Downloads).filter(content.id == ub.Downloads.user_id).delete()
            for us in ub.session.query(ub.Shelf).filter(content.id == ub.Shelf.user_id):
                ub.session.query(ub.BookShelf).filter(us.id == ub.BookShelf.shelf).delete()
            ub.session.query(ub.Shelf).filter(content.id == ub.Shelf.user_id).delete()
            magic = [i for (i,) in ub.session.query(ub.MagicShelf.id).filter(ub.MagicShelf.user_id == content.id)]
            # Other people's settings for this user's magic shelves
            for table in (ub.MagicShelfCache, ub.OpdsMagicShelfExposure, ub.HiddenMagicShelfTemplate):
                ub.session.query(table).filter(table.shelf_id.in_(magic)).delete(synchronize_session=False)
            ub.session.query(ub.Bookmark).filter(content.id == ub.Bookmark.user_id).delete()
            ub.session.query(ub.User).filter(ub.User.id == content.id).delete()
            ub.session.query(ub.ArchivedBook).filter(ub.ArchivedBook.user_id == content.id).delete()
            ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.user_id == content.id).delete()
            ub.session.query(ub.User_Sessions).filter(ub.User_Sessions.user_id == content.id).delete()
            ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.user_id == content.id).delete()
            ub.session.query(ub.KoboSentBook).filter(ub.KoboSentBook.user_id == content.id).delete()
            ub.session.query(ub.KoboWithheldBook).filter(ub.KoboWithheldBook.user_id == content.id).delete()
            ub.session.query(ub.KoboHadBook).filter(ub.KoboHadBook.user_id == content.id).delete()
            # delete KoboReadingState and all it's children
            kobo_entries = ub.session.query(ub.KoboReadingState).filter(ub.KoboReadingState.user_id == content.id).all()
            for kobo_entry in kobo_entries:
                ub.session.delete(kobo_entry)
            # KOReader sync rows declare ON DELETE CASCADE, but app.db connections run
            # with foreign keys off, so remove them by hand (#1523).
            existing = {row[0] for row in ub.session.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'table'"))}
            for table in ("kosync_progress", "kosync_app_password", "koreader_note", "reader_annotation",
                          "kobo_unknown_annotation",
                          "sync_pairing", "kobo_annotation_sync", "magic_shelf", "magic_shelf_cache",
                          "opds_shelf_exposure", "opds_magic_shelf_exposure", "hidden_magic_shelf_templates",
                          "dismissed_duplicate_groups", "shelf_archive", "flask_dance_oauth", "reader_review",
                          "reading_session"):
                if table in existing:  # some are absent until KOReader sync is first enabled
                    ub.session.execute(text("DELETE FROM {} WHERE user_id = :uid".format(table)),
                                       {"uid": content.id})
            ub.session_commit()
            _forget_requests(content)
            koreader_statistics.forget_user(content.id)
            log.info("User {} deleted".format(content.name))
            return _("User '%(nick)s' deleted", nick=content.name)
        else:
            # log.warning(_("Can't delete Guest User"))
            raise Exception(_("Can't delete Guest User"))
    else:
        # log.warning("No admin user remaining, can't delete user")
        raise Exception(_("No admin user remaining, can't delete user"))


def extract_user_data_from_field(user, field):
    match = re.search(field + r"=(.*?)($|(?<!\\),)", user, re.IGNORECASE | re.UNICODE)
    if match:
        return match.group(1)
    else:
        raise Exception("Could Not Parse LDAP User: {}".format(user))


def extract_dynamic_field_from_filter(user, filtr):
    match = re.search(r"([a-zA-Z0-9-]+)=%s", filtr, re.IGNORECASE | re.UNICODE)
    if match:
        return match.group(1)
    else:
        raise Exception("Could Not Parse LDAP Userfield: {}", user)


def extract_user_identifier(user, filtr):
    dynamic_field = extract_dynamic_field_from_filter(user, filtr)
    return extract_user_data_from_field(user, dynamic_field)


# --- Last Resort Calibre DB Restore ---
def restore_calibre_db():
    """Restore Calibre metadata.db and clean app.db book-linked tables (last resort recovery).

    Returns (whether it worked, the message for the admin)."""
    lock_path = "/tmp/restore_calibre_db.lock"
    service_lock_handles = []
    try:
        if os.path.exists(lock_path):
            return False, _("Restore already in progress.")

        if not config.config_calibre_dir:
            return False, _("Restore failed: Calibre library path is not configured.")

        metadata_path = os.path.join(config.config_calibre_dir, "metadata.db")
        if not os.path.exists(metadata_path):
            return False, _("Restore failed: metadata.db not found at %(path)s", path=metadata_path)

        app_db_path = ub.app_DB_path or cli_param.settings_path or "/config/app.db"
        if not os.path.exists(app_db_path):
            return False, _("Restore failed: app.db not found at %(path)s", path=app_db_path)

        # Create lock file
        with open(lock_path, "w", encoding="utf-8") as lock_file:
            lock_file.write(str(os.getpid()))

        # 1. Backup both DBs
        backup_dir = cwa_paths.config_path("backup", f"restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
        os.makedirs(backup_dir, exist_ok=True)
        library_restore.back_up_database(metadata_path, os.path.join(backup_dir, "metadata.db.bak"))
        library_restore.back_up_database(app_db_path, os.path.join(backup_dir, "app.db.bak"))

        log_path = os.path.join(backup_dir, "restore.log")
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write(f"Restore started at {datetime.now().isoformat()}\n")

        # Pause background services and close active sessions to reduce lock contention
        try:
            ingest_lock_path = os.path.join(tempfile.gettempdir(), "ingest_processor.lock")
            ingest_lock = open(ingest_lock_path, "w")
            fcntl.flock(ingest_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            ingest_lock.write("restore_calibre_db")
            ingest_lock.flush()
            service_lock_handles.append(ingest_lock)
        except Exception as e:
            log.warning("Failed to lock ingest processor: %s", e)

        try:
            cover_lock_path = os.path.join(tempfile.gettempdir(), "cover_enforcer.lock")
            cover_lock = open(cover_lock_path, "w")
            fcntl.flock(cover_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            cover_lock.write("restore_calibre_db")
            cover_lock.flush()
            service_lock_handles.append(cover_lock)
        except Exception as e:
            log.warning("Failed to lock cover enforcer: %s", e)

        # Books added or edited since the last nightly backup are not in their metadata.opf yet, and
        # books the library came with may have none
        healthy = library_restore.is_healthy(metadata_path)
        if healthy:
            try:
                backup = TaskBackupMetadata()
                backup.flag_books_without_backup()
                backup.backup_metadata()
            except Exception as e:
                log.warning("Could not write the latest metadata.opf files before the restore: %s", e)

        # Close active sessions to reduce lock contention
        try:
            calibre_db.dispose()
        except Exception as e:
            log.warning("Failed to dispose sessions before restore: %s", e)

        calibredb_binary = get_calibre_binarypath("calibredb") or "/app/calibre/calibredb"
        calibre_library_path, calibre_env = get_calibre_cli_context(config)

        def check_library(when):
            """Note what calibre finds in the restore log. Only information, so it can't fail the restore."""
            try:
                result = subprocess.run([calibredb_binary, "check_library", "--with-library", calibre_library_path],
                                        capture_output=True, text=True, timeout=300, env=calibre_env)
                output = (result.stdout or "") + (result.stderr or "")
            except (OSError, subprocess.SubprocessError) as e:
                output = str(e)
            with open(log_path, "a", encoding="utf-8") as log_file:
                log_file.write(f"\n[check_library {when}]\n{output}")

        # 2. Rebuild the database from the metadata.opf files, with nothing else writing to the library
        writer = CalibredbWriter(calibre_library_path, calibredb=calibredb_binary, env=calibre_env, lock_wait=60)
        with writer.exclusive():
            check_library("pre")
            with tempfile.TemporaryDirectory(dir=backup_dir) as scratch:
                rebuilt, output = library_restore.rebuild(get_calibre_binarypath("calibre-debug"),
                                                          calibre_library_path, scratch, calibre_env)
                log.info("Rebuilding metadata.db: %s", output)
                with open(log_path, "a", encoding="utf-8") as log_file:
                    log_file.write(f"\n[restore_database]\n{output}")
                if not rebuilt:
                    return False, _("Restore failed: %(err)s", err=output[-2000:])
                missing = library_restore.left_out(metadata_path, rebuilt, calibre_library_path)
                if missing:
                    with open(log_path, "a", encoding="utf-8") as log_file:
                        log_file.write("\n[book folders without a readable metadata.opf]\n" + "\n".join(missing) + "\n")
                    # A database that still works is worth more than one without these books
                    if healthy or not library_restore.has_books(rebuilt):
                        return False, _("Restore stopped and nothing was changed. Books without a readable metadata.opf "
                                        "file would be lost: %(count)s. They are listed in %(dir)s/restore.log.",
                                        count=len(missing), dir=backup_dir)
                # 3. Put it into the live metadata.db
                replaced = library_restore.replace_contents(rebuilt, metadata_path)
                restart_needed = not replaced or not config.db_configured
            check_library("post")

        # 4. Wipe all book-linked tables in app.db
        from sqlalchemy import text as sql_text
        book_tables = [
            "book_shelf_link", "book_read_link", "bookmark", "archived_book", "kobo_synced_books",
            "kobo_reading_state", "kobo_bookmark", "kobo_statistics", "kobo_annotation_sync",
            "hardcover_book_blacklist", "hardcover_match_queue", "downloads", "magic_shelf_cache"
        ]
        try:
            for table in book_tables:
                ub.session.execute(sql_text(f"DELETE FROM {table}"))
            ub.session.commit()
        except Exception as e:
            log.error("Failed to wipe book-linked tables: %s", e)
            ub.session.rollback()
            return False, _("Restore completed but app.db cleanup failed. See logs for details.")

        # 5. Reconnect CalibreDB to clear stale sessions
        try:
            calibre_db.reconnect_db(config, ub.app_DB_path)
        except Exception as e:
            log.error("Failed to reconnect CalibreDB after restore: %s", e)
        if restart_needed:
            log.info("Restarting to open the restored library")
            web_server.stop(True)

        done = _("Restore complete. Backups and restore log saved to %(dir)s. All book-linked data was reset.", dir=backup_dir)
        if missing:
            done += " " + _("Books left out because they had no readable metadata.opf file: %(count)s. They are listed in "
                            "the restore log.", count=len(missing))
        return True, done
    except Exception as e:
        log.error(f"Restore failed: {e}")
        return False, _("Restore failed: %(err)s", err=str(e))
    finally:
        try:
            if os.path.exists(lock_path):
                os.remove(lock_path)
        except Exception:
            pass
        try:
            for handle in service_lock_handles:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except Exception:
                    pass
                try:
                    handle.close()
                except Exception:
                    pass
        except Exception:
            pass
