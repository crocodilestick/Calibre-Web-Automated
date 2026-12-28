# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# The duplicates route shapes follow Calibre-Web NextGen's /api/v1/duplicates
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later).

"""CWA's own admin features: settings, stats, services, logs and duplicates.

Each route calls the same helpers as the classic pages in cps/cwa_functions.py and
cps/duplicates.py with the same role checks, so saving settings runs the same
coercion and post-save actions, a library refresh or Convert Library run starts the
same background threads, and duplicate groups are read from the same index.
"""

import json
import os
import re
from datetime import datetime
from functools import wraps

from flask import current_app, jsonify, make_response, request
from flask_babel import gettext as _
from werkzeug.utils import secure_filename

from . import api_v1, api_error, paging
from .serializers import serialize_book_list_item, serialize_pagination
from ..metadata_provider.amazon import AMAZON_DOMAINS
from ..metadata_provider.kobo import KOBO_STORES
from .. import calibre_db, config, cwa_functions, db, duplicate_restore, duplicates as classic_duplicates, logger
from ..cw_login import current_user
from ..pagination import Pagination
from ..usermanagement import login_required_if_no_ano

from cwa_db import CWA_DB

log = logger.create()


def _role_required(check, message):
    def decorator(f):
        @wraps(f)
        def inner(*args, **kwargs):
            if not check():
                return api_error("forbidden", message, 403)
            return f(*args, **kwargs)
        return inner
    return decorator


# The classic CWA pages use @admin_required; the duplicates page allows editors too.
admin_only = _role_required(lambda: current_user.role_admin(), "Admin rights required")
admin_or_edit = _role_required(lambda: current_user.role_admin() or current_user.role_edit(),
                               "Admin or edit rights required")
not_locked = _role_required(lambda: not current_user.limited(),
                            "This page covers every library, so a child's account can't open it")


class _BadRequest(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


@api_v1.errorhandler(_BadRequest)
def _bad_request(exc):
    return api_error(exc.code, exc.message, 400)


def _json_body():
    if not request.data:
        return {}
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise _BadRequest("invalid_body", "Expected a JSON object")
    return payload


def _strict_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

_KOBO_MAGIC_SHELVES = "kobo_sync_magic_shelves"
_FORMAT_LIST_FIELDS = {  # API field -> classic per-format checkbox prefix
    "auto_convert_ignored_formats": "ignore_convert_",
    "auto_ingest_ignored_formats": "ignore_ingest_",
    "auto_convert_retained_formats": "convert_retained_",
}
# The run schedules the classic page offers for Hardcover auto-fetch and archived cleanup.
_SCHEDULES = ["15min", "30min", "1hour", "2hours", "4hours", "6hours", "12hours", "daily", "weekly", "monthly"]
# Settings listing the country stores of a site: its name and the stores it has.
_STORE_SETTINGS = {
    "metadata_amazon_stores": ("Amazon", AMAZON_DOMAINS),
    "metadata_kobo_stores": ("Kobo", KOBO_STORES),
}
_STRING_CHOICES = {
    "auto_convert_target_format": cwa_functions.CWA_TARGET_FORMATS,
    "auto_ingest_automerge": cwa_functions.CWA_AUTOMERGE_OPTIONS,
    "duplicate_auto_resolve_strategy": ["newest", "oldest", "merge", "highest_quality_format",
                                        "most_metadata", "largest_file_size"],
    "duplicate_scan_method": ["hybrid", "python", "sql"],
    "duplicate_scan_frequency": ["after_import", "manual"],
    "hardcover_auto_fetch_schedule": _SCHEDULES,
    "archived_cleanup_schedule": _SCHEDULES,
}
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# A schedule's day: a weekday for weekly runs, a day of the month (1-28) for monthly ones.
_SCHEDULE_DAY_FIELDS = ("hardcover_auto_fetch_schedule_day", "archived_cleanup_schedule_day")
_MAX_STRING = 500


def _setting_fields(cwa_db):
    """{field: kind} for every field the CWA settings page edits."""
    boolean_settings, string_settings = cwa_functions.classify_cwa_settings(cwa_db.cwa_default_settings)
    fields = {name: "bool" for name in boolean_settings}
    fields.update({name: "str" for name in string_settings
                   if not name.startswith(("ignore_ingest_", "ignore_convert_", "convert_retained_"))})
    fields.update({name: "formats" for name in _FORMAT_LIST_FIELDS})
    fields.update({name: "int" for name in cwa_functions.CWA_INTEGER_SETTINGS})
    fields.update({name: "float" for name in cwa_functions.CWA_FLOAT_SETTINGS})
    fields.update({name: "json" for name in cwa_functions.CWA_JSON_SETTINGS})
    fields[_KOBO_MAGIC_SHELVES] = "bool"
    return fields, boolean_settings, string_settings


def _as_list(value):
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if str(v)]
    if isinstance(value, str):
        return [v for v in value.split(",") if v]
    return []


def _normalized_settings(cwa_settings, fields):
    """Stored settings in their JSON types (get_cwa_settings splits any comma string)."""
    out = {}
    for name, kind in fields.items():
        if name == _KOBO_MAGIC_SHELVES:
            out[name] = bool(getattr(config, "config_kobo_sync_magic_shelves", False))
            continue
        value = cwa_settings.get(name)
        if kind == "bool":
            out[name] = bool(value)
        elif kind == "formats":
            out[name] = _as_list(value)
        elif kind == "json":
            try:
                out[name] = json.loads(value) if isinstance(value, str) else value
            except ValueError:
                out[name] = value
        elif kind == "str":
            out[name] = ",".join(value) if isinstance(value, list) else value
        elif kind == "int":
            out[name] = int(value) if value is not None else None
        elif kind == "float":
            out[name] = float(value) if value is not None else None
    return out


