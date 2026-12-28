# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

# custom jinja filters

from markupsafe import Markup
import mimetypes
import re

from flask import Blueprint

from . import logger

jinjia = Blueprint('jinjia', __name__)
log = logger.create()


# The OPDS feed names each format by its own type. Python maps .kepub to EPUB, so the
# feed listed a book's KEPUB as a second EPUB and readers like KOReader offered (and
# catalog sync fetched) both. Only the feed uses this filter.
_FEED_TYPES = {'kepub': 'application/kepub+zip'}


@jinjia.app_template_filter('mimetype')
def mimetype_filter(val):
    return _FEED_TYPES.get(val) or mimetypes.types_map.get('.' + val, 'application/octet-stream')


_BLOCK_END = re.compile(r'<br\s*/?>|</(?:p|div|li|h[1-6]|blockquote|tr)\s*>', re.IGNORECASE)


@jinjia.app_template_filter('plaintext')
def plaintext_filter(html):
    """Book comments as plain text for an OPDS summary: striptags alone ran paragraphs
    together ("...EditionThe Adventures"), so block ends become spaces first."""
    return Markup(_BLOCK_END.sub(' ', html or '')).striptags()


@jinjia.app_template_filter('formatfloat')
def formatfloat(value, decimals=1):
    # Handle None and empty string cases
    if value is None or (isinstance(value, str) and value.strip() == ''):
        return ''
    
    try:
        # Convert to float if it's a string (series_index is stored as String in DB)
        float_value = float(value) if isinstance(value, str) else value
        formated_value = ('{0:.' + str(decimals) + 'f}').format(float_value)
        # Remove trailing zeros and unnecessary decimal point
        formated_value = formated_value.rstrip('0').rstrip('.')
        return formated_value
    except (ValueError, TypeError) as e:
        # If conversion fails, log the error and return empty string for safety
        log.debug(f'formatfloat filter error: Cannot convert value "{value}" to float: {e}')
        return ''
