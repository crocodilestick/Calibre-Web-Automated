# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Settings a metadata provider declares in its file (API keys, contact addresses,
options), edited from the wrench next to the provider in Settings > Metadata.

A provider lists its fields in ``settings_fields``::

    settings_fields = [
        {"key": "api_key", "label": "API key", "type": "password",
         "help": "Free key from example.org/account", "required": True},
        {"key": "region", "label": "Region", "type": "choice",
         "choices": [["eu", "Europe"], ["us", "Americas"]], "default": "eu"},
    ]

and reads a value with ``self.setting("api_key")``. Types: text, password, bool,
choice, number. Values live in <config>/metadata_providers/settings.json as
{provider_id: {key: value}}; a password is never sent back to the browser.

Built-in providers may also give ``env`` (an environment variable that is used while
nothing is saved) and ``config`` (an existing setting in the server configuration
the field reads and writes, so the value stays where other features look for it).
Community providers can't use ``config``.
"""

import json
import logging
import os
import re
import threading

from .. import logger

log = logger.create()

FIELD_TYPES = ("text", "password", "bool", "choice", "number")
MAX_TEXT = 2000
SETTINGS_FILE = "settings.json"

_lock = threading.Lock()
_cache = {"mtime": None, "data": {}}
# Values typed in the popup but not saved yet, used by "Test connection" for the
# duration of one search on this thread only.
_trial = threading.local()
TEST_QUERY = "Pride and Prejudice"


class SettingsError(ValueError):
    def __init__(self, code, message, field=None):
        super().__init__(message)
        self.code = code
        self.field = field


def _path():
    from .community_providers import providers_dir
    return os.path.join(providers_dir(), SETTINGS_FILE)


def _read_all():
    path = _path()
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return {}
    with _lock:
        if _cache["mtime"] == mtime:
            return _cache["data"]
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError) as exc:
        log.warning("Could not read metadata provider settings: %s", exc)
        data = {}
    with _lock:
        _cache["mtime"], _cache["data"] = mtime, data
    return data


def _write_all(data):
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)
    with _lock:
        _cache["mtime"] = None


def fields_of(provider):
    """The provider's declared fields, cleaned up; malformed ones are left out."""
    raw = getattr(provider, "settings_fields", None) or []
    community = bool(getattr(provider, "community", None))
    out, seen = [], set()
    if not isinstance(raw, (list, tuple)):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        key, kind = item.get("key"), item.get("type", "text")
        if not isinstance(key, str) or not key or key in seen or kind not in FIELD_TYPES:
            continue
        field = {
            "key": key,
            "label": str(item.get("label") or key),
            "type": kind,
            "help": str(item.get("help") or ""),
            "required": bool(item.get("required")),
            "recommended": bool(item.get("recommended")),
            "default": item.get("default"),
            "placeholder": str(item.get("placeholder") or ""),
        }
        if kind == "choice":
            choices = []
            for c in item.get("choices") or []:
                if isinstance(c, (list, tuple)) and len(c) == 2:
                    choices.append([str(c[0]), str(c[1])])
                elif isinstance(c, str):
                    choices.append([c, c])
            if not choices:
                continue
            field["choices"] = choices
        if isinstance(item.get("env"), str) and not community:
            field["env"] = item["env"]
        if isinstance(item.get("config"), str) and item["config"].startswith("config_") and not community:
            field["config"] = item["config"]
        seen.add(key)
        out.append(field)
    return out


def _config():
    from .. import config
    return config


def _stored(provider_id, field):
    if field.get("config"):
        value = getattr(_config(), field["config"], None)
        return value if value not in ("", None) else None
    return (_read_all().get(provider_id) or {}).get(field["key"])


