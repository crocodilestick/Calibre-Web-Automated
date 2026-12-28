# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Metadata providers with a store per country (Amazon, Kobo). Each store added in
Settings > Metadata is a provider of its own, listed, ordered and switched like the others.

The stores are saved as one space-separated setting per site. A site's module knows its
stores as a dict and builds the providers with store_providers() in extra_providers(),
which cps/search_metadata.py calls on every provider reload."""

from .. import logger

log = logger.create()


def parse_stores(value, known):
    """A stores setting ("co.uk de it") as a list: known stores, in order, once each."""
    if isinstance(value, (list, tuple)):
        value = " ".join(str(v) for v in value)
    out = []
    for token in str(value or "").lower().replace(",", " ").split():
        if token in known and token not in out:
            out.append(token)
    return out


def saved_stores(setting, known, default=()):
    """The stores in cwa.db, or ``default`` when it can't be read."""
    try:
        from scripts.cwa_db import CWA_DB  # imported here to avoid circular imports
        return parse_stores(CWA_DB().cwa_settings.get(setting), known)
    except Exception as e:
        log.debug("Could not read %s: %s", setting, e)
        return list(default)


def store_provider_id(site, store):
    """"amazon", "co.uk" -> "amazon_co_uk"."""
    return "{}_{}".format(site, store.replace(".", "_").replace("-", "_"))


def store_providers(parser, site, stores, name_of):
    """One subclass of ``parser`` per store, with the store in its ``store`` attribute."""
    return [
        type("{}_{}".format(parser.__name__, store_provider_id(site, store)), (parser,), {
            "__name__": name_of(store),
            "__id__": store_provider_id(site, store),
            "store": store,
        })
        for store in stores
    ]
