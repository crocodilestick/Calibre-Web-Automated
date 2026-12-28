# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Moving in from another book server: its books, accounts, shelves and reading data.

* model.py     what a book server holds, in one shape
* values.py    small conversions the readers share
* grimmory.py  reads a dump of Grimmory's database into that shape
* bookorbit.py the same for BookOrbit
* importer.py  puts it into CWA: it plans first, then adds what isn't there yet
* store.py     the move under way: its file in the config folder, and one move at a time

A new app needs a reader with recognises(path) and read(path) -> model.Source, a line in
READERS and one in the web app (frontend/src/lib/components/admin/MoveInSection.svelte).
"""

from . import bookorbit, grimmory
from .model import SourceError

READERS = (grimmory, bookorbit)


def read(path):
    """The dump as a model.Source, whichever app it is from. Raises SourceError."""
    for reader in READERS:
        if reader.recognises(path):
            return reader.read(path)
    raise SourceError("This isn't a database dump CWA can read.", "not_a_dump")
