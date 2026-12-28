# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Admin configuration helpers: the server-side path chooser, OIDC discovery / metadata
URL tests, an LDAP connection test and Google Drive status / watch control.

Each mirrors a classic route in cps/admin.py or cps/gdrive.py:

* GET  /admin/pathchooser       admin.pathchooser (/ajax/pathchooser)
* POST /admin/test-oidc         admin.test_oidc (/admin/test_oidc)
* POST /admin/test-metadata     admin.test_metadata (/admin/test_metadata)
* POST /admin/ldap/test         no classic counterpart: binds with the saved service account
                                and runs one user search
* GET  /admin/gdrive            the status the classic database configuration page shows
* PUT  /admin/gdrive            the database page's "Use Google Drive" box and folder choice
* POST /admin/gdrive/watch      gdrive.watch_gdrive (/gdrive/watch/subscribe)
* DELETE /admin/gdrive/watch    gdrive.revoke_watch_gdrive (/gdrive/watch/revoke)

Google's OAuth consent flow itself stays on the classic /gdrive/authenticate route: it is a
browser redirect to Google and back to /gdrive/callback, which the SPA links to.
"""

import json
import operator
import os
import sys
from time import time
from uuid import uuid4

import requests
from flask import jsonify, request, url_for

from . import api_v1, api_error
from .admin import _admin_required, _json_body, _oauth_providers
from .. import config, constants, gdriveutils, logger, services
from .. import admin as classic

log = logger.create()


# ---------------------------------------------------------------------------
# Path chooser
# ---------------------------------------------------------------------------

def _truthy(value):
    return str(value).lower() in ("1", "true", "yes", "on")


def _human_size(size):
    power = 0
    while (size >> 10) > 0.3:
        power += 1
        size >>= 10
    units = ("", "K", "M", "G", "T")
    return str(size) + " " + units[min(power, len(units) - 1)] + "Byte"


@api_v1.route("/admin/pathchooser")
@_admin_required
def admin_pathchooser():
    """Directory listing for the path picker; the logic of admin.pathchooser.

    ?path= a directory or file (a file lists its directory), ?folder=1 lists folders only,
    ?filter= shows only files of exactly that name (e.g. "ebook-convert").
    Names are returned raw (classic HTML-escaped them for its jQuery dialog).
    """
    folder_only = _truthy(request.args.get("folder", "0"))
    file_filter = request.args.get("filter", "")
    path = os.path.normpath(request.args.get("path", "") or "")

    old_file = ""
    if os.path.isfile(path):
        old_file = path
        path = os.path.dirname(path)

    absolute = os.path.isdir(path)
    cwd = os.path.realpath(path) if absolute else os.getcwd()
    cwd = os.path.normpath(os.path.realpath(cwd))
    parent_dir = os.path.dirname(cwd)

    entries = []
    at_root = (os.path.realpath(cwd) == os.path.realpath("/")
               or (sys.platform == "win32" and os.path.realpath(cwd)[1:] == os.path.realpath("/")[1:]))
    if at_root:
        parent_dir = ""
        if sys.platform == "win32":
            entries = classic.get_drives(cwd)

    try:
        names = os.listdir(cwd)
    except OSError as exc:
        names = []
        log.debug("pathchooser: can't list %s: %s", cwd, exc)
        error = "Can't read this directory"
    else:
        error = None

    for name in names:
        full = os.path.join(cwd, name)
        try:
            is_file = os.path.isfile(full)
            entry = {"name": name, "fullpath": full, "sort": full.lower()}
            if is_file:
                if folder_only or (file_filter and file_filter != name):
                    continue
                entry["type"] = "file"
                entry["size"] = _human_size(os.path.getsize(full))
            else:
                if not os.path.isdir(full):
                    continue
                entry["type"] = "dir"
                entry["size"] = ""
        except OSError:
            continue
        entries.append(entry)

    entries.sort(key=operator.itemgetter("type", "sort"))
    for entry in entries:
        entry.pop("sort", None)
    return jsonify({"cwd": cwd, "parentdir": parent_dir, "files": entries,
                    "oldfile": old_file, "absolute": absolute, "error": error})


# ---------------------------------------------------------------------------
# OIDC tests
# ---------------------------------------------------------------------------

def _generic_oauth():
    for element in _oauth_providers():
        if element.get("provider_name") == "generic":
            return element
    return {}


def _url_from_body(key, saved_attr):
    data = _json_body() or {}
    url = data.get(key)
    if url is not None and not isinstance(url, str):
        return None
    url = (url or "").strip() or (_generic_oauth().get(saved_attr) or "").strip()
    if url and not url.startswith("http"):
        url = "https://" + url
    return url


def _fetch_json(url):
    """(json, None) or (None, (code, message, http_status))."""
    try:
        response = requests.get(url, timeout=5, verify=constants.OAUTH_SSL_STRICT)
        response.raise_for_status()
        return response.json(), None
    except requests.exceptions.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        if status == 404:
            return None, ("not_found", "Endpoint not found (404). Check that the URL is correct.", status)
        return None, ("http_error", "Server returned status code {}".format(status), status)
    except requests.exceptions.Timeout:
        return None, ("timeout", "Request timed out. The server may be slow or unreachable.", None)
    except requests.exceptions.ConnectionError:
        return None, ("connection_error", "Could not connect to server. Check the URL and network connectivity.",
                      None)
    except ValueError:
        return None, ("invalid_json", "Server returned invalid JSON. This may not be an OIDC endpoint.", None)
    except Exception as exc:  # noqa: BLE001 - reported back to the admin
        log.error("OIDC test request failed: %s", exc)
        return None, ("error", str(exc), None)


def _failure(url, err):
    code, message, status = err
    return jsonify({"ok": False, "url": url, "code": code, "status": status,
                    "message": "Connection failed: " + message if code != "not_found" else message})


OAUTH_ENDPOINTS = ("authorization_endpoint", "token_endpoint", "userinfo_endpoint",
                   "end_session_endpoint", "introspection_endpoint", "revocation_endpoint")


@api_v1.route("/admin/test-oidc", methods=["POST"])
@_admin_required
def admin_test_oidc():
    """admin.test_oidc: fetch <url>/.well-known/openid-configuration.

    Body {"url": ...}; without one, the saved generic OIDC server URL is tested.
    """
    url = _url_from_body("url", "oauth_base_url")
    if url is None:
        return api_error("invalid_value", "url must be a string", 400)
    if not url:
        return api_error("missing_url", "A server URL is required", 400)
    discovery_url = url.rstrip("/") + "/.well-known/openid-configuration"
    data, err = _fetch_json(discovery_url)
    if err:
        return _failure(discovery_url, err)
    if not isinstance(data, dict):
        return _failure(discovery_url, ("invalid_json", "Response is not an OIDC configuration object.", None))
    found = [name.replace("_endpoint", "") for name in OAUTH_ENDPOINTS if data.get(name)]
    message = "Connection successful! OIDC discovery endpoint is accessible."
    if found:
        message += " Found endpoints: " + ", ".join(found[:3]) + "."
    return jsonify({"ok": True, "url": discovery_url, "message": message,
                    "issuer": data.get("issuer"), "endpoints": found})


@api_v1.route("/admin/test-metadata", methods=["POST"])
@_admin_required
def admin_test_metadata():
    """admin.test_metadata: check an OIDC metadata URL carries the required fields.

    Body {"url": ...}; without one, the saved generic OIDC metadata URL is tested.
    """
    url = _url_from_body("url", "metadata_url")
    if url is None:
        return api_error("invalid_value", "url must be a string", 400)
    if not url:
        return api_error("missing_url", "A metadata URL is required", 400)
    data, err = _fetch_json(url)
    if err:
        return _failure(url, err)
    if not isinstance(data, dict):
        return _failure(url, ("invalid_json", "Response is not an OIDC metadata object.", None))
    missing = [f for f in ("issuer", "authorization_endpoint", "token_endpoint") if not data.get(f)]
    found = [name.replace("_endpoint", "") for name in OAUTH_ENDPOINTS if name in data]
    if missing:
        return jsonify({"ok": False, "url": url, "code": "missing_fields", "missing": missing,
                        "endpoints": found,
                        "message": "Metadata is missing required OIDC fields: {}. This may not be a valid "
                                   "OIDC metadata endpoint.".format(", ".join(missing))})
    message = "Metadata URL is valid! Found {} OAuth endpoints.".format(len(found))
    if "userinfo_endpoint" in data:
        message += " User info endpoint is available."
    else:
        message += " Note: User info endpoint not found - this may cause authentication issues."
    return jsonify({"ok": True, "url": url, "message": message, "issuer": data.get("issuer"),
                    "endpoints": found, "userinfo": "userinfo_endpoint" in data})


# ---------------------------------------------------------------------------
# LDAP connection test
# ---------------------------------------------------------------------------

@api_v1.route("/admin/ldap/test", methods=["POST"])
@_admin_required
def admin_ldap_test():
    """Bind with the SAVED LDAP settings and run one sample user search.

    Saved settings only: the LDAP client is configured at start-up / on save, and a
    connection test with unsaved values would need a restart to mean anything.
    """
    if not services.ldap:
        return api_error("ldap_unavailable", "LDAP support (python-ldap) is not installed on this server", 409)
    if config.config_login_type != constants.LOGIN_LDAP:
        return api_error("ldap_not_enabled", "Save LDAP as the login type before testing the connection", 409)
    try:
        from flask_simpleldap import ldap as py_ldap
    except ImportError:  # pragma: no cover - services.ldap imports it
        return api_error("ldap_unavailable", "LDAP support is not installed on this server", 409)

    server = "{}:{}".format(config.config_ldap_provider_url, config.config_ldap_port)
    try:
        conn = services.ldap.bind()
    except Exception as exc:  # noqa: BLE001 - LDAPException and friends
        message = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
        return jsonify({"ok": False, "stage": "bind", "server": server,
                        "message": "Bind failed: {}".format(message)})

    user_filter = (config.config_ldap_user_object or "").replace("%s", "*")
    sample, truncated = [], False
    try:
        try:
            result = conn.search_ext_s(config.config_ldap_dn, py_ldap.SCOPE_SUBTREE, user_filter,
                                       attrlist=["dn"], sizelimit=5)
        except py_ldap.SIZELIMIT_EXCEEDED:
            result, truncated = [], True
        sample = [dn for dn, __ in (result or []) if dn][:5]
    except Exception as exc:  # noqa: BLE001
        message = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
        return jsonify({"ok": False, "stage": "search", "server": server, "filter": user_filter,
                        "message": "Bound, but the user search failed: {}".format(message)})
    finally:
        try:
            conn.unbind_s()
        except Exception:  # noqa: BLE001
            pass

    if not sample and not truncated:
        message = "Bound successfully, but the user search ({}) found no users under {}.".format(
            user_filter, config.config_ldap_dn)
    else:
        message = "Bound successfully; the user search found {}{} user(s).".format(
            len(sample), "+" if truncated else "")
    return jsonify({"ok": True, "stage": "search", "server": server, "filter": user_filter,
                    "sample": sample, "truncated": truncated, "message": message})


# ---------------------------------------------------------------------------
# Google Drive
# ---------------------------------------------------------------------------

def _gdrive_payload():
    supported = bool(gdriveutils.gdrive_support)
    enabled = bool(config.config_use_google_drive)
    error = None
    if enabled or supported:
        error = gdriveutils.get_error_text() if enabled else None
    authenticated = gdriveutils.is_gdrive_ready()
    watch = config.config_google_drive_watch_changes_response or {}
    expiration = watch.get("expiration") if isinstance(watch, dict) else None
    try:
        authenticate_url = url_for("gdrive.authenticate_google_drive")
    except Exception:  # noqa: BLE001 - the classic blueprint isn't registered
        authenticate_url = None
    folders = []
    if enabled and authenticated and supported and not error:
        try:  # classic _db_configuration_result: the folders at the root of the Drive
            folders = sorted(f["title"] for f in gdriveutils.listRootFolders())
        except Exception as ex:  # noqa: BLE001 - a Drive outage must not break the page
            log.info("Could not list Google Drive folders: %s", ex)
    return {
        "supported": supported,
        "enabled": enabled,
        "folder": config.config_google_drive_folder or "",
        "folders": folders,
        "error": error,
        "authenticated": bool(authenticated),
        "authenticate_url": authenticate_url,
        "watching": bool(watch),
        "watch_expiration": int(expiration) if expiration and str(expiration).isdigit() else None,
    }


@api_v1.route("/admin/gdrive")
@_admin_required
def admin_gdrive_status():
    return jsonify(_gdrive_payload())


@api_v1.route("/admin/gdrive", methods=["PUT"])
@_admin_required
def admin_gdrive_update():
    """classic admin._configuration_gdrive_helper: {enabled, folder}. Enabling writes
    settings.yaml from client_secrets.json the first time, as the database page does."""
    data = _json_body() or {}
    enabled, folder = data.get("enabled"), data.get("folder")
    if enabled is not None and not isinstance(enabled, bool):
        return api_error("invalid_enabled", "enabled must be a boolean", 400)
    if folder is not None and not isinstance(folder, str):
        return api_error("invalid_folder", "folder must be a string", 400)
    if enabled:
        if not gdriveutils.gdrive_support:
            return api_error("gdrive_unavailable", "Google Drive support is not installed on this server", 409)
        error = gdriveutils.get_error_text()
        if error:
            return api_error("gdrive_misconfigured", error, 400)
        if not config.config_use_google_drive or not os.path.isfile(gdriveutils.SETTINGS_YAML):
            with open(gdriveutils.CLIENT_SECRETS, "r") as fh:
                secrets = json.load(fh)["web"]
            if not secrets.get("client_id") or not secrets.get("client_secret"):
                return api_error("gdrive_misconfigured", "client_secrets.json has no client id or secret", 400)
            gdriveutils.update_settings(secrets["client_id"], secrets["client_secret"], secrets["redirect_uris"][0])
        config.config_use_google_drive = True
    elif enabled is False:
        if config.config_use_google_drive:
            config.config_google_drive_watch_changes_response = {}
        config.config_use_google_drive = False
    if folder is not None:
        folder = folder.strip()
        if folder != (config.config_google_drive_folder or ""):
            config.config_google_drive_folder = folder
            gdriveutils.deleteDatabaseOnChange()
    config.save()
    return jsonify(_gdrive_payload())


def _gdrive_ready_error():
    if not gdriveutils.gdrive_support:
        return api_error("gdrive_unavailable", "Google Drive support is not installed on this server", 409)
    if not config.config_use_google_drive:
        return api_error("gdrive_not_enabled", "Google Drive is not enabled", 409)
    if not gdriveutils.is_gdrive_ready():
        return api_error("gdrive_not_authenticated", "Authenticate Google Drive first", 409)
    return None


class _NoHttpError(Exception):
    """Stands in for googleapiclient's HttpError when it isn't installed."""


@api_v1.route("/admin/gdrive/watch", methods=["POST"])
@_admin_required
def admin_gdrive_watch():
    """gdrive.watch_gdrive: subscribe to change notifications for metadata.db."""
    err = _gdrive_ready_error()
    if err:
        return err
    if config.config_google_drive_watch_changes_response:
        return jsonify(_gdrive_payload())
    from .. import gdrive as classic_gdrive
    http_error = getattr(classic_gdrive, "HttpError", None) or _NoHttpError
    try:
        with open(gdriveutils.CLIENT_SECRETS, "r") as settings:
            filedata = json.load(settings)
        address = filedata["web"]["redirect_uris"][0].rstrip("/").replace("/gdrive/callback",
                                                                          "/gdrive/watch/callback")
    except (OSError, ValueError, KeyError, IndexError):
        return api_error("gdrive_error", "client_secrets.json is missing or has no redirect URI", 409)
    try:
        result = gdriveutils.watchChange(gdriveutils.Gdrive.Instance().drive, str(uuid4()), "web_hook", address,
                                         classic_gdrive.gdrive_watch_callback_token, int(round(time() * 1000)) + 604800 * 1000)
    except http_error as exc:
        try:
            reason = json.loads(exc.content)["error"]["errors"][0]
        except (ValueError, KeyError, IndexError, TypeError):
            reason = {"reason": "", "message": str(exc)}
        if reason.get("reason") == "push.webhookUrlUnauthorized":
            return api_error("gdrive_error", "Callback domain is not verified, please follow steps to verify "
                                             "domain in google developer console", 502)
        return api_error("gdrive_error", reason.get("message") or "Google Drive refused the request", 502)
    except Exception as exc:  # noqa: BLE001
        log.error("Google Drive watch failed: %s", exc)
        return api_error("gdrive_error", str(exc), 502)
    config.config_google_drive_watch_changes_response = result
    config.save()
    return jsonify(_gdrive_payload())


@api_v1.route("/admin/gdrive/watch", methods=["DELETE"])
@_admin_required
def admin_gdrive_revoke():
    """gdrive.revoke_watch_gdrive: stop the change channel and forget it."""
    last = config.config_google_drive_watch_changes_response
    if last:
        try:
            gdriveutils.stopChannel(gdriveutils.Gdrive.Instance().drive, last["id"], last["resourceId"])
        except Exception:  # noqa: BLE001 - classic ignores HttpError / AttributeError too
            pass
        config.config_google_drive_watch_changes_response = {}
        config.save()
    return jsonify(_gdrive_payload())
