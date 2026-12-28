# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Self-service profile for the logged-in user, mirroring the classic /me page (web.change_profile).

GET  /auth/me/profile  the editable fields plus the locale and book-language choices
PATCH /auth/me         change any of them; send only what changes

Display preferences (profile.display): magic_shelf_order_mode, magic_shelf_order (shelf ids,
used in "manual" mode), hidden_system_shelves (template keys) and hidden_public_shelves (other
users' public shelf ids) as full lists, so hiding all of one kind is a single PATCH, and the
OPDS root catalog's opds_root_order / opds_hidden_entries (keys of opds.OPDS_ROOT_ENTRY_DEFS).
GET /magic-shelves already lists shelves in the user's chosen order (before_request sorts
g.magic_shelves_access), so the sidebar follows the setting on its next load.

Kobo sync (classic kobo_auth.generate_auth_token / delete_auth_token and /ajax/fullsync):
GET    /auth/me/kobo-token      whether a token exists (never the token itself)
POST   /auth/me/kobo-token      create the token if missing and return the device api_endpoint URL
DELETE /auth/me/kobo-token      invalidate the token
POST   /auth/me/kobo-full-sync  forget what was synced so the reader re-syncs everything

Linked OAuth accounts (classic oauth_bb.unlink_oauth):
DELETE /auth/me/oauth/<provider_id>

The rules follow the classic page: the Guest account can't edit anything, only admins
can rename themselves, a password change needs the "change password" role (or admin)
and passes the configured password policy (helper.valid_password). Unlike the classic
form, a password change also has to name the current password.
"""

from binascii import hexlify
from datetime import datetime
from os import urandom

from flask import jsonify, request, url_for
from sqlalchemy.exc import IntegrityError, OperationalError
from werkzeug.routing import BuildError
from werkzeug.security import generate_password_hash

from . import api_v1, api_error
from .admin import SIDEBAR_BITS, _Invalid, _apply_bits, _bool_map, _book_language_codes
from .serializers import COVER_PREVIEW_EFFECTS, SIDEBAR_NOTICES, SIDEBAR_SECTIONS, THEME_PALETTES, serialize_user
from .. import calibre_db, config, constants, helper, kobo_sync_status, logger, magic_shelf, passwords, series_covers, \
    services, ub
from ..cw_babel import get_available_translations
from flask_babel import gettext as _
from ..cw_login import current_user
from ..string_helper import strip_whitespaces

log = logger.create()

_STRING_FIELDS = ("name", "email", "kindle_mail", "kindle_mail_subject", "locale", "default_language",
                  "current_password", "new_password", "hardcover_token")
_BOOL_FIELDS = ("auto_send_enabled", "allow_additional_ereader_emails", "kobo_only_shelves_sync",
                "kobo_sync_public_shelves")
_KOBO_TOKEN_TYPE = 1


def _kobo_enabled():
    # web.profile: feature_support['kobo'] and config.config_kobo_sync
    return bool(services.kobo) and bool(config.config_kobo_sync)


def _hardcover_supported():
    return bool(services.hardcover)


def _oauth_module():
    try:
        from .. import oauth_bb
    except ImportError:
        return None
    return oauth_bb


def _oauth_enabled():
    return _oauth_module() is not None and config.config_login_type == constants.LOGIN_OAUTH


def _kobo_token(user_id):
    return ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.user_id == user_id) \
        .filter(ub.RemoteAuthToken.token_type == _KOBO_TOKEN_TYPE).first()


def _oauth_providers(user):
    """Registered OAuth providers with this user's link state, as the classic /me page lists them."""
    if not _oauth_enabled():
        return []
    oauth_bb = _oauth_module()
    linked = set()
    try:
        linked = {str(entry.provider) for entry in ub.session.query(ub.OAuth).filter_by(user_id=user.id).all()}
    except Exception as ex:  # OAuth table missing when flask-dance is unavailable
        log.debug("OAuth status unavailable: %s", ex)
    providers = []
    for provider_id, name in oauth_bb.oauth_check.items():
        try:
            # The provider's own login route: with ?next=/<page> the flow comes back to the app.
            link_url = url_for(name + ".login")
        except BuildError:
            link_url = None
        providers.append({"id": str(provider_id), "name": name, "label": oauth_bb.provider_button_label(name),
                          "linked": str(provider_id) in linked,
                          "link_url": link_url})
    return providers


# ---------------------------------------------------------------------------
# Display preferences (classic /me: magic shelf order and visibility, OPDS root catalog)
# ---------------------------------------------------------------------------

