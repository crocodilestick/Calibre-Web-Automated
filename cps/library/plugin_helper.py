# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Manages calibre's plugins with calibre's own code.

Runs under calibre's Python (``calibre-debug -e plugin_helper.py -- <request file>
<reply file>``), so it must not import cps. cps/library/plugin_store.py writes the JSON
request and reads the JSON reply; plugins may print whatever they like in between.

Requests: {"op": "sync"}, {"op": "add", "paths": [...]}, {"op": "remove", "name": ...},
{"op": "update", "name": ..., "enabled": bool, "customization": str},
{"op": "import", "books": [{"path", "out"}]}, {"op": "fetch", "url": ..., "path": ...,
"limit": bytes}. Every op but the last two replies with the plugin list as it stands afterwards.

calibre-debug puts this file's folder on sys.path, and calibre loads plugins as the package
``calibre_plugins``: nothing in cps/library may be called calibre_plugins.py.
"""

import json
import os
import shutil
import sys
import traceback

# calibre-debug -e put this folder first on sys.path. Take it off before calibre loads any
# plugin: a plugin that imports its own top-level modules would get ours instead. DeDRM's
# prefs.py does "from __init__ import PLUGIN_NAME" and found cps/library/__init__.py, so it
# failed on every encrypted EPUB.
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:] = [p for p in sys.path if os.path.abspath(p or os.curdir) != _HERE]


def _last_line(exc):
    text = "".join(traceback.format_exception_only(type(exc), exc)).strip()
    return text.splitlines()[-1][:500] if text else type(exc).__name__


def _overrides(plugin, base, method):
    return getattr(type(plugin), method, None) is not getattr(base, method, None)


def _version(plugin):
    return ".".join(str(x) for x in plugin.version)


def _describe(plugin):
    """What one loaded plugin does, in the terms CWA cares about."""
    from calibre.customize import FileTypePlugin, MetadataReaderPlugin, MetadataWriterPlugin, Plugin
    from calibre.customize.conversion import InputFormatPlugin, OutputFormatPlugin
    from calibre.customize.ui import is_disabled, plugin_customization

    types = sorted(str(t).lower() for t in (getattr(plugin, "file_types", None) or ()))
    runs, import_types = [], []
    if isinstance(plugin, FileTypePlugin):
        if plugin.on_import:
            runs.append("import")
            import_types = types
        if plugin.on_preprocess or plugin.on_postprocess:
            runs.append("convert")
        if plugin.on_postimport or _overrides(plugin, FileTypePlugin, "postadd"):
            runs.append("added")
    elif isinstance(plugin, InputFormatPlugin):
        runs.append("input")
    elif isinstance(plugin, OutputFormatPlugin):
        runs.append("output")
        types = [str(plugin.file_type).lower()] if getattr(plugin, "file_type", None) else []
    elif isinstance(plugin, (MetadataReaderPlugin, MetadataWriterPlugin)):
        runs.append("metadata")
    try:
        help_text = plugin.customization_help() if plugin.is_customizable() else None
    except Exception:
        help_text = None
    return {
        "name": plugin.name, "version": _version(plugin), "author": str(plugin.author or ""),
        "description": str(plugin.description or ""), "kind": str(plugin.type or ""),
        "enabled": not is_disabled(plugin), "file_types": types, "runs": runs,
        "import_types": import_types,
        # calibre calls postadd for every book, whatever its format
        "after_every_import": isinstance(plugin, FileTypePlugin) and _overrides(plugin, FileTypePlugin, "postadd"),
        "after_import_types": types if isinstance(plugin, FileTypePlugin) and plugin.on_postimport else [],
        "customization": plugin_customization(plugin) or "",
        "customization_help": str(help_text) if help_text else None,
        "desktop_settings": bool(runs) and _overrides(plugin, Plugin, "config_widget"),
        "error": None,
    }


def _broken(name, error):
    return {"name": name, "version": "", "author": "", "description": "", "kind": "", "enabled": False,
            "file_types": [], "runs": [], "import_types": [], "after_every_import": False,
            "after_import_types": [], "customization": "", "customization_help": None,
            "desktop_settings": False, "error": error}


def _plugin_file(ui, name, stored):
    own = os.path.join(ui.plugin_dir, name + ".zip")
    return own if os.path.exists(own) else stored


def overview(ui):
    loaded = {p.name: p for p in ui.initialized_plugins()}
    plugins = []
    for name, stored in sorted(ui.config["plugins"].items(), key=lambda kv: kv[0].lower()):
        path = _plugin_file(ui, name, stored)
        if name in ui.BLACKLISTED_PLUGINS:
            plugins.append(_broken(name, "calibre blocks this plugin"))
        elif name in loaded:
            plugins.append(_describe(loaded[name]))
        elif not os.path.exists(path):
            plugins.append(_broken(name, "Its zip file is missing from the plugins folder"))
        else:
            try:
                ui.initialize_plugin(ui.load_plugin(path), path, ui.PluginInstallationType.EXTERNAL)
                error = "calibre did not load it"
            except BaseException as exc:
                error = _last_line(exc)
            plugins.append(_broken(name, error))
    return plugins


def _add(ui, path):
    """Install one plugin zip. Returns its name. A zip already in the plugins folder is
    renamed to calibre's own naming; in a read-only folder it is used where it is."""
    plugin = ui.load_plugin(path)
    try:
        ui.add_plugin(path)
    except PermissionError:
        _register_in_place(ui, plugin.name, path)
        return plugin.name
    except OSError as exc:
        import errno
        if exc.errno != errno.EROFS:
            raise
        _register_in_place(ui, plugin.name, path)
        return plugin.name
    own = os.path.join(ui.plugin_dir, plugin.name + ".zip")
    if os.path.dirname(os.path.realpath(path)) == os.path.realpath(ui.plugin_dir) and \
            os.path.realpath(path) != os.path.realpath(own):
        try:
            os.remove(path)
        except OSError:
            pass
    return plugin.name


