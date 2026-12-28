# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings > Metadata > Community providers (admin only).

* GET  /admin/metadata/community             the community list merged with what's installed
                                             (?refresh=1 skips the 10 minute cache)
* POST /admin/metadata/community/install     {"id": ...} install or update one provider
* POST /admin/metadata/community/remove      {"id": ...} remove one
* GET  /admin/metadata/providers/<id>/settings  the settings a provider declares, with values
* PUT  /admin/metadata/providers/<id>/settings  {key: value} save them (built-in or community)
* POST /admin/metadata/providers/<id>/test      {values?} one real search, with unsaved values

The download is a single small file, so it runs in the request; see
cps/services/community_providers.py for the checks.
"""

import json

from flask import jsonify, request

from . import api_v1, api_error
from .admin import _admin_required, _json_body
from .. import logger
from ..services import community_providers as cp
from ..services import provider_settings

log = logger.create()


def _reload_here():
    from .. import search_metadata
    search_metadata.reload_providers()


def _append_to_hierarchy(provider_id):
    """A newly installed provider joins the bottom of the provider order, so automatic
    fetching (which only walks that order) uses it too."""
    try:
        from .. import paths
        import sys
        scripts = paths.scripts_dir()
        if scripts not in sys.path:
            sys.path.insert(1, scripts)
        from cwa_db import CWA_DB  # type: ignore
        db = CWA_DB()
        settings = db.get_cwa_settings() or {}
        try:
            order = json.loads(settings.get("metadata_provider_hierarchy") or "[]")
        except (TypeError, ValueError):
            order = []
        if not isinstance(order, list):
            order = []
        if provider_id not in order:
            order.append(provider_id)
            db.update_cwa_settings({"metadata_provider_hierarchy": json.dumps(order)})
    except Exception as exc:
        log.warning("Could not add %s to the provider order: %s", provider_id, exc)


def _id_from_body():
    body = _json_body() or {}
    pid = body.get("id")
    return pid if isinstance(pid, str) else None


@api_v1.route("/admin/metadata/community")
@_admin_required
def community_providers_list():
    from .. import search_metadata
    search_metadata.refresh_if_changed(check_folder=True)
    return jsonify(cp.overview(force=request.args.get("refresh") in ("1", "true")))


@api_v1.route("/admin/metadata/community/install", methods=["POST"])
@_admin_required
def community_providers_install():
    pid = _id_from_body()
    try:
        cp.install(pid)
    except cp.ProviderError as exc:
        return api_error(exc.code, str(exc), exc.status)
    _append_to_hierarchy(pid)
    _reload_here()
    return jsonify(cp.overview())


@api_v1.route("/admin/metadata/community/remove", methods=["POST"])
@_admin_required
def community_providers_remove():
    pid = _id_from_body()
    try:
        cp.remove(pid)
    except cp.ProviderError as exc:
        return api_error(exc.code, str(exc), exc.status)
    try:
        provider_settings.forget(pid)
    except OSError as exc:
        log.warning("Could not drop the settings of %s: %s", pid, exc)
    _reload_here()
    return jsonify(cp.overview())


def _provider(provider_id):
    from .. import search_metadata
    search_metadata.refresh_if_changed()
    for provider in search_metadata.cl:
        if provider.__id__ == provider_id:
            return provider
    return None


@api_v1.route("/admin/metadata/providers/<provider_id>/settings", methods=["GET", "PUT"])
@_admin_required
def metadata_provider_settings(provider_id):
    provider = _provider(provider_id)
    if provider is None:
        return api_error("not_found", "No metadata provider with that id", 404)
    if not provider_settings.fields_of(provider):
        return api_error("no_settings", f"{provider.__name__} has no settings", 404)
    if request.method == "GET":
        return jsonify(provider_settings.describe(provider))
    body = _json_body()
    values = (body or {}).get("values")
    try:
        result = provider_settings.save(provider, values)
    except provider_settings.SettingsError as exc:
        return api_error(exc.code, str(exc), 400)
    except OSError as exc:
        log.error("Could not save settings of %s: %s", provider_id, exc)
        return api_error("save_failed", "Couldn't save the settings file", 500)
    return jsonify(result)


@api_v1.route("/admin/metadata/providers/<provider_id>/test", methods=["POST"])
@_admin_required
def metadata_provider_test(provider_id):
    provider = _provider(provider_id)
    if provider is None:
        return api_error("not_found", "No metadata provider with that id", 404)
    values = (_json_body() or {}).get("values")
    try:
        return jsonify(provider_settings.test(provider, values))
    except provider_settings.SettingsError as exc:
        return api_error(exc.code, str(exc), 400)