_DISPLAY_FIELDS = ("magic_shelf_order_mode", "magic_shelf_order", "hidden_system_shelves",
                   "hidden_public_shelves", "opds_root_order", "opds_hidden_entries", "sidebar_order",
                   "series_cover", "home_page", "theme_palette", "cover_preview_fx", "sidebar_notices")

# #381: the page the app opens on. "books" is the library grid.
HOME_PAGES = ("books", "shelves") + tuple(
    "browse/" + k for k in ("authors", "series", "tags", "publishers", "languages", "ratings", "formats")) + tuple(
    "lists/" + k for k in ("hot", "rated", "discover", "read", "unread", "archived", "downloads"))


def user_home_page(user):
    page = (getattr(user, "view_settings", None) or {}).get("home_page")
    return page if page in HOME_PAGES else "books"


def _template_key(shelf):
    return next((key for key, template in magic_shelf.SYSTEM_SHELF_TEMPLATES.items()
                 if template["name"] == shelf.name), None)


def _accessible_magic_shelves(user):
    return ub.session.query(ub.MagicShelf).filter(
        ub.shelves_shown(ub.MagicShelf, user)).all()


def _hidden_rows(user):
    rows = ub.session.query(ub.HiddenMagicShelfTemplate).filter(
        ub.HiddenMagicShelfTemplate.user_id == user.id).all()
    return {r.template_key for r in rows if r.template_key}, {r.shelf_id for r in rows if r.shelf_id}


def serialize_display(user):
    from ..opds import OPDS_ROOT_ENTRY_DEFS, OPDS_ROOT_ORDER_DEFAULT, get_opds_hidden_entries_for_user, \
        get_opds_root_order_for_user
    settings = (user.view_settings or {}).get("magic_shelves", {})
    mode = settings.get("order_mode", magic_shelf.DEFAULT_MAGIC_SHELF_ORDER_MODE)
    if mode not in magic_shelf.MAGIC_SHELF_ORDER_MODES:
        mode = magic_shelf.DEFAULT_MAGIC_SHELF_ORDER_MODE
    hidden_keys, hidden_ids = _hidden_rows(user)
    shelves = []
    for shelf in _accessible_magic_shelves(user):
        own = shelf.user_id == user.id
        key = _template_key(shelf) if (shelf.is_system and own) else None
        if shelf.is_system and not own:
            continue  # other users' system shelves are never listed (see before_request)
        kind = "system" if key else ("own" if own else "public")
        hidden = (key in hidden_keys) if key else (not own and shelf.id in hidden_ids)
        shelves.append({"id": shelf.id, "name": magic_shelf.display_name(shelf), "icon": shelf.icon, "kind": kind,
                        "template_key": key, "hidden": hidden})
    shelves.sort(key=lambda s: (s["name"] or "").casefold())
    order = magic_shelf.normalize_magic_shelf_order(settings.get("order", []), [s["id"] for s in shelves])
    return {
        "magic_shelf_order_mode": mode,
        "magic_shelf_order_modes": sorted(magic_shelf.MAGIC_SHELF_ORDER_MODES),
        "magic_shelf_order": order,
        "magic_shelves": shelves,
        "opds_root_order": list(get_opds_root_order_for_user(user)),
        "opds_hidden_entries": sorted(get_opds_hidden_entries_for_user(user)),
        "opds_entries": [{"key": key, "label": _(OPDS_ROOT_ENTRY_DEFS[key]["title"])}
                         for key in OPDS_ROOT_ORDER_DEFAULT if key in OPDS_ROOT_ENTRY_DEFS],
        "series_cover": series_covers.user_strategy(user),
        "home_page": user_home_page(user),
        "series_cover_options": [{"key": key, "label": _(label)}
                                 for key, label in series_covers.SERIES_COVER_STRATEGIES],
    }


