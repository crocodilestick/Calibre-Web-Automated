# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import re


def strip_whitespaces(text):
    return re.sub(r"(^[\s\u200B-\u200D\ufeff]+)|([\s\u200B-\u200D\ufeff]+$)","", text)



# Descriptors publishers append to a title ("The Sparrow: A Novel"). Only these
# generic tails are removed; a real subtitle stays.
_GENERIC_TITLE_TAIL_RE = re.compile(
    r"\s*(?:[:\-\u2013\u2014,]\s*|\(\s*|\[\s*)"
    r"(?:a|an)\s+(?:novel|memoir|novella|thriller|mystery)"
    r"(?:\s+in\s+stories)?\s*[)\]]?\s*$",
    re.IGNORECASE)


def strip_generic_title_tail(title):
    """'The Sparrow - A Novel' -> 'The Sparrow' (#991). Returns the title unchanged
    when nothing generic is appended or nothing would be left."""
    if not title:
        return title
    stripped = _GENERIC_TITLE_TAIL_RE.sub("", title).strip()
    return stripped or title
