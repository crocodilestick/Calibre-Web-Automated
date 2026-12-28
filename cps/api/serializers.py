# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Field names follow Calibre-Web NextGen's /api/v1 serializers
# (https://github.com/new-usemame/Calibre-Web-NextGen, GPL-3.0-or-later) so clients
# written against either fork need few changes.

"""JSON serializers for /api/v1. Pure functions, no DB access; the request is only
read for the path prefix (site_path)."""

import html
import re
from datetime import date, datetime

from flask import has_request_context, request

from .. import constants, logger, ub
from ..db import _ordered_authors
from ..clean_html import clean_string
from ..library import plugin_store

log = logger.create()

# Keys a client uses to hide sidebar entries the admin or user switched off; the same
# bits the classic sidebar and OPDS check with user.check_visibility().
SIDEBAR_VISIBILITY_BITS = {
    "author": constants.SIDEBAR_AUTHOR,
    "series": constants.SIDEBAR_SERIES,
    "category": constants.SIDEBAR_CATEGORY,
    "publisher": constants.SIDEBAR_PUBLISHER,
    "language": constants.SIDEBAR_LANGUAGE,
    "rating": constants.SIDEBAR_RATING,
    "format": constants.SIDEBAR_FORMAT,
    "hot": constants.SIDEBAR_HOT,
    "random": constants.SIDEBAR_RANDOM,
    "best_rated": constants.SIDEBAR_BEST_RATED,
    "read_and_unread": constants.SIDEBAR_READ_AND_UNREAD,
    "archived": constants.SIDEBAR_ARCHIVED,
    "download": constants.SIDEBAR_DOWNLOAD,
    "list": constants.SIDEBAR_LIST,
    "duplicates": constants.SIDEBAR_DUPLICATES,
}

READ_STATUS_NAMES = {
    ub.ReadBook.STATUS_UNREAD: "unread",
    ub.ReadBook.STATUS_FINISHED: "finished",
    ub.ReadBook.STATUS_IN_PROGRESS: "in_progress",
}


def read_status_name(value):
    """Map a ReadBook.read_status int, or a boolean read custom column, to a name."""
    if value is None or value is False:
        return "unread"
    if value is True:
        return "finished"
    return READ_STATUS_NAMES.get(value, "unread")


def iso_datetime(value):
    return value.isoformat() if isinstance(value, (datetime, date)) else None


def calibre_date(value):
    """Calibre stores 'no date' as year 101; report that as None."""
    if value is None or getattr(value, "year", 0) <= 101:
        return None
    return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()


def author_name(author):
    # Calibre escapes a comma inside one author's name as '|'.
    return author.name.replace("|", ",")


def site_path(path):
    """path on this server as the browser must ask for it, behind a proxy's prefix too."""
    return (request.script_root.rstrip("/") if has_request_context() else "") + path


def cover_url_for(book, resolution):
    """`/cover/<id>/<resolution>?c=<last_modified>`, or None when the book has no cover.

    The `c` parameter matches the classic templates' cache buster, so a replaced cover
    gets a new URL in both UIs.
    """
    if not getattr(book, "has_cover", 0):
        return None
    url = site_path(f"/cover/{book.id}/{resolution}")
    modified = getattr(book, "last_modified", None)
    return f"{url}?c={int(modified.timestamp())}" if isinstance(modified, datetime) else url


# Thumbnail heights are 255 * resolution (cps/tasks/thumbnail.py): 255, 510 and 1020 px.
# Covers sit in 2:3 boxes with object-fit: cover, so height decides sharpness and each
# thumbnail fills a box up to two thirds of its height wide. The web app sets `sizes` from
# the cover's measured width, so the browser picks the smallest thumbnail that stays sharp
# at any cover size and pixel density.
COVER_SRCSET_WIDTHS = (("sm", 170), ("md", 340), ("lg", 680))


def cover_srcset(book):
    if not getattr(book, "has_cover", 0):
        return None
    return ", ".join(f"{cover_url_for(book, res)} {w}w" for res, w in COVER_SRCSET_WIDTHS)


def serialize_pagination(pagination, items):
    """List envelope shared by every paged endpoint."""
    return {
        "items": items,
        "page": pagination.page,
        "per_page": pagination.per_page,
        "total": pagination.total_count,
        "pages": pagination.pages,
    }


# The web app's sidebar sections, in their default order. Each user may reorder them;
# the order lives in view_settings["sidebar_order"].
SIDEBAR_SECTIONS = ("browse", "reading", "shelves", "magic_shelves", "account")