def _default_settings(cwa_db, fields):
    """Every field's default, in the same JSON types as the stored settings."""
    out = _normalized_settings(dict(cwa_db.cwa_default_settings), fields)
    out[_KOBO_MAGIC_SHELVES] = False
    return out


def _validate_setting(name, kind, value):
    def bad(message):
        raise _BadRequest("invalid_setting", "{}: {}".format(name, message))

    if kind == "bool":
        if not isinstance(value, bool):
            bad("expected a boolean")
    elif kind == "int":
        if not _strict_int(value):
            bad("expected an integer")
    elif kind == "float":
        if not (_strict_int(value) or isinstance(value, float)):
            bad("expected a number")
    elif kind == "str":
        if not isinstance(value, str) or len(value) > _MAX_STRING:
            bad("expected a string of at most {} characters".format(_MAX_STRING))
        choices = _STRING_CHOICES.get(name)
        if choices and value not in choices:
            bad("must be one of {}".format(", ".join(choices)))
        if name in _STORE_SETTINGS:
            site, known = _STORE_SETTINGS[name]
            unknown = [t for t in value.split() if t not in known]
            if "," in value:
                bad("separate stores with spaces")
            if unknown:
                bad("unknown {} store {}".format(site, unknown[0]))
        if name in _SCHEDULE_DAY_FIELDS and value not in _WEEKDAYS and not (
                value.isdigit() and 1 <= int(value) <= 28):
            bad("must be a weekday name or a day of the month from 1 to 28")
    elif kind == "formats":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            bad("expected a list of formats")
        allowed = (cwa_functions.CWA_INGEST_IGNORABLE_FORMATS if name == "auto_ingest_ignored_formats"
                   else cwa_functions.CWA_IGNORABLE_FORMATS)
        unknown = [v for v in value if v not in allowed]
        if unknown:
            bad("unknown format {}".format(unknown[0]))
    elif kind == "json":
        if name == "metadata_provider_hierarchy":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                bad("expected a list of provider ids")
        elif name == "metadata_providers_enabled":
            if not isinstance(value, dict) or not all(isinstance(v, bool) for v in value.values()):
                bad("expected an object of provider id to boolean")
        elif name == "duplicate_format_priority":
            if not isinstance(value, dict) or not all(
                    _strict_int(v) or isinstance(v, float) for v in value.values()):
                bad("expected an object of format to number")


def _settings_form(values, fields):
    """The form the classic settings page would post for these values."""
    form = {}
    for name, kind in fields.items():
        value = values.get(name)
        if name == _KOBO_MAGIC_SHELVES:
            if value:
                form["config_kobo_sync_magic_shelves"] = "on"
        elif kind == "bool":
            if value:
                form[name] = "on"
        elif kind == "formats":
            for fmt in value or []:
                form[_FORMAT_LIST_FIELDS[name] + fmt] = fmt
        elif kind == "json":
            if value is not None:
                form[name] = value if isinstance(value, str) else json.dumps(value)
        elif value is not None:
            form[name] = str(value)
    return form


def _metadata_providers():
    """Every metadata provider the server knows, as {id, name}: the rows of the provider
    hierarchy and the global on/off switches on the settings page."""
    try:
        from .. import search_metadata
        from ..services import provider_settings
        search_metadata.refresh_if_changed()
        return [{"id": c.__id__, "name": c.__name__, "community": bool(getattr(c, "community", None)),
                 "configurable": bool(provider_settings.fields_of(c)),
                 "setup": provider_settings.setup_state(c)}
                for c in search_metadata.cl]
    except Exception as exc:  # a provider module that fails to import must not break the page
        log.error("Could not list metadata providers: %s", exc)
        return []


def _settings_response(cwa_db, cwa_settings, fields):
    hardcover_token_available = bool(getattr(config, "config_hardcover_token", None)
                                     or os.getenv("HARDCOVER_TOKEN"))
    return jsonify({
        "settings": _normalized_settings(cwa_settings, fields),
        # Each settings tab restores its own fields from these.
        "defaults": _default_settings(cwa_db, fields),
        "options": {
            "formats": cwa_functions.CWA_IGNORABLE_FORMATS,
            "ingest_formats": cwa_functions.CWA_INGEST_IGNORABLE_FORMATS,
            "target_formats": cwa_functions.CWA_TARGET_FORMATS,
            "automerge": cwa_functions.CWA_AUTOMERGE_OPTIONS,
            "autoingest": cwa_functions.CWA_AUTOINGEST_OPTIONS,
        },
        "hardcover_token_available": hardcover_token_available,
        "metadata_providers": _metadata_providers(),
        "server_timezone": datetime.now().astimezone().tzname() or "UTC",
        "next_duplicate_scan_run": cwa_functions.get_next_duplicate_scan_run(cwa_settings),
    })


@api_v1.route("/cwa/settings")
@login_required_if_no_ano
@admin_only
def cwa_get_settings():
    cwa_db = CWA_DB()
    fields, __, __ = _setting_fields(cwa_db)
    return _settings_response(cwa_db, cwa_db.get_cwa_settings(), fields)


