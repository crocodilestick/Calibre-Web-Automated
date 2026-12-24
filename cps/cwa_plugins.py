# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Admin page for the user Calibre plugins ingest loads (ACSM, DRM removal, ...).

CWA ships no plugins. Installing one runs its code, so every change here needs
the deploy-level opt-in CWA_CALIBRE_PLUGINS=true; listing is always allowed.
"""

import os
import sys
import tempfile

from flask import Blueprint, redirect, flash, url_for, request
from flask_babel import gettext as _

from . import logger
from .usermanagement import login_required_if_no_ano
from .admin import admin_required
from .render_template import render_title_template

# /app/calibre-web-automated/scripts in the image; the repo's scripts/ dir when run from a checkout.
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts'))
import calibre_plugins
from calibre_plugins import PluginError

cwa_calibre_plugins = Blueprint('cwa_calibre_plugins', __name__)

log = logger.create()


def _back():
    return redirect(url_for('cwa_calibre_plugins.show_plugins'))


def _management_disabled():
    if calibre_plugins.plugins_feature_enabled():
        return False
    flash(_("Calibre plugin management is turned off. Set CWA_CALIBRE_PLUGINS=true in the container environment and restart to turn it on."),
          category="warning")
    return True


@cwa_calibre_plugins.route("/cwa-calibre-plugins", methods=["GET"])
@login_required_if_no_ano
@admin_required
def show_plugins():
    try:
        plugins = calibre_plugins.list_user_plugins()
    except PluginError as e:
        flash(str(e), category="error")
        plugins = []
    return render_title_template("cwa_calibre_plugins.html", title=_("Calibre Plugins"),
                                 page="cwa-calibre-plugins", plugins=plugins,
                                 config_dir=calibre_plugins.calibre_config_dir(),
                                 management_enabled=calibre_plugins.plugins_feature_enabled())


@cwa_calibre_plugins.route("/cwa-calibre-plugins/upload", methods=["POST"])
@login_required_if_no_ano
@admin_required
def upload_plugin():
    if _management_disabled():
        return _back()
    # A cheap early refusal when the client declares its size; the copy below
    # enforces the limit either way.
    limit = calibre_plugins.MAX_PLUGIN_ZIP_BYTES
    if (request.content_length or 0) > limit + 1024 * 1024:
        flash(_("Plugin file is too large."), category="error")
        return _back()
    upload = request.files.get("plugin_file")
    if not upload or not (upload.filename or "").lower().endswith(".zip"):
        flash(_("Please choose a Calibre plugin .zip file."), category="error")
        return _back()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            # Fixed name: the client's file name is never used as a path.
            path = os.path.join(tmp, "plugin.zip")
            with open(path, "wb") as out:
                copied = 0
                for chunk in iter(lambda: upload.stream.read(1024 * 1024), b""):
                    copied += len(chunk)
                    if copied > limit:
                        raise PluginError(_("Plugin file is too large."))
                    out.write(chunk)
            name = calibre_plugins.install_plugin_zip(path)
        log.info("Calibre plugin installed: %s", name)
        flash(_("Installed Calibre plugin %(name)s.", name=name), category="success")
    except PluginError as e:
        flash(str(e), category="error")
    return _back()


def _change_plugin(action):
    if _management_disabled():
        return _back()
    name = request.form.get("name", "")
    try:
        if action == "remove":
            calibre_plugins.remove_plugin(name)
            flash(_("Removed Calibre plugin %(name)s.", name=name), category="success")
        else:
            calibre_plugins.set_plugin_enabled(name, action == "enable")
            if action == "enable":
                flash(_("Enabled Calibre plugin %(name)s.", name=name), category="success")
            else:
                flash(_("Disabled Calibre plugin %(name)s.", name=name), category="success")
        log.info("Calibre plugin %s: %s", action, name)
    except PluginError as e:
        flash(str(e), category="error")
    return _back()


@cwa_calibre_plugins.route("/cwa-calibre-plugins/enable", methods=["POST"])
@login_required_if_no_ano
@admin_required
def enable_plugin():
    return _change_plugin("enable")


@cwa_calibre_plugins.route("/cwa-calibre-plugins/disable", methods=["POST"])
@login_required_if_no_ano
@admin_required
def disable_plugin():
    return _change_plugin("disable")


@cwa_calibre_plugins.route("/cwa-calibre-plugins/remove", methods=["POST"])
@login_required_if_no_ano
@admin_required
def remove_plugin():
    return _change_plugin("remove")
