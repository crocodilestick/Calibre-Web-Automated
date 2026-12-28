# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What every download source adapter offers CWA."""


class DownloadSource:
    """One configured source. Subclasses set the class attributes and implement the calls.

    ``settings`` is the stored source (id, kind, name, url, options, info) plus ``key``.
    """

    kind = ""
    label = ""
    description = ""
    # Fields the admin form shows for this kind: url, key.
    fields = ("url", "key")
    # Example address for the admin form.
    url_hint = ""
    # Whether delivered files come without a .cwa.json manifest, so CWA finds the imported book
    # by title and author instead.
    matches_by_title = False
    # Whether search() lists books that may have no file yet, so only releases() says what there is.
    has_releases = False

    def __init__(self, settings):
        self.settings = settings
        self.id = settings.get("id")
        self.name = settings.get("name") or self.label
        self.options = settings.get("options") if isinstance(settings.get("options"), dict) else {}

    # Status is asked while somebody waits for a page, so a source that hangs must not take long.
    status_timeout = (5, 10)

    def test(self):
        """{reachable, key_valid, ready, detail, info}; ``info`` is stored with the source:
        {name, version, kinds, scopes, options: [{key, label, type, default, help}], notice}."""
        raise NotImplementedError

    def search(self, query, kind="ebooks", page=1, scope="both"):
        """{items: [raw rows], found: int | None, has_more: bool}. Rows go through clean_item()."""
        raise NotImplementedError

    def releases(self, item, kind="ebooks"):
        """With has_releases: the files of ``item`` there are, best first: [{id, title, authors,
        format, language, size, availability, raw}]. ``raw`` goes back to request() as ``release``."""
        raise NotImplementedError

    def request(self, item, client_ref, requested_by, kind="ebooks", **kwargs):
        """Ask the source to fetch ``item`` (a cleaned search row). {remote_id, duplicate, message}.
        With has_releases, ``release`` names the file to fetch; without it the source picks one,
        or raises SourceError "pick_file" when no file is clearly this book."""
        raise NotImplementedError

    def status(self, client_ref, remote_id):
        """{state, progress, eta_seconds, error, files} with a state from REMOTE_STATES, or None when the
        source no longer knows the request."""
        raise NotImplementedError

    def cancel(self, client_ref, remote_id):
        """Stop a request. True when nothing will arrive any more, False when it was already
        delivered, None when the source can't be told to stop."""
        return None