@api_v1.route("/cwa/settings", methods=["PATCH"])
@login_required_if_no_ano
@admin_only
def cwa_patch_settings():
    payload = _json_body()
    cwa_db = CWA_DB()
    fields, boolean_settings, string_settings = _setting_fields(cwa_db)
    for name, value in payload.items():
        if name not in fields:
            raise _BadRequest("invalid_setting", "Unknown setting: {}".format(name))
        _validate_setting(name, fields[name], value)

    cwa_settings = cwa_db.cwa_settings
    previous_koreader_enabled = bool(cwa_settings.get('koreader_sync_enabled', 0))
    values = _normalized_settings(cwa_settings, fields)
    values.update(payload)
    # The classic coercion (clamping, target format kept, retained formats) on the
    # form the settings page would post for the merged values.
    form = _settings_form(values, fields)
    result, errors = cwa_functions.build_cwa_settings_result(form, cwa_db, boolean_settings, string_settings)
    if errors:
        # Classic reverts the cron field and saves the rest; here nothing is saved.
        return api_error("invalid_setting", str(errors[0]), 400)
    cwa_settings = cwa_functions.save_cwa_settings_result(cwa_db, cwa_settings, previous_koreader_enabled,
                                                          result, values[_KOBO_MAGIC_SHELVES])
    if any(name in payload for name in _STORE_SETTINGS):
        _providers_changed()
    return _settings_response(cwa_db, cwa_settings, fields)


def _providers_changed():
    """Amazon or Kobo stores added or removed: every worker rebuilds its provider list."""
    try:
        from ..services import community_providers, generation
        from .. import search_metadata
        generation.bump(community_providers.GENERATION)
        search_metadata.reload_providers()
    except Exception as exc:
        log.error("Could not reload metadata providers: %s", exc)


@api_v1.route("/cwa/settings/reset", methods=["POST"])
@login_required_if_no_ano
@admin_only
def cwa_reset_settings():
    """The settings page's "Apply Default Settings" button."""
    cwa_db = CWA_DB()
    fields, __, __ = _setting_fields(cwa_db)
    cwa_settings = cwa_functions.apply_default_cwa_settings(cwa_db.cwa_settings)
    _providers_changed()
    return _settings_response(cwa_db, cwa_settings, fields)


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------

# The system tab's tables, newest first, as the classic "full history" pages list them.
_HISTORY_TABS = {
    "enforcement": ("cwa_enforcement", ["timestamp", "book_id", "book_title", "author", "trigger_type"]),
    "enforcement_paths": ("cwa_enforcement", ["timestamp", "book_id", "file_path"]),
    "imports": ("cwa_import", ["timestamp", "filename", "original_backed_up"]),
    "conversions": ("cwa_conversions", ["timestamp", "filename", "original_format", "end_format",
                                        "original_backed_up"]),
    "epub_fixer": ("epub_fixes", ["timestamp", "filename", "manually_triggered", "num_of_fixes_applied",
                                  "original_backed_up"]),
    "epub_fixer_fixes": ("epub_fixes", ["timestamp", "filename", "file_path", "fixes_applied"]),
}
_DASHBOARD_TABS = ("activity", "library", "api", "system")
_CSV_TABS = ("activity", "library", "api")


def _stats_range():
    """Date filter kwargs for the cwa_db stat helpers, as the classic stats page reads them."""
    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")
    days_param = request.args.get("days")
    if start_date or end_date:
        try:
            start = datetime.strptime(start_date or "", "%Y-%m-%d")
            end = datetime.strptime(end_date or "", "%Y-%m-%d")
        except ValueError:
            raise _BadRequest("invalid_date", "start_date and end_date must both be YYYY-MM-DD")
        if end < start:
            raise _BadRequest("invalid_date", "end_date is before start_date")
        return {"start_date": start_date, "end_date": end_date}
    if days_param == "all":
        return {"days": None}
    if days_param:
        try:
            days = int(days_param)
        except ValueError:
            days = 0
        if not 1 <= days <= 36500:
            raise _BadRequest("invalid_days", "days must be 1 to 36500, or 'all'")
        return {"days": days}
    return {"days": 30}


def _stats_user_filter(cwa_db):
    """(active_users, user_id filter); -1 selects the users without a resolvable name."""
    user_id = request.args.get("user_id")
    if user_id is not None:
        try:
            user_id = int(user_id)
        except ValueError:
            raise _BadRequest("invalid_user_id", "user_id must be an integer")
    active_users, unknown_user_ids = cwa_functions.get_stats_active_users(cwa_db)
    # No such users: an empty list would mean everyone.
    user_filter = (list(unknown_user_ids) or [-1]) if user_id == -1 else user_id
    return [{"id": uid, "name": str(name)} for uid, name in active_users], user_filter