def value(provider, key):
    """What the provider should use for key: the saved value, else the environment
    variable named in the field, else the field's default."""
    provider_id = getattr(provider, "__id__", "")
    trial = getattr(_trial, "values", None)
    for field in fields_of(provider):
        if field["key"] != key:
            continue
        if trial is not None and trial[0] == provider_id and key in trial[1]:
            stored = trial[1][key]
            if field.get("config"):
                # bound fields are read straight from config by their provider
                stored = stored if stored is not None else _stored(provider_id, field)
        else:
            stored = _stored(provider_id, field)
        if stored not in (None, ""):
            return stored
        if field.get("env") and os.environ.get(field["env"]):
            return os.environ[field["env"]]
        return field["default"]
    return None


def describe(provider):
    """Fields and current values for the settings popup. Passwords come back only as
    whether one is saved."""
    provider_id = getattr(provider, "__id__", "")
    fields = []
    for field in fields_of(provider):
        stored = _stored(provider_id, field)
        public = {k: v for k, v in field.items() if k != "config"}
        public["from_env"] = bool(stored in (None, "") and field.get("env") and os.environ.get(field["env"]))
        if field["type"] == "password":
            public["value"] = None
            public["is_set"] = stored not in (None, "")
        else:
            public["value"] = stored if stored is not None else field["default"]
        fields.append(public)
    return {
        "id": provider_id,
        "name": getattr(provider, "__name__", provider_id),
        "help": str(getattr(provider, "settings_help", "") or ""),
        "link": str(getattr(provider, "settings_link", "") or ""),
        "fields": fields,
        "setup": setup_state(provider),
    }


def _clean(field, raw):
    kind = field["type"]
    if raw is None:
        return None
    if kind == "bool":
        if not isinstance(raw, bool):
            raise SettingsError("bad_value", f"{field['label']} must be on or off", field["key"])
        return raw
    if kind == "number":
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise SettingsError("bad_value", f"{field['label']} must be a number", field["key"])
        return raw
    if not isinstance(raw, str):
        raise SettingsError("bad_value", f"{field['label']} must be text", field["key"])
    text = raw.strip()
    if len(text) > MAX_TEXT:
        raise SettingsError("bad_value", f"{field['label']} is too long", field["key"])
    if kind == "choice" and text and text not in [c[0] for c in field["choices"]]:
        raise SettingsError("bad_value", f"{field['label']} has no option {text}", field["key"])
    return text or None


def save(provider, values):
    """Save values ({key: value}) for provider. A password left out keeps the saved one;
    null clears a field. Unknown keys are refused."""
    if not isinstance(values, dict):
        raise SettingsError("bad_body", "Expected an object of settings")
    fields = {f["key"]: f for f in fields_of(provider)}
    unknown = [k for k in values if k not in fields]
    if unknown:
        raise SettingsError("unknown_field", f"{getattr(provider, '__name__', '')} has no setting {unknown[0]}", unknown[0])
    cleaned = {key: _clean(fields[key], raw) for key, raw in values.items()}
    provider_id = getattr(provider, "__id__", "")
    data = dict(_read_all())
    mine = dict(data.get(provider_id) or {})
    config_changes = {}
    for key, new in cleaned.items():
        field = fields[key]
        if field.get("config"):
            config_changes[field["config"]] = new
        elif new is None:
            mine.pop(key, None)
        else:
            mine[key] = new
    for key, field in fields.items():
        if field["required"] and not field.get("env"):
            have = cleaned[key] if key in cleaned else _stored(provider_id, field)
            if have in (None, ""):
                raise SettingsError("required", f"{field['label']} is required", key)
    if config_changes:
        cfg = _config()
        for attr, new in config_changes.items():
            setattr(cfg, attr, new)
        cfg.save()
    if mine:
        data[provider_id] = mine
    else:
        data.pop(provider_id, None)
    if data != _read_all():
        _write_all(data)
    return describe(provider)


def setup_state(provider):
    """'missing' when a required field has no value (the provider can't work),
    'recommended' when a recommended one is empty, else None."""
    state = None
    for field in fields_of(provider):
        if not (field["required"] or field["recommended"]):
            continue
        if value(provider, field["key"]) not in (None, ""):
            continue
        if field["required"]:
            return "missing"
        state = "recommended"
    return state


