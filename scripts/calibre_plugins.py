# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Helpers for user-supplied Calibre plugins during ingest.

CWA ships no DRM or ACSM plugin. These helpers only make the outcome of the
plugins a user registers visible: which plugins Calibre will load, why an
ACSM or DRM-protected file failed, and whether an EPUB is still locked.
Nothing here logs plugin settings, keys or full host paths.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib

# Encryption that does not stop a reader opening the book (font obfuscation).
_HARMLESS_ALGORITHMS = (
    "http://www.idpf.org/2008/embedding",
    "http://ns.adobe.com/pdf/enc#RC",
)


def calibre_config_dir() -> str:
    """The Calibre config dir ingest uses (it runs Calibre with HOME=/config).

    Assumes XDG_CONFIG_HOME is unset, as in the CWA image.
    """
    return os.environ.get("CALIBRE_CONFIG_DIRECTORY") or "/config/.config/calibre"


def plugins_feature_enabled() -> bool:
    """Opt-in (deploy level): let CWA install, register and change plugin code."""
    return os.environ.get("CWA_CALIBRE_PLUGINS", "").strip().lower() in ("1", "true", "yes", "on")


def reject_drm_enabled() -> bool:
    """Opt-in: refuse to import EPUBs that are still DRM-protected."""
    return os.environ.get("CWA_INGEST_REJECT_DRM", "").strip().lower() in ("1", "true", "yes", "on")


_MAX_MANIFEST_BYTES = 1024 * 1024