def _dashboard(cwa_db, tab, date_range):
    if tab == "activity":
        active_users, user_filter = _stats_user_filter(cwa_db)
        kw = dict(date_range, user_id=user_filter)
        return {
            "active_users": active_users,
            "dashboard": cwa_db.get_dashboard_stats(**kw),
            "hourly_heatmap": cwa_db.get_hourly_activity_heatmap(**kw),
            "reading_velocity": cwa_db.get_reading_velocity(**kw),
            "format_preferences": cwa_db.get_format_preferences(**kw),
            "discovery_sources": cwa_db.get_discovery_sources(**kw),
            "device_breakdown": cwa_db.get_device_breakdown(**kw),
            "failed_logins": cwa_db.get_failed_logins(**date_range),
            "session_duration": cwa_db.get_session_duration_stats(**kw),
            "search_success": cwa_db.get_search_success_rate(**kw),
            "shelf_activity": cwa_db.get_shelf_activity_stats(limit=10, **kw),
            "event_changes": cwa_db.get_activity_event_changes(**kw),
        }
    if tab == "library":
        return {
            "library_growth": cwa_db.get_library_growth(**date_range),
            "library_formats": cwa_db.get_library_formats(**date_range),
            "conversion_stats": cwa_db.get_conversion_success_rate(**date_range),
            "books_added": cwa_db.get_books_added_count(**date_range),
            "rating_statistics": cwa_db.get_rating_statistics(**date_range),
            "series_completion": cwa_db.get_series_completion_stats(limit=10),
            "publication_years": cwa_db.get_publication_year_distribution(),
            "most_fixed_books": cwa_db.get_most_fixed_books(limit=10),
            "top_enforced_books": cwa_db.get_top_enforced_books(limit=10),
            "import_source_flows": cwa_db.get_import_source_flows(limit=15),
        }
    if tab == "system":
        return {"service_daily": cwa_db.get_service_daily_counts(**date_range)}
    __, user_filter = _stats_user_filter(cwa_db)
    kw = dict(date_range, user_id=user_filter)
    return {
        "usage_breakdown": cwa_db.get_api_usage_breakdown(**kw),
        "endpoint_frequency": cwa_db.get_endpoint_frequency_grouped(limit=20, **kw),
        "timing_heatmap": cwa_db.get_api_timing_heatmap(**kw),
        "client_hourly": cwa_db.get_api_client_hourly(**kw),
    }


@api_v1.route("/cwa/stats")
@login_required_if_no_ano
@admin_only
def cwa_stats_summary():
    return jsonify({
        "totals": cwa_functions.get_cwa_stats(),
        "tabs": list(_DASHBOARD_TABS) + list(_HISTORY_TABS),
        "csv_tabs": list(_CSV_TABS),
    })


@api_v1.route("/cwa/stats/<tab>")
@login_required_if_no_ano
@admin_only
def cwa_stats_tab(tab):
    cwa_db = CWA_DB()
    if tab in _DASHBOARD_TABS:
        date_range = _stats_range()
        data = _dashboard(cwa_db, tab, date_range)
        data.update({"tab": tab, **date_range})
        return jsonify(data)
    if tab not in _HISTORY_TABS:
        return api_error("not_found", "Unknown stats tab: {}".format(tab), 404)
    table, columns = _HISTORY_TABS[tab]
    page, per_page = paging()
    total = cwa_db.cur.execute("SELECT count(*) FROM {}".format(table)).fetchone()[0]
    rows = cwa_db.cur.execute("SELECT {} FROM {} ORDER BY timestamp DESC, rowid DESC LIMIT ? OFFSET ?"
                              .format(", ".join(columns), table),
                              (per_page, (page - 1) * per_page)).fetchall()
    data = serialize_pagination(Pagination(page, per_page, total), [dict(zip(columns, row)) for row in rows])
    data.update({"tab": tab, "columns": columns})
    return jsonify(data)


@api_v1.route("/cwa/stats-debug")
@login_required_if_no_ano
@admin_only
def cwa_stats_debug():
    """Classic /cwa-stats-debug: event counts and a sample of activity rows with their
    extra_data parsed, to diagnose stats that look wrong. Errors carry no traceback."""
    try:
        cwa_db = CWA_DB()
        counts = [{"event_type": r[0], "total": r[1], "with_extra_data": r[2]} for r in cwa_db.cur.execute(
            "SELECT event_type, COUNT(*), COUNT(extra_data) FROM cwa_user_activity "
            "GROUP BY event_type ORDER BY COUNT(*) DESC").fetchall()]
        rows = cwa_db.cur.execute(
            "SELECT timestamp, user_name, event_type, item_title, extra_data FROM cwa_user_activity "
            "WHERE event_type IN ('DOWNLOAD', 'READ', 'EMAIL', 'LOGIN') "
            "ORDER BY timestamp DESC LIMIT 100").fetchall()
    except Exception as ex:
        log.error("CWA stats debug failed: %s", ex)
        return api_error("stats_unavailable", "The activity data could not be read", 500)
    records, valid, invalid = [], 0, 0
    for timestamp, user, event, item, raw in rows:
        parsed, problem = None, None
        if raw:
            try:
                parsed = json.loads(raw)
                valid += 1
            except ValueError as ex:
                invalid += 1
                problem = str(ex)
        records.append({"timestamp": timestamp, "user": user, "event": event, "item": item,
                        "raw_extra_data": raw, "is_valid_json": parsed is not None,
                        "parsed_data": parsed, "parse_error": problem})
    return jsonify({"event_counts": counts,
                    "json_stats": {"valid_in_sample": valid, "invalid_in_sample": invalid,
                                   "sample_size": len(records)},
                    "sample_records": records[:20]})


@api_v1.route("/cwa/stats/<tab>.csv")
@login_required_if_no_ano
@admin_only
def cwa_stats_csv(tab):
    if tab not in _CSV_TABS:
        return api_error("not_found", "No CSV export for stats tab: {}".format(tab), 404)
    date_range = _stats_range()
    cwa_db = CWA_DB()
    __, user_id = _stats_user_filter(cwa_db)
    csv_data = cwa_functions.build_stats_csv(cwa_db, tab, date_range.get("start_date"),
                                             date_range.get("end_date"), date_range.get("days"), user_id)
    response = make_response(csv_data)
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    filename = "cwa_stats_{}_{}.csv".format(tab, datetime.now().strftime("%Y%m%d_%H%M%S"))
    response.headers["Content-Disposition"] = 'attachment; filename="{}"'.format(filename)
    return response