def _validate_display(user, data):
    from ..opds import OPDS_ROOT_ENTRY_DEFS
    if "magic_shelf_order_mode" in data and data["magic_shelf_order_mode"] not in magic_shelf.MAGIC_SHELF_ORDER_MODES:
        raise _Invalid("invalid_magic_shelf_order_mode", "Unknown magic shelf order mode")
    for key in ("magic_shelf_order", "hidden_public_shelves"):
        if key in data and (not isinstance(data[key], list) or
                            not all(isinstance(i, int) and not isinstance(i, bool) for i in data[key])):
            raise _Invalid("invalid_" + key, "{} must be a list of shelf ids".format(key))
    for key in ("hidden_system_shelves", "opds_root_order", "opds_hidden_entries", "sidebar_order"):
        if key in data and (not isinstance(data[key], list) or not all(isinstance(i, str) for i in data[key])):
            raise _Invalid("invalid_" + key, "{} must be a list of strings".format(key))
    if "home_page" in data and data["home_page"] not in HOME_PAGES:
        raise _Invalid("invalid_home_page", "Unknown home page")
    if "theme_palette" in data and data["theme_palette"] not in THEME_PALETTES:
        raise _Invalid("invalid_theme_palette", "Unknown theme palette")
    if "cover_preview_fx" in data and data["cover_preview_fx"] not in COVER_PREVIEW_EFFECTS:
        raise _Invalid("invalid_cover_preview_fx", "Unknown cover preview effect")
    if "sidebar_notices" in data and data["sidebar_notices"] not in SIDEBAR_NOTICES:
        raise _Invalid("invalid_sidebar_notices", "sidebar_notices must be one of: " + ", ".join(SIDEBAR_NOTICES))
    if "series_cover" in data and data["series_cover"] not in series_covers.VALID_COVER_STRATEGIES:
        raise _Invalid("invalid_series_cover", "Unknown series cover choice")
    if "sidebar_order" in data:
        unknown = set(data["sidebar_order"]) - set(SIDEBAR_SECTIONS)
        if unknown:
            raise _Invalid("invalid_sidebar_order", "Unknown sidebar section: {}".format(", ".join(sorted(unknown))))
    if "hidden_system_shelves" in data:
        unknown = set(data["hidden_system_shelves"]) - set(magic_shelf.SYSTEM_SHELF_TEMPLATES)
        if unknown:
            raise _Invalid("invalid_hidden_system_shelves", "Unknown system shelf: {}".format(", ".join(sorted(unknown))))
    for key in ("opds_root_order", "opds_hidden_entries"):
        if key in data:
            unknown = set(data[key]) - set(OPDS_ROOT_ENTRY_DEFS)
            if unknown:
                raise _Invalid("invalid_" + key, "Unknown OPDS entry: {}".format(", ".join(sorted(unknown))))


def _apply_display(user, data):
    """web.change_profile's magic shelf and OPDS handling, for the fields that were sent."""
    from ..opds import normalize_opds_root_order
    if not any(key in data for key in _DISPLAY_FIELDS):
        return
    settings = dict(user.view_settings or {})
    if "magic_shelf_order_mode" in data or "magic_shelf_order" in data:
        magic = dict(settings.get("magic_shelves", {}))
        if "magic_shelf_order_mode" in data:
            magic["order_mode"] = data["magic_shelf_order_mode"]
        if "magic_shelf_order" in data:
            accessible = {s.id for s in _accessible_magic_shelves(user)}
            order = [i for i in dict.fromkeys(data["magic_shelf_order"]) if i in accessible]
            if order:
                magic["order"] = order
            else:
                magic.pop("order", None)
        settings["magic_shelves"] = magic
    if "opds_root_order" in data or "opds_hidden_entries" in data:
        opds = dict(settings.get("opds", {}))
        if "opds_root_order" in data:
            if data["opds_root_order"]:
                opds["root_order"] = normalize_opds_root_order(data["opds_root_order"])
            else:
                opds.pop("root_order", None)
        if "opds_hidden_entries" in data:
            hidden = list(dict.fromkeys(data["opds_hidden_entries"]))
            if hidden:
                opds["hidden_entries"] = hidden
            else:
                opds.pop("hidden_entries", None)
        if opds:
            settings["opds"] = opds
        else:
            settings.pop("opds", None)
    if "sidebar_order" in data:
        order = list(dict.fromkeys(data["sidebar_order"]))
        if order and order != list(SIDEBAR_SECTIONS):
            settings["sidebar_order"] = order
        else:
            settings.pop("sidebar_order", None)  # [] or the default order: back to the default
    if "home_page" in data:
        if data["home_page"] == "books":
            settings.pop("home_page", None)
        else:
            settings["home_page"] = data["home_page"]
    if "theme_palette" in data:
        if data["theme_palette"] == "night":
            settings.pop("theme_palette", None)
        else:
            settings["theme_palette"] = data["theme_palette"]
    if "cover_preview_fx" in data:
        if data["cover_preview_fx"] == "scry":
            settings.pop("cover_preview_fx", None)
        else:
            settings["cover_preview_fx"] = data["cover_preview_fx"]
    if "sidebar_notices" in data:
        if data["sidebar_notices"] == "count":
            settings.pop("sidebar_notices", None)
        else:
            settings["sidebar_notices"] = data["sidebar_notices"]
    if "series_cover" in data:
        series = dict(settings.get("series", {}))
        series["cover_strategy"] = data["series_cover"]
        settings["series"] = series
    user.view_settings = settings
    hidden_keys, hidden_ids = _hidden_rows(user)
    if "hidden_system_shelves" in data:
        wanted = set(data["hidden_system_shelves"])
        for key in wanted - hidden_keys:
            ub.session.add(ub.HiddenMagicShelfTemplate(user_id=user.id, template_key=key))
        if hidden_keys - wanted:
            ub.session.query(ub.HiddenMagicShelfTemplate).filter(
                ub.HiddenMagicShelfTemplate.user_id == user.id,
                ub.HiddenMagicShelfTemplate.template_key.in_(hidden_keys - wanted)).delete(synchronize_session=False)
    if "hidden_public_shelves" in data:
        public_ids = {s.id for s in ub.session.query(ub.MagicShelf).filter(
            ub.shelves_shown(ub.MagicShelf, user), ub.MagicShelf.user_id != user.id,
            ub.MagicShelf.is_system == False).all()}  # noqa: E712
        wanted = set(data["hidden_public_shelves"]) & public_ids
        for shelf_id in wanted - hidden_ids:
            ub.session.add(ub.HiddenMagicShelfTemplate(user_id=user.id, shelf_id=shelf_id))
        if hidden_ids - wanted:
            ub.session.query(ub.HiddenMagicShelfTemplate).filter(
                ub.HiddenMagicShelfTemplate.user_id == user.id,
                ub.HiddenMagicShelfTemplate.shelf_id.in_(hidden_ids - wanted)).delete(synchronize_session=False)


