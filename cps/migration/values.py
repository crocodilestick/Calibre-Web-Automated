# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Small conversions the readers share. Standard library only."""

import re


def tag_name(name):
    """A comma separates tags in calibre, and in CWA's lists of allowed and denied ones."""
    return " ".join((name or "").replace(",", ";").split())


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fraction(percent):
    """0 to 100, as text, to 0 to 1."""
    return min(max((number(percent) or 0) / 100, 0), 1)


def is_bcrypt(password_hash):
    return bool(re.match(r"\$2[aby]\$\d\d\$.{53}$", password_hash or ""))


def highlight_color(value, known=None):
    """The one of CWA's five highlight colours that is nearest to #RRGGBB."""
    value = (value or "").strip().lower()
    if known and value in known:
        return known[value]
    if not re.match(r"#[0-9a-f]{6}$", value):
        return "yellow"
    red, green, blue = (int(value[i:i + 2], 16) for i in (1, 3, 5))
    high, low = max(red, green, blue), min(red, green, blue)
    if high - low < 24:
        return "yellow"   # a grey
    hue = {red: (green - blue) / (high - low) % 6, green: (blue - red) / (high - low) + 2,
           blue: (red - green) / (high - low) + 4}[high] * 60
    for end, color in ((25, "red"), (70, "yellow"), (165, "green"), (250, "blue"), (300, "violet")):
        if hue < end:
            return color
    return "red"


class NoRule(Exception):
    """CWA's magic shelves can't say this."""


def shelf_rule(field, operator, value, kind="string", widget="text"):
    """One rule of a magic shelf, as cps.magic_shelf keeps it."""
    return {"id": field, "field": field, "type": kind, "input": widget, "operator": operator, "value": value}