# ---------------------------------------------------------------------------
# Services: library refresh, monitoring status
# ---------------------------------------------------------------------------

@api_v1.route("/cwa/library-refresh", methods=["POST"])
@login_required_if_no_ano
def cwa_library_refresh():
    # Any signed-in user (the refresh button sits in the main UI), but no visitor without an account.
    if current_user.is_anonymous:
        return api_error("unauthorized", "Authentication required", 401)
    cwa_functions.start_library_refresh(current_app._get_current_object())
    return jsonify({"started": True, "message": _(
        "Library Refresh 🔄 Checking for any books that may have been missed, please wait...")}), 202


@api_v1.route("/cwa/library-refresh/status")
@login_required_if_no_ano
def cwa_library_refresh_status():
    """Messages the refresh produced since the last poll; reading them clears them, as in classic."""
    return jsonify({"messages": cwa_functions.pop_library_refresh_messages(current_app)})


@api_v1.route("/cwa/status")
@login_required_if_no_ano
@admin_only
def cwa_status():
    try:
        svc = cwa_functions.cwa_services_status()
    except Exception as ex:
        log.warning("Could not check the CWA services: %s", ex)
        svc = {"mode": None, "code": None, "ingest": None, "metadata_change_detector": None, "worker": None}
    return jsonify({
        "services": dict(svc, ok=svc["code"] == 0, message=cwa_functions.cwa_services_message(svc["code"])),
        "ingest": dict(cwa_functions.get_ingest_status(),
                       retry_queue_size=cwa_functions.get_ingest_queue_size()),
        "convert_library": _run_state(_read_log_tail(cwa_functions.CONVERT_LIBRARY_LOG, 0)[0], "convert_library"),
        "epub_fixer": _run_state(_read_log_tail(cwa_functions.EPUB_FIXER_LOG, 0)[0], "epub_fixer"),
        "duplicate_scan_running": bool(cwa_functions._duplicate_full_scan_running()),
    })


# ---------------------------------------------------------------------------
# Convert Library and EPUB Fixer runs
# ---------------------------------------------------------------------------

DEFAULT_LOG_LINES = 200
MAX_LOG_LINES = 2000
MAX_LOG_BYTES = 512 * 1024

_RUN_MARKERS = {
    "convert_library": ("CWA Convert Library Service - Run Ended: ", "CONVERT LIBRARY PROCESS TERMINATED BY USER"),
    "epub_fixer": ("CWA Kindle EPUB Fixer Service - Run Ended: ", "CWA EPUB FIXER PROCESS TERMINATED BY USER"),
}