def serialize_profile(user):
    data = serialize_user(user)
    data["profile"] = {
        "email": user.email or "",
        "kindle_mail": user.kindle_mail or "",
        "kindle_mail_subject": user.kindle_mail_subject or "",
        "locale": user.locale,
        "default_language": user.default_language,
        "auto_send_enabled": bool(user.auto_send_enabled),
        "allow_additional_ereader_emails": bool(user.allow_additional_ereader_emails),
        "sidebar": {key: bool(user.check_visibility(bit)) for key, bit in SIDEBAR_BITS.items()},
        "can_rename": bool(user.role_admin()),
        "can_change_password": bool(user.role_passwd() or user.role_admin()),
        "kobo_sync_enabled": _kobo_enabled(),
        "kobo_token_exists": _kobo_token(user.id) is not None,
        "kobo_only_shelves_sync": bool(user.kobo_only_shelves_sync),
        "kobo_sync_public_shelves": bool(user.kobo_sync_public_shelves),
        "hardcover_supported": _hardcover_supported(),
        "hardcover_token_set": bool(user.hardcover_token),
        "oauth_enabled": _oauth_enabled(),
        "oauth_providers": _oauth_providers(user),
        "display": serialize_display(user),
    }
    return data


def _own_user():
    """The editable ub.User for this session, or an error response."""
    if not current_user.is_authenticated or current_user.role_anonymous():
        return None, api_error("forbidden", "The Guest account has no profile to edit", 403)
    user = ub.session.query(ub.User).filter(ub.User.id == current_user.id).first()
    if user is None:
        return None, api_error("not_found", "User not found", 404)
    return user, None


@api_v1.route("/auth/me/profile")
def auth_me_profile():
    user, error = _own_user()
    if error:
        return error
    data = serialize_profile(user)
    data["options"] = {
        "locales": sorted(get_available_translations()),
        "languages": [{"code": lang.lang_code, "name": lang.name} for lang in calibre_db.speaking_language()],
    }
    return jsonify(data)


