# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Profile pictures, mirroring the classic CWA routes in cps/cwa_functions.py
(profile_pictures.user_profiles_json and set_profile_picture).

Storage is the same file the classic pages use: /config/user_profiles.json, a map of
username -> "data:image/png|jpeg;base64,..." URI. As in the classic UI any logged-in user
may read the pictures, and only admins may assign them (to anyone, themselves included).

GET    /avatars             {items: {username: data_uri}}
GET    /avatars/me          {name, image, can_edit}
PUT    /avatars/me          {image_data}   admin only
PUT    /avatars/<username>  {image_data}   admin only
DELETE /avatars/me | /avatars/<username>   admin only
"""

import base64
import json
import os
import tempfile
import threading

from flask import jsonify, request

from . import api_v1, api_error
from .. import logger, paths, ub
from ..cw_login import current_user

log = logger.create()

MAX_IMAGE_BYTES = 512000  # classic: "smaller than 500KB" decoded
_PREFIXES = ("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/jpg;base64,")
_lock = threading.Lock()


def _profiles_path():
    return paths.config_path("user_profiles.json")


def _read():
    try:
        with open(_profiles_path(), "r") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}


def _write(data):
    target = _profiles_path()
    folder = os.path.dirname(target)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".user_profiles.", suffix=".json")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=4)
        os.replace(tmp, target)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _validate(image_data):
    """The classic form's checks: a PNG/JPEG base64 data URI under 500KB decoded."""
    if not isinstance(image_data, str) or not image_data:
        return "image_data is required"
    if not image_data.startswith("data:image/"):
        return "Invalid image data format. Must be a valid image."
    if not image_data.startswith(_PREFIXES):
        return "Unsupported image type. Only PNG and JPEG are allowed."
    try:
        decoded = base64.b64decode(image_data.split(";base64,", 1)[1], validate=True)
    except Exception:
        return "Invalid Base64 image data."
    if not decoded:
        return "Invalid Base64 image data."
    if len(decoded) > MAX_IMAGE_BYTES:
        return "Image is too large. Please use an image smaller than 500KB."
    return None


def _logged_in():
    return current_user.is_authenticated and not current_user.is_anonymous


def _resolve(username):
    if username == "me":
        return current_user.name
    user = ub.session.query(ub.User).filter(ub.User.name == username).first()
    return user.name if user else None


@api_v1.route("/avatars")
def list_avatars():
    if not _logged_in():
        return api_error("unauthorized", "Authentication required", 401)
    try:
        return jsonify({"items": _read()})
    except Exception as ex:
        log.error("Error reading user_profiles.json: %s", ex)
        return api_error("read_failed", "Could not read profile pictures", 500)


@api_v1.route("/avatars/me")
def my_avatar():
    if not _logged_in():
        return jsonify({"name": None, "image": None, "can_edit": False})
    try:
        image = _read().get(current_user.name)
    except Exception as ex:
        log.error("Error reading user_profiles.json: %s", ex)
        image = None
    return jsonify({"name": current_user.name, "image": image, "can_edit": bool(current_user.role_admin())})


def _require_admin():
    if not _logged_in():
        return api_error("unauthorized", "Authentication required", 401)
    if not current_user.role_admin():
        return api_error("forbidden", "You must be an admin to manage profile pictures", 403)
    return None


@api_v1.route("/avatars/<username>", methods=["PUT"])
def set_avatar(username):
    denied = _require_admin()
    if denied:
        return denied
    name = _resolve(username)
    if not name:
        return api_error("not_found", "User not found", 404)
    body = request.get_json(silent=True)
    image_data = body.get("image_data") if isinstance(body, dict) else None
    problem = _validate(image_data)
    if problem:
        return api_error("invalid_image", problem, 400)
    try:
        with _lock:
            data = _read()
            data[name] = image_data
            _write(data)
    except Exception as ex:
        log.error("Exception while updating profile picture JSON: %s", ex)
        return api_error("write_failed", "Could not save the profile picture", 500)
    log.info("Profile picture updated for user: %s", name)
    return jsonify({"name": name, "image": image_data})


@api_v1.route("/avatars/<username>", methods=["DELETE"])
def delete_avatar(username):
    denied = _require_admin()
    if denied:
        return denied
    name = _resolve(username)
    if not name:
        return api_error("not_found", "User not found", 404)
    try:
        with _lock:
            data = _read()
            if data.pop(name, None) is not None:
                _write(data)
    except Exception as ex:
        log.error("Exception while removing profile picture: %s", ex)
        return api_error("write_failed", "Could not remove the profile picture", 500)
    return "", 204