def _decode_xml(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    return raw.decode("utf-8", "replace")


def epub_drm_scheme(path: str) -> str | None:
    """Name the DRM on an EPUB, or None when it opens without a key.

    Only real content encryption counts; font obfuscation and a leftover
    rights.xml do not. Never raises: an unreadable file returns None so
    Calibre reports its own error.
    """
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "META-INF/encryption.xml" not in names:
                return None
            with z.open("META-INF/encryption.xml") as f:
                xml = _decode_xml(f.read(_MAX_MANIFEST_BYTES))
    except Exception:  # bad zip, bad deflate stream, encrypted zip, I/O error...
        return None
    xml = re.sub(r"<!--.*?-->", "", xml, flags=re.DOTALL)
    algorithms = re.findall(r"""<(?:\w+:)?(?:EncryptionMethod|Encryption)\b[^>]*\bAlgorithm\s*=\s*["']([^"']+)""", xml)
    if not any(not a.startswith(_HARMLESS_ALGORITHMS) for a in algorithms):
        return None
    if "META-INF/rights.xml" in names:
        return "Adobe ADEPT"
    if "META-INF/license.lcpl" in names:
        return "Readium LCP"
    if "META-INF/sinf.xml" in names:
        return "Apple FairPlay"
    return "unknown"


def explain_conversion_failure(input_format: str, stderr: str | None) -> str | None:
    """A plain-language reason for a failed ebook-convert, or None."""
    stderr = stderr or ""
    fmt = (input_format or "").lower()
    if "No plugin to handle input format" in stderr and fmt == "acsm":
        plugins, disabled = _registry(_read_customize())
        acsm = sorted(n for n in plugins if "acsm" in n.lower() and n not in disabled)
        if acsm:
            # Calibre reports the same error when an ACSM plugin is loaded but could not
            # fulfil the file, so don't claim it is missing.
            return (f"ACSM files are Adobe loan tokens, not books. The registered plugin "
                    f"{', '.join(acsm)} did not turn this one into a book; its own message is "
                    "above. With ACSM Input (DeACSM) this usually means it has no working "
                    "ByteBooks/Adobe authorization, or the loan expired or was already "
                    "downloaded with another authorization.")
        return ("ACSM files are Adobe loan tokens, not books. Calibre found no loaded plugin "
                "that can fulfil them. Register an ACSM plugin in the Calibre config CWA uses "
                f"({calibre_config_dir()}, plugins/ plus customize.py.json) and restart; "
                "the startup log lists the plugins CWA found.")
    if "DRMError" in stderr:
        return ("The book is DRM-protected and no registered plugin removed the DRM. CWA does "
                "not remove DRM itself; readers such as KOReader cannot open this file.")
    return None


def plugin_registration_report(config_dir: str | None = None) -> list[str]:
    """Describe which user plugins Calibre will load. Empty if none are set up."""
    config_dir = config_dir or calibre_config_dir()
    plugins_dir = os.path.join(config_dir, "plugins")
    try:
        zips = sorted(f[:-4] for f in os.listdir(plugins_dir) if f.lower().endswith(".zip"))
    except OSError:
        zips = []
    customize = os.path.join(config_dir, "customize.py.json")
    try:
        with open(customize, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("plugins", {}), dict):
        return ["[calibre-plugins] WARN: customize.py.json could not be read; Calibre will load no user plugins."]
    if not zips and not data:
        return []
    plugins, disabled = _registry(data)
    registered = sorted(plugins)
    lines = [f"[calibre-plugins] Calibre config dir: {config_dir}"]
    for name in registered:
        on_disk = name in zips
        state = "disabled" if name in disabled else ("enabled" if on_disk else "MISSING zip")
        lines.append(f"[calibre-plugins]   {name}: {state}")
    unregistered = [z for z in zips if z not in registered]
    if unregistered:
        lines.append("[calibre-plugins] WARN: not registered, Calibre will not load: "
                     + ", ".join(unregistered)
                     + ". Copy customize.py.json from your desktop Calibre, or run "
                       "'docker exec -u abc -e HOME=/config <container> calibre-customize -a <zip>'.")
    return lines


# --- plugin management (used by startup sync and the admin page) -------------

MAX_PLUGIN_ZIP_BYTES = 50 * 1024 * 1024
_LIST_SCRIPT = """
import json
from calibre.customize.ui import initialized_plugins, is_disabled, config
names = set(config['plugins'])
out = []
for p in initialized_plugins():
    if p.name in names:
        v = p.version
        out.append(dict(name=p.name, version='.'.join(map(str, v)) if isinstance(v, (tuple, list)) else str(v), type=p.type,
                        description=p.description or '', enabled=not is_disabled(p),
                        file_types=sorted(getattr(p, 'file_types', None) or [])))
print('CWA_PLUGINS_JSON' + json.dumps(out))
"""


_IMPORT_SCRIPT = """
import os, shutil
from calibre.customize.ui import run_plugins_on_import
src, dst = os.environ['CWA_IMPORT_SRC'], os.environ['CWA_IMPORT_DST']
out = run_plugins_on_import(src)
if out and os.path.abspath(out) != os.path.abspath(src):
    shutil.copyfile(out, dst)
    print('CWA_IMPORT_CHANGED')
else:
    print('CWA_IMPORT_UNCHANGED')
"""


def run_import_plugins(src: str, dst: str, env: dict | None = None, timeout: int = 300) -> bool:
    """Run Calibre's on-import file type plugins (DeDRM and the like) on src.

    calibredb add does this on import, but EPUBs bound for kepubify never pass through
    Calibre. Returns True if a plugin produced a new file, which is written to dst.
    Calibre's output goes to stderr so the plugins' own messages reach the log.
    """
    env = dict(env if env is not None else calibre_env())
    env.update(CWA_IMPORT_SRC=src, CWA_IMPORT_DST=dst)
    try:
        result = subprocess.run(["calibre-debug", "-c", _IMPORT_SCRIPT], env=env, capture_output=True,
                                text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"Calibre's import plugins could not run: {type(e).__name__}", file=sys.stderr)
        return False
    lines = (result.stdout or "").splitlines()
    for line in lines:
        if not line.startswith("CWA_IMPORT_"):
            print(line, file=sys.stderr)
    if result.stderr:
        sys.stderr.write(result.stderr)
    return result.returncode == 0 and "CWA_IMPORT_CHANGED" in lines and os.path.isfile(dst)


class PluginError(Exception):
    """A plugin action failed; the message is safe to show an admin."""


def calibre_env(config_dir: str | None = None) -> dict:
    """Environment that pins Calibre to the config dir ingest uses, whoever runs it."""
    env = os.environ.copy()
    env["CALIBRE_CONFIG_DIRECTORY"] = config_dir or calibre_config_dir()
    # A copied desktop config may set another UI language; the output parsed here is English.
    env["CALIBRE_OVERRIDE_LANG"] = "en"
    return env


def _run(args: list[str], config_dir: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, env=calibre_env(config_dir), capture_output=True, text=True,
                              errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise PluginError(f"{args[0]} could not run: {type(e).__name__}") from e


def _read_customize(config_dir: str | None = None) -> dict:
    path = os.path.join(config_dir or calibre_config_dir(), "customize.py.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _set_value(data: dict, key: str) -> set:
    value = data.get(key)
    items = value.get("__value__") if isinstance(value, dict) else None
    return {x for x in items if isinstance(x, str)} if isinstance(items, list) else set()


def _registry(data: dict) -> tuple[dict, set]:
    """(name -> stored zip path, effectively disabled names) from customize.py.json data."""
    plugins = data.get("plugins")
    plugins = {k: v for k, v in plugins.items() if isinstance(k, str)} if isinstance(plugins, dict) else {}
    disabled = _set_value(data, "disabled_plugins") - _set_value(data, "enabled_plugins")
    return plugins, disabled


def registered_plugin_names(config_dir: str | None = None) -> list[str]:
    return sorted(_registry(_read_customize(config_dir))[0])


def list_user_plugins(config_dir: str | None = None) -> list[dict]:
    """User-installed plugins as Calibre loads them. Never includes plugin settings.

    Registered plugins Calibre could not load are listed with load_error=True.
    """
    plugins, disabled = _registry(_read_customize(config_dir))
    if not plugins:
        return []
    loaded = None
    result = _run(["calibre-debug", "-c", _LIST_SCRIPT], config_dir)
    for line in (result.stdout or "").splitlines():
        if line.startswith("CWA_PLUGINS_JSON"):
            try:
                loaded = json.loads(line[len("CWA_PLUGINS_JSON"):])
            except ValueError:
                loaded = None
    loaded = [p for p in (loaded or []) if isinstance(p, dict) and p.get("name") in plugins]
    seen = {p["name"] for p in loaded}
    loaded += [dict(name=n, version="", type="", description="", enabled=n not in disabled, file_types=[],
                    load_error=True) for n in sorted(plugins) if n not in seen]
    return sorted(loaded, key=lambda p: p["name"].lower())


def _require_registered(name: str, config_dir: str | None) -> None:
    if name not in registered_plugin_names(config_dir):
        raise PluginError("No user plugin with that name is installed.")


def set_plugin_enabled(name: str, enabled: bool, config_dir: str | None = None) -> None:
    _require_registered(name, config_dir)
    flag = "--enable-plugin" if enabled else "--disable-plugin"
    # "--opt=value" so a name starting with "-" is never read as an option.
    if _run(["calibre-customize", f"{flag}={name}"], config_dir).returncode != 0:
        raise PluginError("Calibre could not change the plugin's state.")


def _inside(path: str, directory: str) -> bool:
    path, directory = os.path.realpath(path), os.path.realpath(directory)
    return os.path.commonpath([path, directory]) == directory


def remove_plugin(name: str, config_dir: str | None = None) -> None:
    """Unregister a plugin. Calibre also deletes plugins/<name>.zip and the zip path
    stored in the registry, so refuse when that path is outside the plugins folder."""
    config_dir = config_dir or calibre_config_dir()
    plugins, _ = _registry(_read_customize(config_dir))
    if name not in plugins:
        raise PluginError("No user plugin with that name is installed.")
    stored = plugins[name]
    if isinstance(stored, str) and os.path.lexists(stored) and \
            not _inside(stored, os.path.join(config_dir, "plugins")):
        raise PluginError("This plugin's file is outside the plugins folder, so CWA will not delete it. "
                          "Remove it with desktop Calibre or edit customize.py.json.")
    result = _run(["calibre-customize", f"--remove-plugin={name}"], config_dir)
    if result.returncode != 0 or name in registered_plugin_names(config_dir):
        raise PluginError("Calibre could not remove the plugin.")


def validate_plugin_zip(path: str) -> None:
    """Cheap checks before handing a zip to Calibre (which runs its code)."""
    if os.path.getsize(path) > MAX_PLUGIN_ZIP_BYTES:
        raise PluginError("Plugin file is too large.")
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if sum(i.file_size for i in infos) > 4 * MAX_PLUGIN_ZIP_BYTES:
                raise PluginError("Plugin file is too large.")
            names = [i.filename.replace("\\", "/") for i in infos]
            if any(n.startswith("/") or ".." in n.split("/") for n in names):
                raise PluginError("Plugin zip contains unsafe paths.")
            if "__init__.py" not in names:
                raise PluginError("Not a Calibre plugin: no __init__.py at the top of the zip.")
            if z.testzip() is not None:
                raise PluginError("Plugin file is corrupt.")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, NotImplementedError,
            zlib.error, EOFError) as e:
        raise PluginError("Plugin file is not a readable zip.") from e


def plugin_name_of(path: str) -> str:
    """The name a plugin zip declares, learnt by installing it into a throwaway
    Calibre config, so the real config is untouched and no output is parsed."""
    validate_plugin_zip(path)
    with tempfile.TemporaryDirectory() as scratch:
        _run(["calibre-customize", "-a", path], scratch)
        names = registered_plugin_names(scratch)
    if len(names) != 1:
        raise PluginError("Calibre could not load the plugin; check that it suits this Calibre version.")
    return names[0]


def install_plugin_zip(path: str, config_dir: str | None = None) -> str:
    """Register a plugin zip with Calibre (new or upgrade); returns the plugin's name.

    Calibre copies it to plugins/<name>.zip, so the source may be anywhere.
    """
    name = plugin_name_of(path)
    result = _run(["calibre-customize", "-a", path], config_dir)
    if result.returncode != 0 or name not in registered_plugin_names(config_dir):
        raise PluginError("Calibre could not install the plugin; check that it suits this Calibre version.")
    return name


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sync_dropped_plugins(config_dir: str | None = None) -> list[str]:
    """Register plugin zips dropped into plugins/ that Calibre does not know yet.

    Opt-in (CWA_CALIBRE_PLUGINS). Calibre stores each plugin as plugins/<name>.zip;
    when a dropped file had another name, the identical original is removed so it
    is not registered again on the next start. A drop that would replace a
    different plugins/<name>.zip is skipped, never installed over it. Returns log lines.
    """
    if not plugins_feature_enabled():
        return []
    config_dir = config_dir or calibre_config_dir()
    plugins_dir = os.path.join(config_dir, "plugins")
    registered = set(registered_plugin_names(config_dir))
    try:
        dropped = sorted(f for f in os.listdir(plugins_dir)
                         if f.lower().endswith(".zip") and f[:-4] not in registered)
    except OSError:
        return []
    lines, claimed = [], {}
    for filename in dropped:
        src = os.path.join(plugins_dir, filename)
        try:
            name = plugin_name_of(src)
            canonical = os.path.join(plugins_dir, f"{name}.zip")
            is_canonical = os.path.lexists(canonical) and os.path.samefile(canonical, src)
            if name in claimed or (os.path.lexists(canonical) and not is_canonical
                                   and _sha256(canonical) != _sha256(src)):
                lines.append(f"[calibre-plugins] WARN: Not registering {filename}: it is the plugin {name}, "
                             f"which another file in the plugins folder also provides. Keep one and restart.")
                continue
            claimed[name] = filename
            # Install from a temp copy (Calibre may write over src); restore src if that fails.
            with tempfile.TemporaryDirectory() as tmp:
                staged = os.path.join(tmp, "plugin.zip")
                shutil.copyfile(src, staged)
                try:
                    install_plugin_zip(staged, config_dir)
                except PluginError:
                    if is_canonical and _sha256(src) != _sha256(staged):
                        shutil.copyfile(staged, src)
                    raise
            if not is_canonical and not os.path.islink(src) and os.path.exists(canonical) \
                    and _sha256(canonical) == _sha256(src):
                os.remove(src)
            lines.append(f"[calibre-plugins] Registered {name} from {filename}")
        except PluginError as e:
            lines.append(f"[calibre-plugins] WARN: Could not register {filename}: {e}")
        except OSError as e:
            lines.append(f"[calibre-plugins] WARN: Could not register {filename}: {type(e).__name__}")
    return lines


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--sync"]:
        args = args[1:]
        for line in sync_dropped_plugins(args[0] if args else None):
            print(line, flush=True)
    for line in plugin_registration_report(args[0] if args else None):
        print(line, flush=True)