def sidebar_order(user):
    """The user's section order: known keys as saved, then any they never placed, in default order."""
    saved = (getattr(user, "view_settings", None) or {}).get("sidebar_order") or []
    order = [key for key in dict.fromkeys(saved) if key in SIDEBAR_SECTIONS] if isinstance(saved, list) else []
    return order + [key for key in SIDEBAR_SECTIONS if key not in order]


# Night grounds a user may pick for the web app (frontend/src/lib/state/theme.svelte.ts).
# "night" is the default and is not stored.
THEME_PALETTES = ("night", "ink", "amethyst", "ember", "garnet", "oxblood", "walnut", "ebony")


def theme_palette(user):
    saved = (getattr(user, "view_settings", None) or {}).get("theme_palette")
    return saved if saved in THEME_PALETTES else "night"


# How a cover staged on the book edit page floats until Save
# (frontend/src/lib/book/cover-fx.ts). "scry" is the default and is not stored.
COVER_PREVIEW_EFFECTS = ("scry", "wane", "mist", "mist_wane", "echo", "off")


def cover_preview_fx(user):
    saved = (getattr(user, "view_settings", None) or {}).get("cover_preview_fx")
    return saved if saved in COVER_PREVIEW_EFFECTS else "scry"


# What the sidebar shows an admin when something waits in Review or Duplicates. "count" is the
# default and is not stored.
SIDEBAR_NOTICES = ("count", "dot", "off")


def sidebar_notices(user):
    saved = (getattr(user, "view_settings", None) or {}).get("sidebar_notices")
    return saved if saved in SIDEBAR_NOTICES else "count"


def _new_in_series(user):
    """How many announced next books in their series the user hasn't seen yet."""
    try:
        from .series_news import count_new
        return count_new(user)
    except Exception as ex:  # a notice is not worth failing /auth/me over
        log.warning("Could not count the news about series: %s", ex)
        return 0


def serialize_user(user):
    check = getattr(user, "check_visibility", None)
    return {
        "id": user.id,
        "name": user.name,
        "locale": user.locale,
        "anonymous": bool(user.role_anonymous()),
        "role": {
            "admin": bool(user.role_admin()),
            "upload": bool(user.role_upload()),
            "edit": bool(user.role_edit()),
            "download": bool(user.role_download()),
            "delete_books": bool(user.role_delete_books()),
            "edit_shelfs": bool(user.role_edit_shelfs()),
            "viewer": bool(user.role_viewer()),
            "passwd": bool(user.role_passwd()),
        },
        "sidebar": {key: bool(check(bit)) if callable(check) else True
                    for key, bit in SIDEBAR_VISIBILITY_BITS.items()},
        "sidebar_order": sidebar_order(user),
        "sidebar_notices": sidebar_notices(user),
        "series_news": _new_in_series(user),
        "theme_palette": theme_palette(user),
        "cover_preview_fx": cover_preview_fx(user),
        "features": serialize_features(user),
        "custom_columns": serialize_rule_columns(),
        "home_page": _home_page(user),
        "request_link": serialize_request_link(user),
    }


def serialize_request_link(user=None):
    """The sidebar's request button (#1297): {url, label, internal} or None.
    The admin's own link when set; otherwise CWA's request page, for users who may request
    from a download source or ask for a book by title. An internal url is a page of the app."""
    from .. import config
    from .admin import safe_request_url
    from .download_sources import may_ask
    from .upcoming import may_wait
    label = (getattr(config, "config_request_label", "") or "").strip() or "Request a book"
    url = safe_request_url(getattr(config, "config_request_url", "") or "")
    if url:
        return {"url": url, "label": label, "internal": False}
    if user is not None and may_ask(user):
        return {"url": "/search/sources", "label": label, "internal": True}
    if user is not None and may_wait(user):
        return {"url": "/upcoming", "label": label, "internal": True}
    return None


def _home_page(user):
    from .profile import user_home_page
    return user_home_page(user)


# Custom column datatypes a magic shelf rule can test (#974).
RULE_COLUMN_TYPES = ("text", "enumeration", "comments", "bool", "int", "float", "rating", "datetime")