class _Warnings(logging.Handler):
    """Collects warnings logged on this thread while a test search runs, so a
    provider that logs an error and returns nothing can still say why."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.thread = threading.get_ident()
        self.messages = []

    def emit(self, record):
        if record.thread == self.thread and len(self.messages) < 5:
            try:
                self.messages.append(_scrub(record.getMessage()))
            except Exception:
                pass


_SECRET_IN_URL = re.compile(r"((?:api_?key|key|token|access_token)=)[^&\s]+", re.IGNORECASE)


def _scrub(text):
    return _SECRET_IN_URL.sub(r"\1***", text)


def _explain(messages):
    text = " ".join(messages[-2:])
    if " 401 " in f" {text} " or "Unauthorized" in text:
        return "The site refused the key or token (401). It may be wrong, expired or revoked."
    if " 403 " in f" {text} " or "Forbidden" in text:
        return "The site refused access (403). Check the key and its permissions."
    if " 429 " in f" {text} " or "Too Many Requests" in text:
        return "The site is rate limiting requests (429). Try again later or add your own key."
    return ""


def test(provider, values=None, query=TEST_QUERY):
    """Run one real search, with unsaved values from the popup if given. Returns
    {ok, count, seconds, message}. Works for any provider; one may define
    test_connection(self) -> (ok, message) to check something better."""
    import time
    provider_id = getattr(provider, "__id__", "")
    trial = {}
    if values:
        if not isinstance(values, dict):
            raise SettingsError("bad_body", "Expected an object of settings")
        fields = {f["key"]: f for f in fields_of(provider)}
        for key, raw in values.items():
            if key in fields:
                trial[key] = _clean(fields[key], raw)
    _trial.values = (provider_id, trial)
    config_backup = {}
    try:
        # a bound field (Hardcover) is read from the server config by the provider
        for key, new in trial.items():
            field = next(f for f in fields_of(provider) if f["key"] == key)
            if field.get("config") and new is not None:
                cfg = _config()
                config_backup[field["config"]] = getattr(cfg, field["config"], None)
                setattr(cfg, field["config"], new)
        started = time.monotonic()
        catcher = _Warnings()
        logging.getLogger().addHandler(catcher)
        custom = getattr(provider, "test_connection", None)
        was_active = getattr(provider, "active", True)
        provider.active = True
        try:
            if callable(custom):
                ok, message = custom()
                return {"ok": bool(ok), "count": None, "message": str(message),
                        "seconds": round(time.monotonic() - started, 1)}
            results = provider.search(query, "", "en") or []
        finally:
            provider.active = was_active
            logging.getLogger().removeHandler(catcher)
        seconds = round(time.monotonic() - started, 1)
        if results:
            first = getattr(results[0], "title", "") or ""
            return {"ok": True, "count": len(results), "seconds": seconds,
                    "message": f"Found {len(results)} result{'s' if len(results) != 1 else ''} for "
                               f"\u201c{query}\u201d in {seconds} s, first: {first}"}
        why = _explain(catcher.messages)
        logged = catcher.messages[-1] if catcher.messages else ""
        message = f"No results for \u201c{query}\u201d. " + (why or "Check the settings, or the site may be down.")
        if logged:
            message += f" The provider logged: {logged[:300]}"
        return {"ok": False, "count": 0, "seconds": seconds, "message": message}
    except Exception as exc:
        log.warning("Test search of %s failed: %s", provider_id, exc)
        return {"ok": False, "count": 0, "seconds": None,
                "message": f"The search failed: {type(exc).__name__}. The server log has details."}
    finally:
        _trial.values = None
        if config_backup:
            cfg = _config()
            for attr, old in config_backup.items():
                setattr(cfg, attr, old)


def forget(provider_id):
    """Drop the saved settings of a removed provider."""
    data = dict(_read_all())
    if data.pop(provider_id, None) is not None:
        _write_all(data)