def _validate(user, data):
    for key in _STRING_FIELDS:
        if key in data and not isinstance(data[key], str):
            raise _Invalid("invalid_" + key, "{} must be a string".format(key))
    for key in _BOOL_FIELDS:
        if key in data and not isinstance(data[key], bool):
            raise _Invalid("invalid_" + key, "{} must be a boolean".format(key))
    sidebar = _bool_map("sidebar", data["sidebar"], SIDEBAR_BITS) if "sidebar" in data else {}
    _validate_display(user, data)
    if "name" in data and data["name"] != user.name:
        if not user.role_admin():
            raise _Invalid("forbidden", "Only administrators can change their user name", 403)
        if not strip_whitespaces(data["name"]):
            raise _Invalid("invalid_name", "A user name is required")
        if strip_whitespaces(data["name"]) == "Guest":
            raise _Invalid("invalid_name", "Guest Name can't be changed")
    if "locale" in data and data["locale"] not in get_available_translations():
        raise _Invalid("invalid_locale", "No Valid Locale Given")
    if "default_language" in data and data["default_language"] not in _book_language_codes():
        raise _Invalid("invalid_default_language", "No Valid Book Language Given")
    if "new_password" in data or "current_password" in data:
        if not (user.role_passwd() or user.role_admin()):
            raise _Invalid("forbidden", "You are not allowed to change your password", 403)
        if not data.get("new_password"):
            raise _Invalid("invalid_new_password", "A new password is required")
        if not passwords.matches(user, data.get("current_password") or ""):
            raise _Invalid("wrong_password", "The current password is wrong", 403)
    return sidebar


def _apply(user, data, sidebar):
    if "name" in data and data["name"] != user.name:
        try:
            user.name = helper.check_username(data["name"])
        except Exception as ex:
            raise _Invalid("name_taken", str(ex), 409)
    if "email" in data:
        try:
            new_email = helper.valid_email(data["email"])
        except Exception as ex:
            raise _Invalid("invalid_email", str(ex))
        if not new_email:
            raise _Invalid("invalid_email", "Email can't be empty and has to be a valid Email")
        if new_email != user.email:
            try:
                user.email = helper.check_email(new_email)
            except Exception as ex:
                raise _Invalid("email_taken", str(ex), 409)
    if "kindle_mail" in data:
        try:
            user.kindle_mail = helper.valid_email(data["kindle_mail"]) if data["kindle_mail"] else ""
        except Exception as ex:
            raise _Invalid("invalid_kindle_mail", str(ex))
    if "kindle_mail_subject" in data:
        user.kindle_mail_subject = strip_whitespaces(data["kindle_mail_subject"]) or ""
    if "locale" in data:
        user.locale = data["locale"]
    if "default_language" in data:
        user.default_language = data["default_language"]
    for key in ("auto_send_enabled", "allow_additional_ereader_emails"):
        if key in data:
            setattr(user, key, data[key])
    if "kobo_only_shelves_sync" in data:
        user.kobo_only_shelves_sync = int(data["kobo_only_shelves_sync"])
    if "kobo_sync_public_shelves" in data:
        old_public = user.kobo_sync_public_shelves or 0
        user.kobo_sync_public_shelves = int(data["kobo_sync_public_shelves"])
        kobo_sync_status.update_on_public_shelves_change(user.id, old_public, user.kobo_sync_public_shelves)
    if "hardcover_token" in data:
        # Same normalisation as web.change_profile; an empty value clears the token.
        token = strip_whitespaces(data["hardcover_token"].replace("Bearer ", "")) or None
        if token and ub.session.query(ub.User).filter(ub.User.hardcover_token == token,
                                                      ub.User.id != user.id).first():
            raise _Invalid("hardcover_token_taken", "This Hardcover token is already in use", 409)
        user.hardcover_token = token
    if sidebar:
        user.sidebar_view = _apply_bits(user.sidebar_view or 0, sidebar, SIDEBAR_BITS)
    _apply_display(user, data)
    if "new_password" in data:
        try:
            user.password = generate_password_hash(helper.valid_password(data["new_password"]))
        except Exception as ex:
            raise _Invalid("password_policy", str(ex))
        ub.end_other_sessions(user.id)


@api_v1.route("/auth/me", methods=["PATCH"])
def auth_me_update():
    user, error = _own_user()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return api_error("invalid_body", "Expected a JSON object", 400)
    old_kobo_state = user.kobo_only_shelves_sync or 0
    try:
        sidebar = _validate(user, data)
        _apply(user, data, sidebar)
        ub.session.commit()
        # 0 -> 1: archive the synced books and shelves that are no longer synced (web.change_profile)
        if old_kobo_state == 0 and user.kobo_only_shelves_sync == 1:
            kobo_sync_status.update_on_sync_shelfs(user.id)
    except _Invalid as inv:
        ub.session.rollback()
        return inv.response()
    except IntegrityError:
        ub.session.rollback()
        return api_error("email_taken", "An account already exists for this Email.", 409)
    except OperationalError as exc:
        ub.session.rollback()
        log.error("Database error: %s", exc)
        return api_error("database_error", "The change could not be saved", 500)
    log.debug("Profile updated via API for user %s", user.id)
    return jsonify(serialize_profile(user))