def serialize_rule_columns():
    """The library's custom columns, for magic shelf rules and other per-column UI."""
    from .. import calibre_db, config
    try:
        columns = calibre_db.get_cc_columns(config, filter_config_custom_read=True)
    except Exception:  # noqa: BLE001 - no library yet
        return []
    out = []
    for c in columns:
        if c.datatype not in RULE_COLUMN_TYPES:
            continue
        entry = {"id": c.id, "name": c.name, "datatype": c.datatype, "is_multiple": bool(c.is_multiple)}
        if c.datatype == "enumeration":
            entry["enum_values"] = c.get_display_dict().get("enum_values") or []
        out.append(entry)
    return out


def _notice_on(setting):
    try:
        from cwa_db import CWA_DB
        return bool(CWA_DB().cwa_settings[setting])
    except Exception:  # a notice is not worth failing /auth/me over
        return False


def serialize_features(user=None):
    """Server features the client shows or hides controls for."""
    from .. import config, db, services
    from .download_sources import may_ask, may_download
    from .upcoming import may_wait
    from .web_stories import may_follow
    kobo = bool(services.kobo) and bool(config.config_kobo_sync)
    features = {
        "kobo_sync": kobo,
        "kobo_magic_shelves": kobo and bool(getattr(config, "config_kobo_sync_magic_shelves", False)),
        # calibre 9+ library with page counts (books_pages_link): page sorts and rules
        "page_counts": bool(db.HAS_PAGES_TABLE),
        # Read marks are kept here, not in a Calibre column, which only knows read and unread.
        "reading_status": not config.config_read_column,
        # True when this user may search download sources and request books from them.
        "download_sources": bool(user is not None and may_download(user)),
        # ...and may ask an admin for a book by title.
        "book_requests": bool(user is not None and may_ask(user)),
        # ...and may wait for a book that isn't out yet.
        "upcoming": bool(user is not None and may_wait(user)),
        # ...and may add web stories from a link (needs the FanFicFare plugin).
        "web_stories": bool(user is not None and may_follow(user)),
        # Ask people reading a translation to help correct it (CWA settings).
        "translation_notices": _notice_on("contribute_translations_notifications"),
        # Tell admins about new CWA versions (CWA settings).
        "update_notices": bool(user is not None and user.role_admin()
                               and _notice_on("cwa_update_notifications")),
        # False for a child's account: Duplicates and the Metadata manager are closed.
        "whole_library": user is None or not user.limited(),
    }
    return features


def serialize_book_list_item(book, read_status=None, archived=False, pages=None, progress=None):
    """`pages` is calibre 9's page count, or None when uncounted or unknown.

    `progress` is how far the user is into the book (0-100), or None when no reader
    has reported a place (see reading_progress.py)."""
    series = (getattr(book, "series", None) or [None])[0]
    status = read_status_name(read_status)
    return {
        "id": book.id,
        "title": book.title,
        "authors": [author_name(a) for a in _ordered_authors(book)],
        "series": series.name if series else None,
        "series_id": series.id if series else None,
        "series_index": book.series_index,
        "cover_url": cover_url_for(book, "sm"),
        "cover_srcset": cover_srcset(book),
        "formats": [d.format for d in (getattr(book, "data", None) or [])],
        "date_added": iso_datetime(getattr(book, "timestamp", None)),
        "last_modified": iso_datetime(getattr(book, "last_modified", None)),
        "read": status == "finished",
        "read_status": status,
        "archived": bool(archived),
        "pages": pages,
        "progress": progress,
    }


def serialize_rows(entries, pages=None, progress=None):
    """List items from fill_indexpage(..., join_archive_read=True) rows.

    Those rows are (Books, is_archived, read_status); plain Books objects are accepted too.
    `pages` maps book id to page count (see page_counts.py), `progress` maps book id
    to reading percentage (see reading_progress.py).
    """
    pages = pages or {}
    progress = progress or {}
    items = []
    for entry in entries:
        book = getattr(entry, "Books", None)
        if book is None:
            items.append(serialize_book_list_item(entry, pages=pages.get(entry.id),
                                                  progress=progress.get(entry.id)))
        else:
            items.append(serialize_book_list_item(book, read_status=entry[2], archived=entry[1],
                                                  pages=pages.get(book.id), progress=progress.get(book.id)))
    return items


def serialize_custom_columns(book, definitions):
    result = []
    for column in definitions or []:
        values = getattr(book, "custom_column_{}".format(column.id), None) or []
        if not isinstance(values, list):
            values = [values]
        if not values:
            continue
        serialized = []
        for entry in values:
            value = getattr(entry, "value", None)
            if column.datatype == "datetime":
                value = calibre_date(value)
            item = {"value": value}
            if column.datatype == "series":
                item["extra"] = getattr(entry, "extra", None)
            if column.datatype == "comments" and isinstance(value, str):
                item = {"value": None, "value_html": clean_string(value, book.id)}
            serialized.append(item)
        result.append({
            "id": column.id,
            "label": column.label,
            "name": column.name,
            "datatype": column.datatype,
            "is_multiple": bool(column.is_multiple),
            "values": serialized,
        })
    return result