def _read_log_tail(path, max_lines):
    """(text of at most the last MAX_LOG_BYTES, lines tail, truncated, size). Missing file -> empty."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > MAX_LOG_BYTES:
                f.seek(size - MAX_LOG_BYTES)
            data = f.read(MAX_LOG_BYTES)
    except OSError:
        return "", [], False, 0
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if size > MAX_LOG_BYTES and lines:
        lines = lines[1:]  # first line was cut by the seek
    truncated = size > MAX_LOG_BYTES or len(lines) > max_lines
    return text, (lines[-max_lines:] if max_lines else []), truncated, size


def _run_state(text, service):
    ended, cancelled = _RUN_MARKERS[service]
    if not text.strip():
        return "idle"
    if cancelled in text:
        return "cancelled"
    if ended in text:
        return "finished"
    return "running"


def _lines_param():
    lines = request.args.get("lines", DEFAULT_LOG_LINES, type=int)
    return min(max(lines or DEFAULT_LOG_LINES, 1), MAX_LOG_LINES)


def _run_status(path, service):
    text, lines, truncated, size = _read_log_tail(path, _lines_param())
    return jsonify({
        "state": _run_state(text, service),
        "progress": cwa_functions.extract_progress(text),
        "log": lines,
        "truncated": truncated,
        "size_bytes": size,
    })


def _start_run(job_type, title, task_cls, start):
    payload = _json_body()
    delay = payload.get("delay_minutes")
    if delay is None:
        start()
        return jsonify({"started": True, "scheduled": False}), 202
    if not _strict_int(delay) or not 0 <= delay <= 60:
        raise _BadRequest("invalid_delay", "delay_minutes must be an integer from 0 to 60")
    username = getattr(current_user, "name", "System") or "System"
    try:
        run_at, schedule_id = cwa_functions._schedule_library_op(job_type, title, task_cls, delay, username)
    except RuntimeError as ex:
        return api_error("scheduler_unavailable", str(ex), 503)
    return jsonify({"started": False, "scheduled": True, "run_at": run_at.isoformat(),
                    "schedule_id": schedule_id}), 202


@api_v1.route("/cwa/convert-library", methods=["POST"])
@login_required_if_no_ano
@admin_only
def cwa_convert_library_start():
    """Start a Convert Library run now, or {"delay_minutes": n} to schedule it."""
    return _start_run("convert_library", "Convert Library", cwa_functions.TaskConvertLibraryRun,
                      lambda: cwa_functions.start_convert_library_run())


@api_v1.route("/cwa/convert-library/cancel", methods=["POST"])
@login_required_if_no_ano
@admin_only
def cwa_convert_library_cancel():
    cwa_functions.request_convert_library_cancel()
    return jsonify({"cancel_requested": True}), 202


@api_v1.route("/cwa/convert-library/status")
@login_required_if_no_ano
@admin_only
def cwa_convert_library_status():
    response = _run_status(cwa_functions.CONVERT_LIBRARY_LOG, "convert_library")
    target = CWA_DB().cwa_settings.get("auto_convert_target_format") or ""
    data = response.get_json()
    data["target_format"] = target.upper()
    return jsonify(data)


@api_v1.route("/cwa/epub-fixer", methods=["POST"])
@login_required_if_no_ano
@admin_only
def cwa_epub_fixer_start():
    """Start an EPUB Fixer run over the library now, or {"delay_minutes": n} to schedule it."""
    return _start_run("epub_fixer", "EPUB Fixer", cwa_functions.TaskEpubFixerRun,
                      lambda: cwa_functions.start_epub_fixer_run())


@api_v1.route("/cwa/epub-fixer/cancel", methods=["POST"])
@login_required_if_no_ano
@admin_only
def cwa_epub_fixer_cancel():
    cwa_functions.request_epub_fixer_cancel()
    return jsonify({"cancel_requested": True}), 202


@api_v1.route("/cwa/epub-fixer/status")
@login_required_if_no_ano
@admin_or_edit
def cwa_epub_fixer_status():
    """Progress of the current or last EPUB Fixer run.

    Editors may poll it, since they can start a single-book run; only admins get the
    log lines, which name files across the whole library.
    """
    response = _run_status(cwa_functions.EPUB_FIXER_LOG, "epub_fixer")
    if current_user.role_admin():
        return response
    data = response.get_json()
    data["log"] = []
    data["truncated"] = False
    data.pop("size_bytes", None)
    return jsonify(data)


@api_v1.route("/books/<int:book_id>/epub-fixer", methods=["POST"])
@login_required_if_no_ano
@admin_or_edit
def book_epub_fixer(book_id):
    """The book page's "Fix EPUB" action: an EPUB Fixer run on this book's EPUB.

    Same checks as the classic run-book route, except the book is looked up through
    the user's filters like every other /books/<id> endpoint.
    """
    if config.config_use_google_drive:
        return api_error("not_supported", _("Single-book EPUB Fixer is not supported with Google Drive libraries."),
                         400)
    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
    if not book:
        return api_error("not_found", "Book not found", 404)
    epub_path = cwa_functions.get_book_epub_path(book)
    if not epub_path:
        return api_error("no_epub", _("Selected book has no EPUB format."), 400)
    if not os.path.exists(epub_path):
        return api_error("file_not_found", _("EPUB file not found on disk."), 404)
    cwa_functions.start_epub_fixer_for_file(epub_path)
    return jsonify({"started": True, "book_id": book.id,
                    "format": os.path.splitext(epub_path)[1].lstrip(".").upper(),
                    "message": _("EPUB Fixer started for selected book.")}), 202


# ---------------------------------------------------------------------------
# Scheduled jobs
# ---------------------------------------------------------------------------

def _scheduled_job(row):
    return {
        "id": row.get("id"),
        "job_type": row.get("job_type") or "auto_send",
        "title": row.get("title"),
        "username": row.get("username"),
        "book_id": row.get("book_id"),
        "user_id": row.get("user_id"),
        "run_at_utc": row.get("run_at_utc"),
        "state": row.get("state"),
    }


@api_v1.route("/cwa/scheduled-jobs")
@login_required_if_no_ano
@admin_only
def cwa_scheduled_jobs():
    """The Tasks page's upcoming auto-sends and scheduled operations, soonest first.

    The nightly duplicate scan is not a row there; its next run is reported alongside.
    """
    db = CWA_DB()
    rows = [dict(r, job_type="auto_send") for r in db.scheduled_get_upcoming_autosend(limit=100)]
    rows.extend(cwa_functions.get_upcoming_scheduled_ops(db))
    rows.sort(key=lambda r: r.get("run_at_utc") or "")
    return jsonify({
        "items": [_scheduled_job(r) for r in rows],
        "duplicate_scan": {
            "next_run": cwa_functions.get_next_duplicate_scan_run(db.cwa_settings),
            "debounce_pending": bool(cwa_functions.duplicate_scan_debounce_pending()),
            "running": bool(cwa_functions._duplicate_full_scan_running()),
        },
    })


@api_v1.route("/cwa/scheduled-jobs/<int:job_id>/cancel", methods=["POST"])
@login_required_if_no_ano
@admin_only
def cwa_scheduled_job_cancel(job_id):
    """Cancel a pending scheduled job. Unlike classic, one that already ran or was
    cancelled answers 409 instead of being marked cancelled again."""
    db = CWA_DB()
    row = db.scheduled_get_by_id(job_id)
    if not row:
        return api_error("not_found", "No such scheduled job", 404)
    if row.get("state") != "scheduled":
        return api_error("not_cancellable", "The job is already {}".format(row.get("state")), 409)
    cwa_functions.cancel_scheduled_job(job_id, db)
    job = _scheduled_job(row)
    job["state"] = "cancelled"
    return jsonify(job)


# ---------------------------------------------------------------------------
# Logs
# ---------------------------------------------------------------------------

def _current_logs():
    return {"convert-library": cwa_functions.CONVERT_LIBRARY_LOG,
            "epub-fixer": cwa_functions.EPUB_FIXER_LOG}


def _archived_log_path(name):
    """Path of a log in the archive, with the classic read/download routes' checks."""
    safe = secure_filename(name)
    if not safe or safe != name:
        return None
    archive = os.path.abspath(cwa_functions.LOG_ARCHIVE)
    path = os.path.abspath(os.path.join(archive, safe))
    if not path.startswith(archive + os.sep) or not os.path.isfile(path):
        return None
    return path


