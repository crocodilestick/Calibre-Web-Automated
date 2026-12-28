# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Integrations > calibre plugins (admin only).

* GET  /admin/calibre/plugins          installed plugins, zips that don't load, waiting files
                                       (?refresh=1 asks calibre again)
* POST /admin/calibre/plugins          multipart "file"(s): plugin zips, a plugin's .json
                                       settings, or a zipped calibre plugins folder
* POST /admin/calibre/plugins/update   {"name", "enabled"?, "customization"?}
* POST /admin/calibre/plugins/remove   {"name"}
* POST /admin/calibre/plugins/retry    import again what failed for want of a plugin
* GET  /admin/calibre/plugins/catalogue          calibre's list of plugins (?refresh=1 fetches it again)
* POST /admin/calibre/plugins/catalogue/install  {"name"} download one and install or update it

A plugin is Python that runs as CWA. CWA_CALIBRE_PLUGIN_UPLOAD=false turns uploads and downloads off;
plugins copied into the folder by whoever runs the server still work.
"""

import os
import shutil
import tempfile

from flask import jsonify, request

from . import api_v1, api_error
from .admin import _admin_required, _json_body
from .. import logger
from .. import paths as cwa_paths
from ..library import plugin_catalogue
from ..library import plugin_store as cplug

log = logger.create()


def upload_allowed() -> bool:
    return os.environ.get("CWA_CALIBRE_PLUGIN_UPLOAD", "").strip().lower() not in ("0", "false", "no", "off")


def _uploads_off():
    return api_error("upload_off", "Adding plugins from Settings is turned off on this server (CWA_CALIBRE_PLUGIN_UPLOAD)", 403)


def _failed_files():
    """Copies in processed_books/failed that calibre reads only with a plugin."""
    folder = cwa_paths.processed_books_dir("failed")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [os.path.join(folder, n) for n in names
            if os.path.splitext(n)[1].lower().lstrip(".") in cplug.PLUGIN_FORMATS
            and os.path.isfile(os.path.join(folder, n))]


def _payload(data):
    waiting = []
    for path in _failed_files():
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        waiting.append({"file": os.path.basename(path), "readable": cplug.can_read(ext)})
    return {"available": bool(cwa_paths.find_calibre_tool("calibre-debug")), "folder": cplug.plugins_folder(),
            "upload_allowed": upload_allowed(), "problems": data["problems"],
            "notice": data["notice"], "error": data["error"], "waiting": waiting,
            # "feature": what CWA itself does with a plugin made for calibre's window
            "plugins": [dict(p, feature=plugin_catalogue.FEATURES.get(p["name"])) for p in data["plugins"]],
            "updates": plugin_catalogue.updates(data["plugins"]),
            "added": data.get("added") or [], "settings_files": data.get("settings_files") or 0}


def _name():
    name = (_json_body() or {}).get("name")
    return name if isinstance(name, str) and name else None


@api_v1.route("/admin/calibre/plugins")
@_admin_required
def calibre_plugins_list():
    return jsonify(_payload(cplug.inventory(refresh=request.args.get("refresh") in ("1", "true"))))


@api_v1.route("/admin/calibre/plugins", methods=["POST"])
@_admin_required
def calibre_plugins_install():
    if not upload_allowed():
        return _uploads_off()
    files = [f for f in request.files.getlist("file") if f and f.filename]
    if not files:
        return api_error("invalid_request", "Send one or more multipart files named \"file\"", 400)
    with tempfile.TemporaryDirectory(prefix="cwa-plugin-") as work:
        saved = []
        for n, uploaded in enumerate(files):
            path = os.path.join(work, str(n))
            uploaded.save(path)
            saved.append((uploaded.filename, path))
        try:
            data = cplug.install(saved)
        except cplug.PluginError as exc:
            return api_error(exc.code, str(exc), exc.status)
    log.info("Calibre plugins installed: %s", ", ".join(data["added"]) or "none (settings only)")
    return jsonify(_payload(data))


@api_v1.route("/admin/calibre/plugins/update", methods=["POST"])
@_admin_required
def calibre_plugins_update():
    body = _json_body() or {}
    name, enabled, custom = _name(), body.get("enabled"), body.get("customization")
    if name is None or (enabled is None and custom is None) or not isinstance(enabled, (bool, type(None))) \
            or not isinstance(custom, (str, type(None))):
        return api_error("invalid_request", "Send a plugin name with \"enabled\" or \"customization\"", 400)
    try:
        return jsonify(_payload(cplug.update(name, enabled=enabled, customization=custom)))
    except cplug.PluginError as exc:
        return api_error(exc.code, str(exc), exc.status)


@api_v1.route("/admin/calibre/plugins/remove", methods=["POST"])
@_admin_required
def calibre_plugins_remove():
    name = _name()
    if name is None:
        return api_error("invalid_request", "Send a plugin name", 400)
    try:
        data = cplug.remove(name)
    except cplug.PluginError as exc:
        return api_error(exc.code, str(exc), exc.status)
    log.info("Calibre plugin removed: %s", name)
    return jsonify(_payload(data))


@api_v1.route("/admin/calibre/plugins/retry", methods=["POST"])
@_admin_required
def calibre_plugins_retry():
    target = cwa_paths.ingest_dir()
    moved = []
    for path in _failed_files():
        name = os.path.basename(path)
        if not cplug.can_read(os.path.splitext(name)[1]) or os.path.exists(os.path.join(target, name)):
            continue
        partial = os.path.join(target, name + ".uploading")   # ingest leaves these alone
        try:
            shutil.copyfile(path, partial)
            os.replace(partial, os.path.join(target, name))
            os.remove(path)
        except OSError as exc:
            log.error("Could not send %s back to the ingest folder: %s", name, exc)
            return api_error("ingest_unavailable", "The ingest folder is not writable", 503)
        moved.append(name)
    return jsonify(dict(_payload(cplug.inventory()), retried=moved))


@api_v1.route("/admin/calibre/plugins/catalogue")
@_admin_required
def calibre_plugins_catalogue():
    try:
        data = plugin_catalogue.catalogue(refresh=request.args.get("refresh") in ("1", "true"))
    except cplug.PluginError as exc:
        return api_error(exc.code, str(exc), exc.status)
    return jsonify({"plugins": data["plugins"], "fetched": data["fetched"], "error": data["error"]})


@api_v1.route("/admin/calibre/plugins/catalogue/install", methods=["POST"])
@_admin_required
def calibre_plugins_catalogue_install():
    if not upload_allowed():
        return _uploads_off()
    name = _name()
    if name is None:
        return api_error("invalid_request", "Send a plugin name", 400)
    try:
        data = plugin_catalogue.install(name)
    except cplug.PluginError as exc:
        return api_error(exc.code, str(exc), exc.status)
    log.info("Calibre plugin installed from Calibre's list: %s", name)
    return jsonify(_payload(data))
