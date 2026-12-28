# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import importlib
import importlib.util
import inspect
import os
import sys
import threading

from cps.services.Metadata import Metadata
from . import constants, logger, web_server

log = logger.create()

try:
    from dataclasses import asdict
except ImportError:
    log.info('*** "dataclasses" is needed for calibre-web automated to run. Please install it using pip: "pip install dataclasses" ***')
    print('*** "dataclasses" is needed for calibre-web automated to run. Please install it using pip: "pip install dataclasses" ***')
    web_server.stop(True)
    sys.exit(6)

meta_dir = os.path.join(constants.BASE_DIR, "cps", "metadata_provider")
COMMUNITY_PACKAGE = "cps_community_metadata_provider"


def _builtin_modules():
    modules = []
    for f in sorted(os.listdir(meta_dir)):
        if os.path.isfile(os.path.join(meta_dir, f)) and f.endswith(".py") and not f.endswith("__init__.py"):
            a = os.path.basename(f)[:-3]
            try:
                modules.append(importlib.import_module("cps.metadata_provider." + a))
            except (IndentationError, SyntaxError) as e:
                log.error("Syntax error for metadata source: {} - {}".format(a, e))
            except ImportError as e:
                log.debug("Import error for metadata source: {} - {}".format(a, e))
    return modules


_community_seen = [None]  # what the community folder held at the last load


def _community_fingerprint():
    from .services import community_providers
    out = []
    for provider_id, path in community_providers.installed_files().items():
        try:
            out.append((provider_id, os.stat(path).st_mtime_ns))
        except OSError:
            pass
    return tuple(out)


def _community_modules():
    """Providers installed from the community list (or dropped in by hand) in
    <config>/metadata_providers. Loaded fresh on every reload, so an update or removal
    takes effect without a restart."""
    from .services import community_providers
    modules = []
    builtin = community_providers.builtin_ids()
    for name in [m for m in list(sys.modules) if m.startswith(COMMUNITY_PACKAGE + ".")]:
        del sys.modules[name]
    _community_seen[0] = _community_fingerprint()
    for provider_id, path in community_providers.installed_files().items():
        if provider_id in builtin:
            log.warning("Community metadata provider %s has the name of a built-in one; skipped", provider_id)
            continue
        module_name = f"{COMMUNITY_PACKAGE}.{provider_id}"
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            module.__cwa_community_id__ = provider_id
            modules.append(module)
        except Exception as e:  # a broken community file must never stop CWA
            sys.modules.pop(module_name, None)
            log.error("Could not load community metadata provider %s: %s", provider_id, e)
    return modules


def list_classes(modules):
    classes = list()
    seen = set()
    for module in modules:
        community = getattr(module, "__cwa_community_id__", None)
        members = inspect.getmembers(module)
        extra = getattr(module, "extra_providers", None) if not community else None
        if callable(extra):  # e.g. one Amazon provider per store added in the settings
            try:
                members += [(cls.__name__, cls) for cls in extra()]
            except Exception as e:
                log.error("Extra metadata providers of %s failed: %s", module.__name__, e)
        for name, obj in members:
            if (
                inspect.isclass(obj)
                and name != "Metadata"
                and issubclass(obj, Metadata)
                and not obj.__dict__.get("_template")  # a parser others are made from
            ):
                try:
                    instance = obj()
                except Exception as e:
                    log.error("Metadata provider %s could not start: %s", name, e)
                    continue
                if instance.__id__ in seen:
                    log.warning("Metadata provider id %s is used twice; %s skipped", instance.__id__, name)
                    continue
                seen.add(instance.__id__)
                instance.community = community
                classes.append(instance)
    return classes


def _load_all():
    try:
        community = _community_modules()
    except Exception as e:
        log.error("Could not load community metadata providers: %s", e)
        community = []
    found = list_classes(_builtin_modules() + community)
    # Alphabetises the list of Metadata providers
    found.sort(key=lambda x: x.__class__.__name__)
    return found


_reload_lock = threading.Lock()


def reload_providers():
    """Rebuild the provider list in place: other modules hold a reference to cl."""
    from .services import community_providers, generation
    with _reload_lock:
        value = generation.current(community_providers.GENERATION)
        cl[:] = _load_all()
        generation.mark_seen(community_providers.GENERATION, value)
    log.info("Metadata providers loaded: %d", len(cl))


def refresh_if_changed(check_folder=False):
    """Catch up when a provider was installed or removed in another process. With
    check_folder, also when a file was dropped into the folder by hand."""
    try:
        from .services import community_providers, generation
        if generation.behind(community_providers.GENERATION) is not None:
            reload_providers()
        elif check_folder and _community_fingerprint() != _community_seen[0]:
            reload_providers()
    except Exception as e:
        log.error("Could not refresh metadata providers: %s", e)


def _initial_load():
    from .services import community_providers, generation
    generation.mark_seen(community_providers.GENERATION)
    return _load_all()


cl = _initial_load()


# Helper to load global provider enablement map from CWA settings
def _get_global_provider_enabled_map() -> dict:
    try:
        # Import here to avoid circular import issues and keep startup fast
        sys.path.insert(1, '/app/calibre-web-automated/scripts/')
        from cwa_db import CWA_DB  # type: ignore
        cwa_db = CWA_DB()
        settings = cwa_db.get_cwa_settings()

        if not settings:
            log.warning("Could not get CWA settings for provider enabled map")
            return {}

        from cps.cwa_functions import parse_metadata_providers_enabled
        return parse_metadata_providers_enabled(
            settings.get('metadata_providers_enabled', '{}')
        )
    except Exception as e:
        # On any failure, treat as all enabled (empty dict = all default to enabled)
        log.warning(f"Error loading provider enabled map: {e}")
        return {}