def _log_entry(name, path, kind):
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return {"name": name, "kind": kind, "size_bytes": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()}


@api_v1.route("/cwa/logs")
@login_required_if_no_ano
@admin_only
def cwa_logs():
    """Without ?name= the available logs; with it a bounded tail (?lines=, at most 2000)."""
    name = request.args.get("name")
    if not name:
        items = [e for e in (_log_entry(n, p, "current") for n, p in _current_logs().items()) if e]
        try:
            archived = sorted(os.listdir(cwa_functions.LOG_ARCHIVE), reverse=True)
        except OSError:
            archived = []
        for entry in archived:
            path = _archived_log_path(entry)
            item = _log_entry(entry, path, "archive") if path else None
            if item:
                items.append(item)
        return jsonify({"items": items})
    path = _current_logs().get(name) or _archived_log_path(name)
    if not path or not os.path.isfile(path):
        return api_error("not_found", "No such log", 404)
    __, lines, truncated, size = _read_log_tail(path, _lines_param())
    return jsonify({"name": name, "lines": lines, "truncated": truncated, "size_bytes": size})


# ---------------------------------------------------------------------------
# Duplicates
# ---------------------------------------------------------------------------

_GROUP_HASH = re.compile(r"[0-9a-f]{32}")


def _group_hash_or_400(group_hash):
    if not _GROUP_HASH.fullmatch(group_hash):
        raise _BadRequest("invalid_group", "Expected a 32 character duplicate group hash")
    return group_hash


def _visible_groups():
    settings = CWA_DB().cwa_settings
    groups, needs_full_scan = classic_duplicates.load_duplicate_groups_for_user(settings, current_user.id)
    return settings, groups, needs_full_scan


def serialize_duplicate_group(group, format_origins=None):
    format_origins = format_origins or {}
    books = []
    for book in group["books"]:
        item = serialize_book_list_item(book)
        # FORMAT -> what CWA converted it from, so converted copies are easy to spot
        item["format_origins"] = format_origins.get(book.id, {})
        books.append(item)
    return {
        "group_hash": group["group_hash"],
        "title": group["title"],
        "author": group["author"],
        "count": group["count"],
        # Why CWA won't resolve it on its own (cps/duplicate_match.py doubt), or null
        "doubt": group.get("doubt"),
        "books": books,
    }


def _removed_duplicates(limit=20):
    """What resolving deleted lately, newest first. "backup" is the folder with the deleted copies,
    null when there is none left to restore (Google Drive, or it was removed since).
    "restored" are the ids of the copies put back. Titles of books the account can't open are left out."""
    removed = []
    entries = CWA_DB().get_resolution_history(limit)
    if not current_user.role_admin():
        seen = {i for (i,) in calibre_db.session.query(db.Books.id).filter(
            db.Books.id.in_([entry["kept_book_id"] for entry in entries]), calibre_db.not_held())}
        entries = [entry for entry in entries if entry["kept_book_id"] in seen]
    for entry in entries:
        found, restored = duplicate_restore.backups(entry)
        removed.append({
            "id": entry["id"], "title": entry["group_title"], "author": entry["group_author"],
            "date": datetime.fromisoformat(entry["timestamp"]).astimezone().isoformat(),  # stored in local time
            "kept_id": entry["kept_book_id"], "deleted": len(entry["deleted_book_ids"]),
            "automatic": entry["trigger_type"] != "manual",
            "backup": os.path.dirname(found[0]) if found else None, "restored": restored,
        })
    return removed


@api_v1.route("/duplicates")
@login_required_if_no_ano
@admin_or_edit
@not_locked
def duplicates_list():
    settings, groups, needs_full_scan = _visible_groups()
    page, per_page = paging()
    start = (page - 1) * per_page
    shown = groups[start:start + per_page]
    try:
        origins = CWA_DB().format_origins_for_books([b.id for g in shown for b in g["books"]])
    except Exception:
        origins = {}
    data = serialize_pagination(Pagination(page, per_page, len(groups)),
                                [serialize_duplicate_group(g, origins) for g in shown])
    data.update({
        "needs_full_scan": bool(needs_full_scan),
        "scan_running": bool(cwa_functions._duplicate_full_scan_running()),
        "next_scan_run": classic_duplicates.get_next_duplicate_scan_run(settings),
        "strategy": settings.get("duplicate_auto_resolve_strategy") or "newest",
        "auto_resolve": bool(settings.get("duplicate_auto_resolve_enabled")),
        "dismissed": [{"group_hash": g["group_hash"], "title": g["title"], "author": g["author"]}
                      for g in classic_duplicates.load_dismissed_groups_for_user(settings, current_user.id)],
        "removed": _removed_duplicates(),
        "removed_total": CWA_DB().count_resolutions(),
    })
    return jsonify(data)


@api_v1.route("/duplicates/removed")
@login_required_if_no_ano
@admin_or_edit
@not_locked
def duplicates_removed():
    """The newest ?limit= removals (20 to 1000), for "Show more" under Recently removed."""
    limit = min(max(request.args.get("limit", 20, type=int) or 20, 20), 1000)
    return jsonify({"items": _removed_duplicates(limit), "total": CWA_DB().count_resolutions()})