def subtitle_column_id():
    from .. import config
    return getattr(config, "config_subtitle_column", 0) or None


def book_subtitle(book):
    """Plain-text value of the subtitle column chosen in View defaults (#1375), or None."""
    column = subtitle_column_id()
    values = getattr(book, "custom_column_{}".format(column), None) if column else None
    if not values:
        return None
    if not isinstance(values, list):
        values = [values]
    text = re.sub(r"<[^>]+>", " ", str(getattr(values[0], "value", None) or ""))
    return " ".join(html.unescape(text).split()) or None


def serialize_book_detail(book, read_status=None, archived=False, custom_column_definitions=None, shelf_ids=None,
                          format_origins=None):
    """Full detail. Callers set `.language_name` on each language for display names.

    `shelf_ids` lists the shelves visible to the viewer that hold the book (detail only).
    `format_origins` maps FORMAT -> the format CWA converted it from on import.
    """
    format_origins = format_origins or {}
    bid = book.id
    status = read_status_name(read_status)
    series = (getattr(book, "series", None) or [None])[0]
    ratings = getattr(book, "ratings", None) or []
    comments = getattr(book, "comments", None) or []

    identifiers = []
    for ident in getattr(book, "identifiers", None) or []:
        try:
            link = repr(ident)
        except Exception:
            link = None
        # Only real http(s) links; never a javascript: or data: URL from crafted metadata.
        url = link if link and link.startswith(("http://", "https://")) else None
        try:
            label = ident.format_type()
        except Exception:
            label = ident.type
        identifiers.append({"type": ident.type, "val": ident.val, "url": url, "label": label})

    formats = [{
        "format": d.format,
        "size_bytes": d.uncompressed_size,
        "download_url": site_path(f"/download/{bid}/{d.format.lower()}/{d.name}"),
        "read_url": site_path(f"/read/{bid}?format={d.format.lower()}"),
        "converted_from": format_origins.get((d.format or "").upper()),
        "plugin_reads": plugin_store.converts_from(d.format),
    } for d in getattr(book, "data", None) or []]

    cover = cover_url_for(book, "md")
    return {
        "id": bid,
        "title": book.title,
        "title_sort": getattr(book, "sort", None),
        "author_sort": getattr(book, "author_sort", None),
        "subtitle": book_subtitle(book),
        # Shown as the subtitle, so clients can leave it out of the other custom columns.
        "subtitle_column": subtitle_column_id(),
        "authors": [{"id": a.id, "name": author_name(a)} for a in _ordered_authors(book)],
        "series": {"id": series.id, "name": series.name} if series else None,
        "series_index": book.series_index,
        # Calibre stores 0-10 (half stars); None when unrated.
        "rating": ratings[0].rating if ratings else None,
        "cover_url": cover,
        "cover_srcset": cover_srcset(book),
        "pubdate": calibre_date(getattr(book, "pubdate", None)),
        "date_added": iso_datetime(getattr(book, "timestamp", None)),
        "last_modified": iso_datetime(getattr(book, "last_modified", None)),
        # Comments come from editors and metadata providers: always sanitized.
        "description_html": clean_string(comments[0].text, bid) if comments else None,
        "tags": [{"id": t.id, "name": t.name} for t in getattr(book, "tags", None) or []],
        "languages": [{"id": lang.lang_code, "name": getattr(lang, "language_name", None) or lang.lang_code}
                      for lang in getattr(book, "languages", None) or []],
        "publishers": [{"id": p.id, "name": p.name} for p in getattr(book, "publishers", None) or []],
        "identifiers": identifiers,
        "custom_columns": serialize_custom_columns(book, custom_column_definitions),
        "formats": formats,
        "read": status == "finished",
        "read_status": status,
        "archived": bool(archived),
        "shelf_ids": list(shelf_ids or []),
    }


def serialize_shelf(shelf, count, is_owner):
    return {
        "id": shelf.id,
        "name": shelf.name,
        "is_public": bool(shelf.is_public),
        "is_owner": bool(is_owner),
        "kobo_sync": bool(getattr(shelf, "kobo_sync", False)),
        "count": count,
    }