def _kobo_endpoint(token):
    """The api_endpoint line for the device, built like generate_kobo_auth_url.html, plus the
    localhost warning kobo_auth.generate_auth_token shows."""
    host_list = request.host.rsplit(':')
    host = ':'.join(host_list) if len(host_list) == 1 else ':'.join(host_list[0:-1])
    warning = None
    if host.startswith('127.') or host.lower() == 'localhost' or host.startswith('[::ffff:7f') or host == "[::1]":
        warning = "Please access Calibre-Web Automated from non localhost to get valid api_endpoint for kobo device"
    try:
        url = url_for("kobo.TopLevelEndpoint", auth_token=token, _external=True)
    except BuildError:
        url = None
    return url, warning


@api_v1.route("/auth/me/kobo-token")
def auth_me_kobo_token():
    user, error = _own_user()
    if error:
        return error
    return jsonify({"enabled": _kobo_enabled(), "exists": _kobo_token(user.id) is not None})


@api_v1.route("/auth/me/kobo-token", methods=["POST"])
def auth_me_kobo_token_create():
    user, error = _own_user()
    if error:
        return error
    if not _kobo_enabled():
        return api_error("kobo_disabled", "Kobo sync is not enabled on this server", 409)
    token = _kobo_token(user.id)
    created = False
    if token is None:
        token = ub.RemoteAuthToken()
        token.user_id = user.id
        token.expiration = datetime.max
        token.auth_token = hexlify(urandom(16)).decode("utf-8")
        token.token_type = _KOBO_TOKEN_TYPE
        ub.session.add(token)
        try:
            ub.session.commit()
        except OperationalError as exc:
            ub.session.rollback()
            log.error("Database error: %s", exc)
            return api_error("database_error", "The Kobo token could not be created", 500)
        created = True
    url, warning = _kobo_endpoint(token.auth_token)
    resp = jsonify({"enabled": True, "exists": True, "created": created, "token": token.auth_token,
                    "api_endpoint": url, "warning": warning})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@api_v1.route("/auth/me/kobo-token", methods=["DELETE"])
def auth_me_kobo_token_delete():
    user, error = _own_user()
    if error:
        return error
    deleted = ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.user_id == user.id) \
        .filter(ub.RemoteAuthToken.token_type == _KOBO_TOKEN_TYPE).delete()
    ub.session.commit()
    return jsonify({"enabled": _kobo_enabled(), "exists": False, "deleted": deleted})


@api_v1.route("/auth/me/kobo-full-sync", methods=["POST"])
def auth_me_kobo_full_sync():
    # admin.do_full_kobo_sync for the current user (classic /ajax/fullsync)
    user, error = _own_user()
    if error:
        return error
    count = ub.session.query(ub.KoboSyncedBooks).filter(ub.KoboSyncedBooks.user_id == user.id).delete()
    ub.session.query(ub.KoboSentBook).filter(ub.KoboSentBook.user_id == user.id).delete()
    ub.session.commit()
    log.info("%s Kobo sync entries deleted for user %s", count, user.id)
    return jsonify({"deleted": count})


@api_v1.route("/auth/me/oauth/<provider_id>", methods=["DELETE"])
def auth_me_oauth_unlink(provider_id):
    """oauth_bb.unlink_oauth without the flash/redirect."""
    user, error = _own_user()
    if error:
        return error
    if not _oauth_enabled():
        return api_error("oauth_disabled", "OAuth login is not enabled", 404)
    oauth_bb = _oauth_module()
    names = {str(key): name for key, name in oauth_bb.oauth_check.items()}
    if provider_id not in names:
        return api_error("not_found", "Unknown OAuth provider", 404)
    entry = ub.session.query(ub.OAuth).filter_by(provider=provider_id, user_id=user.id).first()
    if entry is None:
        return api_error("not_linked", "Not linked to this provider", 404)
    try:
        ub.session.delete(entry)
        ub.session.commit()
    except Exception as ex:
        log.error_or_exception(ex)
        ub.session.rollback()
        return api_error("unlink_failed", "Unlink failed", 500)
    oauth_bb.logout_oauth_user()
    log.info("Unlink to %s succeeded for user %s", names[provider_id], user.id)
    return jsonify(serialize_profile(user))