@api_v1.route("/duplicates/scan", methods=["POST"])
@login_required_if_no_ano
@admin_or_edit
@not_locked
def duplicates_scan():
    """Queue a full duplicate scan.

    Unlike the classic button: a scan already running answers 200 without queueing
    another, and a worker that cannot take the task gives 503 instead of rebuilding
    the index inside the request.
    """
    if cwa_functions._duplicate_full_scan_running():
        return jsonify({"queued": False, "already_running": True})
    payload, status = classic_duplicates.trigger_duplicate_scan(allow_sync_fallback=False)
    if status == 409:
        return api_error("ingest_in_progress", str(payload.get("message")), 409)
    if status == 503:
        return api_error("scan_unavailable", "The background worker could not queue the scan", 503)
    if status != 200:
        log.error("Duplicate scan failed: %s", payload.get("error"))
        return api_error("internal_server_error", "Could not start the duplicate scan", 500)
    return jsonify({"queued": True, "already_running": False, "task_id": payload.get("task_id")}), 202


@api_v1.route("/duplicates/removed/<int:entry_id>/restore", methods=["POST"])
@login_required_if_no_ano
@admin_only
@not_locked
def duplicates_restore(entry_id):
    """Put the copies a resolution deleted back from their backup, as new books, and mark the
    group "Not a duplicate". 409 when none are left to restore."""
    entry = next(iter(CWA_DB().get_resolution_history(1, entry_id)), None)
    if entry is None:
        return api_error("not_found", "Nothing was removed under this number", 404)
    if not duplicate_restore.backups(entry)[0]:
        return api_error("no_backup", _("There is no backup left to restore"), 409)
    try:
        restored = classic_duplicates.restore_removed_copies(current_user, entry)
    except Exception as ex:
        log.error("Could not restore the copies of %s: %s %s", entry["group_title"], ex, getattr(ex, "output", ""))
        if getattr(ex, "busy", False):
            return api_error("library_busy", _("The library is busy with an import. Try again in a moment"), 503)
        return api_error("restore_failed", _("Could not restore the book. Settings > Logs has the reason"), 500)
    return jsonify({"restored": restored})


def _unresolved_count():
    return len(_visible_groups()[1])


@api_v1.route("/duplicates/<group_hash>/dismiss", methods=["POST"])
@login_required_if_no_ano
@admin_or_edit
@not_locked
def duplicates_dismiss(group_hash):
    newly = classic_duplicates.dismiss_duplicate_group_for_user(current_user, _group_hash_or_400(group_hash))
    return jsonify({"group_hash": group_hash, "dismissed": True, "already_dismissed": not newly,
                    "count": _unresolved_count()})


@api_v1.route("/duplicates/<group_hash>/dismiss", methods=["DELETE"])
@login_required_if_no_ano
@admin_or_edit
@not_locked
def duplicates_undismiss(group_hash):
    removed = classic_duplicates.undismiss_duplicate_group_for_user(current_user, _group_hash_or_400(group_hash))
    return jsonify({"group_hash": group_hash, "dismissed": False, "was_dismissed": removed,
                    "count": _unresolved_count()})


@api_v1.route("/duplicates/resolve", methods=["POST"])
@login_required_if_no_ano
@admin_only
def duplicates_resolve():
    """The classic auto-resolution: {"strategy", "dry_run" (default true), "group_hashes"?}.

    A dry run is the classic preview; otherwise the duplicates are backed up and
    deleted (merged first with the "merge" strategy). group_hashes limits it to some
    of the groups the user sees; without it, the unsure ones ("doubt") are left out.
    """
    payload = _json_body()
    strategy = payload.get("strategy", "newest")
    dry_run = payload.get("dry_run", True)
    group_hashes = payload.get("group_hashes")
    if not isinstance(strategy, str) or not classic_duplicates.validate_resolution_strategy(strategy):
        raise _BadRequest("invalid_strategy", "Invalid resolution strategy")
    if not isinstance(dry_run, bool):
        raise _BadRequest("invalid_body", "dry_run must be a boolean")
    if group_hashes is not None:
        if not isinstance(group_hashes, list) or not all(
                isinstance(h, str) and _GROUP_HASH.fullmatch(h) for h in group_hashes):
            raise _BadRequest("invalid_group", "group_hashes must be a list of group hashes")
    if not dry_run:
        try:
            from ..duplicate_index import ingest_batch_follow_up_pending
            if ingest_batch_follow_up_pending():
                return api_error("ingest_in_progress", _(
                    'Import is in progress. Execute duplicate resolution after ingest finishes.'), 409)
        except Exception as ex:
            log.warning("Could not check ingest state before auto-resolution: %s", ex)
    groups = classic_duplicates._get_duplicate_groups_for_resolution(current_user.id)
    if group_hashes is not None:
        wanted = set(group_hashes)
        groups = [g for g in groups if g.get("group_hash") in wanted]
    else:
        groups = [g for g in groups if not g.get("doubt")]
    result = classic_duplicates.auto_resolve_duplicates(strategy=strategy, dry_run=dry_run,
                                                        user_id=current_user.id, trigger_type="manual",
                                                        duplicate_groups=groups)
    result.setdefault("preview", [])
    if result.get("preview") is None:
        result["preview"] = []
    result["dry_run"] = dry_run
    return jsonify(result)