def _register_in_place(ui, name, path):
    plugins = ui.config["plugins"]
    plugins[name] = path
    ui.config["plugins"] = plugins
    ui.initialize_plugins()


def sync(ui):
    """Register zips somebody copied into the plugins folder. calibre itself only loads
    plugins listed in customize.py.json, so such a copy did nothing."""
    problems = []
    registered = ui.config["plugins"]
    known = {os.path.realpath(_plugin_file(ui, n, p)) for n, p in registered.items()}
    try:
        names = sorted(os.listdir(ui.plugin_dir))
    except OSError:
        names = []
    for fname in names:
        path = os.path.join(ui.plugin_dir, fname)
        if not fname.lower().endswith(".zip") or fname.startswith(".") or not os.path.isfile(path) \
                or os.path.realpath(path) in known:
            continue
        try:
            # add_plugin deletes <Name>.zip before copying the new one over it, so a zip
            # already named that way is registered where it is.
            name = ui.load_plugin(path).name
            if fname == name + ".zip":
                if name in ui.builtin_names:
                    raise ui.NameConflict(f"A builtin plugin with the name {name!r} already exists")
                _register_in_place(ui, name, path)
            else:
                _add(ui, path)
        except BaseException as exc:
            problems.append({"file": fname, "error": _last_line(exc)})
    return problems


def run_import(ui, path, out):
    """Run the import plugins the way calibre does when a book is added. Replies with the
    file to import: ``path`` itself when no plugin made another one."""
    ran = []
    before = os.path.splitext(path)[1].lower().lstrip(".")
    for plugin in ui.plugins_for_ft(before, "import"):
        ran.append(plugin.name)
    result = ui.run_plugins_on_import(path) if ran else path
    if os.path.realpath(result) != os.path.realpath(path):
        ext = os.path.splitext(result)[1].lower() or os.path.splitext(path)[1].lower()
        os.makedirs(out, exist_ok=True)
        target = os.path.join(out, os.path.splitext(os.path.basename(path))[0] + ext)
        shutil.copyfile(result, target)
        result = target
    return {"path": result, "plugins": ran}


def fetch(url, path, limit):
    """Download from calibre's server, whose certificate only calibre's own CA vouches for."""
    from calibre.utils.https import get_https_resource_securely
    data = get_https_resource_securely(url, timeout=30)
    if len(data) > limit:
        return {"error": "the download is larger than expected"}
    with open(path, "wb") as fh:
        fh.write(data)
    return {}


def handle(request):
    op = request["op"]
    if op == "fetch":
        return fetch(request["url"], request["path"], request["limit"])
    from calibre.customize import ui
    if op == "import":
        done = []
        for book in request["books"]:
            try:
                done.append(run_import(ui, book["path"], book["out"]))
            except Exception as exc:
                traceback.print_exc()
                done.append({"error": _last_line(exc)})
        return {"books": done}
    reply = {"problems": [], "added": []}
    if op == "add":
        for path in request["paths"]:
            try:
                reply["added"].append(_add(ui, path))
            except BaseException as exc:
                reply["problems"].append({"file": os.path.basename(path), "error": _last_line(exc)})
    elif op == "remove":
        path = _plugin_file(ui, request["name"], ui.config["plugins"].get(request["name"], ""))
        if not ui.remove_plugin(request["name"]):
            return {"error": "not_installed"}
        if path and os.path.exists(path):
            reply["problems"].append({"file": os.path.basename(path), "error": "The plugins folder is read-only, "
                                      "so the zip is still there and will be registered again"})
    elif op == "update":
        plugin = ui.find_plugin(request["name"])
        if request["name"] not in ui.config["plugins"] or plugin is None:
            return {"error": "not_installed"}
        if request.get("customization") is not None:
            ui.customize_plugin(plugin, request["customization"])
        if request.get("enabled") is not None:
            (ui.enable_plugin if request["enabled"] else ui.disable_plugin)(plugin)
    if op != "remove":
        reply["problems"] += sync(ui)
    reply["plugins"] = overview(ui)
    return reply


def main(argv):
    request_path, reply_path = argv[-2:]
    with open(request_path, encoding="utf-8") as fh:
        request = json.load(fh)
    try:
        reply = handle(request)
    except Exception as exc:
        traceback.print_exc()
        reply = {"error": _last_line(exc)}
    with open(reply_path, "w", encoding="utf-8") as fh:
        json.dump(reply, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
