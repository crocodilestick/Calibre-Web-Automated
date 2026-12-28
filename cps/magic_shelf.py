# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import re
from html import escape

from flask_babel import gettext as _

from . import db, ub, logger
from .cw_login import current_user
from sqlalchemy import and_, or_, not_, false, select, union_all
from sqlalchemy.sql.elements import False_
from sqlalchemy.sql.expression import func
from sqlalchemy.exc import SQLAlchemyError
from datetime import datetime, timedelta, timezone

from .magic_shelf_icons import LINE_ICONS, TINTS
from .shown_rating import shown_rating

log = logger.create()

MAGIC_SHELF_ORDER_MODES = {
    'manual',
    'name_asc',
    'name_desc',
    'book_count_desc',
    'book_count_asc',
    'created_desc',
    'created_asc',
    'modified_desc',
    'modified_asc',
}

DEFAULT_MAGIC_SHELF_ORDER_MODE = 'name_asc'


# A magic shelf icon is an emoji, a legacy glyphicon class, or one of the Night Shelf
# line icons written "ns:<id>" or "ns:<id>:<tint>".
LINE_ICON_PREFIX = "ns:"


def parse_line_icon(icon):
    """(id, tint or None) for a valid line icon value, else None."""
    if not isinstance(icon, str) or not icon.startswith(LINE_ICON_PREFIX):
        return None
    parts = icon[len(LINE_ICON_PREFIX):].split(":")
    if len(parts) > 2 or parts[0] not in LINE_ICONS:
        return None
    tint = parts[1] if len(parts) == 2 else None
    if tint is not None and tint not in TINTS:
        return None
    return parts[0], tint


def normalize_magic_shelf_order(order_list, available_ids):
    """Normalize a magic shelf order list, appending missing IDs.

    Args:
        order_list: Iterable of shelf IDs (int/str).
        available_ids: Iterable of available shelf IDs (int).

    Returns:
        list[int]: Ordered IDs containing all available IDs exactly once.
    """
    normalized = []
    seen = set()
    available_set = set(available_ids or [])

    for item in order_list or []:
        try:
            shelf_id = int(item)
        except (TypeError, ValueError):
            continue
        if shelf_id in available_set and shelf_id not in seen:
            normalized.append(shelf_id)
            seen.add(shelf_id)

    for shelf_id in available_ids or []:
        if shelf_id not in seen:
            normalized.append(shelf_id)
            seen.add(shelf_id)

    return normalized


def sort_magic_shelves_for_user(shelves, user):
    """Sort magic shelves for a user based on view settings."""
    settings = (getattr(user, 'view_settings', None) or {}).get('magic_shelves', {})
    order_mode = settings.get('order_mode', DEFAULT_MAGIC_SHELF_ORDER_MODE)
    if order_mode not in MAGIC_SHELF_ORDER_MODES:
        order_mode = DEFAULT_MAGIC_SHELF_ORDER_MODE

    if order_mode == 'manual':
        available_ids = [s.id for s in shelves]
        order_list = settings.get('order', [])
        normalized = normalize_magic_shelf_order(order_list, available_ids)
        index = {shelf_id: idx for idx, shelf_id in enumerate(normalized)}
        shelves.sort(key=lambda s: index.get(s.id, len(index)))
        return

    if order_mode == 'name_desc':
        shelves.sort(key=lambda s: (display_name(s) or "").casefold(), reverse=True)
        return

    if order_mode == 'book_count_desc':
        shelves.sort(key=lambda s: int(getattr(s, 'book_count', 0) or 0), reverse=True)
        return

    if order_mode == 'book_count_asc':
        shelves.sort(key=lambda s: int(getattr(s, 'book_count', 0) or 0))
        return

    if order_mode == 'created_desc':
        min_date = datetime.min.replace(tzinfo=timezone.utc)
        shelves.sort(key=lambda s: s.created or min_date, reverse=True)
        return

    if order_mode == 'created_asc':
        max_date = datetime.max.replace(tzinfo=timezone.utc)
        shelves.sort(key=lambda s: s.created or max_date)
        return

    if order_mode == 'modified_desc':
        min_date = datetime.min.replace(tzinfo=timezone.utc)
        shelves.sort(key=lambda s: s.last_modified or min_date, reverse=True)
        return

    if order_mode == 'modified_asc':
        max_date = datetime.max.replace(tzinfo=timezone.utc)
        shelves.sort(key=lambda s: s.last_modified or max_date)
        return

    # Default: name ascending
    shelves.sort(key=lambda s: (display_name(s) or "").casefold())


def display_name(shelf):
    """A shelf's name for people. A built-in shelf that still has its own name is shown in the
    reader's language; the stored name stays English, because it is what finds its template."""
    if not shelf.is_system:
        return shelf.name
    return {
        'Recently Added': _('Recently Added'),
        'Highly Rated': _('Highly Rated'),
        'Currently Reading': _('Currently Reading'),
        'Yet to Read': _('Yet to Read'),
        'Recent Publications': _('Recent Publications'),
    }.get(shelf.name, shelf.name)

# System Magic Shelf Templates
# These are pre-built shelves that can be created for users as examples/templates
SYSTEM_SHELF_TEMPLATES = {
    'recently_added': {
        'name': 'Recently Added',
        'icon': '⏰',
        'description': 'Books added to your library in the last 30 days',
        'rules': {
            'condition': 'AND',
            'rules': [
                {
                    'id': 'timestamp',
                    'field': 'timestamp',
                    'type': 'date',
                    'input': 'text',
                    'operator': 'newer_than',
                    'value': '30'
                }
            ]
        }
    },
    'highly_rated': {
        'name': 'Highly Rated',
        'icon': '⭐',
        'description': 'Books with a rating of 8 or higher',
        'rules': {
            'condition': 'AND',
            'rules': [
                {
                    'id': 'rating',
                    'field': 'rating',
                    'type': 'integer',
                    'input': 'select',
                    'operator': 'greater_or_equal',
                    'value': 8
                }
            ]
        }
    },
    # 'no_cover': {
    #     'name': 'Books Without Covers',
    #     'icon': '🗒️',
    #     'description': 'Books that are missing cover images',
    #     'rules': {
    #         'condition': 'AND',
    #         'rules': [
    #             {
    #                 'id': 'has_cover',
    #                 'field': 'has_cover',
    #                 'type': 'boolean',
    #                 'input': 'radio',
    #                 'operator': 'equal',
    #                 'value': 0
    #             }
    #         ]
    #     }
    # },
    'currently_reading': {
        'name': 'Currently Reading',
        'icon': '📖',
        'description': 'Books you are currently reading (synced via KOSync/Kobo)',
        'rules': {
            'condition': 'AND',
            'rules': [{
                'id': 'read_status',
                'field': 'read_status',
                'type': 'integer',
                'input': 'radio',
                'operator': 'equal',
                'value': 2  # STATUS_IN_PROGRESS
            }]
        }
    },
    'yet_to_read': {
        'name': 'Yet to Read',
        'icon': '📚',
        'description': 'Books you haven\'t read yet',
        'rules': {
            'condition': 'AND',
            'rules': [{
                'id': 'read_status',
                'field': 'read_status',
                'type': 'integer',
                'input': 'radio',
                'operator': 'equal',
                'value': 0  # Just check for unread
            }]
        }
    },
    'recent_publications': {
        'name': 'Recent Publications',
        'icon': '🌱',
        'description': 'Books published in the last 2 years',
        'rules': {
            'condition': 'AND',
            'rules': [
                {
                    'id': 'pubdate',
                    'field': 'pubdate',
                    'type': 'date',
                    'input': 'text',
                    'operator': 'newer_than',
                    'value': '730'
                }
            ]
        }
    },
    # 'series_incomplete': {
    #     'name': 'Incomplete Series',
    #     'icon': '📚',
    #     'description': 'Books that are part of a series',
    #     'rules': {
    #         'condition': 'AND',
    #         'rules': [
    #             {
    #                 'id': 'series',
    #                 'field': 'series',
    #                 'type': 'string',
    #                 'input': 'text',
    #                 'operator': 'is_not_empty',
    #                 'value': None
    #             }
    #         ]
    #     }
    # }

}

# Mapping from UI field names to database models and columns
FIELD_MAP = {
    'title': (db.Books, 'title'),
    'author': (db.Authors, 'name'),
    'tag': (db.Tags, 'name'),
    'series': (db.Series, 'name'),
    'publisher': (db.Publishers, 'name'),
    'rating': (db.Ratings, 'rating'),
    'language': (db.Languages, 'lang_code'),
    'pubdate': (db.Books, 'pubdate'),
    'timestamp': (db.Books, 'timestamp'),
    'last_modified': (db.Books, 'last_modified'),
    'has_cover': (db.Books, 'has_cover'),
    'series_index': (db.Books, 'series_index'),
    'comments': (db.Comments, 'text'),  # Fixed: Points to actual text column, not relationship
    'read_status': ('custom_column', 'read_status'),  # Special handling - uses config.config_read_column
    'hardcover_id': ('identifier', 'hardcover-id'),  # Special handling - checks Identifiers table
    'format': (db.Data, 'format'),  # File formats (EPUB, PDF, ...) via the data table
    'file_size': (db.Data, 'uncompressed_size'),  # in MB, of any of the book's files
}
# About what the shelf's owner did with the book.
PERSONAL_FIELDS = {'my_rating', 'progress', 'finished', 'last_read'}
OTHER_FIELDS = {'shelf', 'pages'} | PERSONAL_FIELDS

# Mapping from UI operators to SQLAlchemy functions/operators
OPERATOR_MAP = {
    # 'equals': lambda col, val: col == val,  # Not used by QueryBuilder
    'equal': lambda col, val: col == val,
    # 'not_equals': lambda col, val: col != val,  # Not used by QueryBuilder
    'not_equal': lambda col, val: col != val,
    'less': lambda col, val: col < val,
    # 'less_than': lambda col, val: col < val,  # Not used by QueryBuilder
    'less_or_equal': lambda col, val: col <= val,
    # 'less_than_equal_to': lambda col, val: col <= val,  # Not used by QueryBuilder
    'greater': lambda col, val: col > val,
    # 'greater_than': lambda col, val: col > val,  # Not used by QueryBuilder
    'greater_or_equal': lambda col, val: col >= val,
    # 'greater_than_equal_to': lambda col, val: col >= val,  # Not used by QueryBuilder
    'between': lambda col, val: col.between(*val) if isinstance(val, (list, tuple)) and len(val) == 2 else None,
    'not_between': lambda col, val: ~col.between(*val) if isinstance(val, (list, tuple)) and len(val) == 2 else None,
    'contains': lambda col, val: db.text_matches(col, str(val)) if val is not None else None,
    'not_contains': lambda col, val: ~db.text_matches(col, str(val)) if val is not None else None,
    'begins_with': lambda col, val: db.text_matches(col, str(val), start="") if val is not None else None,
    'not_begins_with': lambda col, val: ~db.text_matches(col, str(val), start="") if val is not None else None,
    'starts_with': lambda col, val: db.text_matches(col, str(val), start="") if val is not None else None,  # QueryBuilder emits 'begins_with', but keep for legacy
    'ends_with': lambda col, val: db.text_matches(col, str(val), end="") if val is not None else None,
    'not_ends_with': lambda col, val: ~db.text_matches(col, str(val), end="") if val is not None else None,
    'is_empty': lambda col, val: col == None,
    'is_not_empty': lambda col, val: col != None,
    'is_null': lambda col, val: col == None,
    'is_not_null': lambda col, val: col != None,
    'in': lambda col, val: col.in_(val if isinstance(val, list) else [val]),
    'not_in': lambda col, val: ~col.in_(val if isinstance(val, list) else [val]),
}

RELATIONSHIP_MAP = {
    'author': 'authors',
    'tag': 'tags',
    'series': 'series',
    'publisher': 'publishers',
    'rating': 'ratings',
    'language': 'languages',
    'comments': 'comments',  # For description field - requires join to Comments table
    'format': 'data',
    'file_size': 'data',
}

DATE_FIELDS = {'pubdate', 'timestamp', 'last_modified'}
NO_PUBDATE = '0101-12-31'   # calibre keeps a day in the year 101 for a book without a date
VALUELESS_OPERATORS = {'is_empty', 'is_null', 'is_not_empty', 'is_not_null'}
NUMBER_OPERATORS = {'equal', 'not_equal', 'less', 'less_or_equal', 'greater', 'greater_or_equal'}
DATE_RULE_OPERATORS = {'older_than': 'less', 'newer_than': 'greater', 'equal': 'equal'}


def resolve_date_rule_value(value):
    """Resolve a YYYY-MM-DD date or nonnegative day count against today in UTC."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError('Expected a date or a whole number of days')
    value = str(value).strip()
    if re.fullmatch(r'[0-9]+', value):
        return (datetime.now(timezone.utc).date() - timedelta(days=int(value))).isoformat()
    if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        return datetime.strptime(value, '%Y-%m-%d').date().isoformat()
    raise ValueError('Expected YYYY-MM-DD or a nonnegative whole number of days')


_CC_TEXT_TYPES = ('text', 'enumeration', 'comments')
_CC_NUMBER_TYPES = ('int', 'float', 'rating')


def _related(relationship, condition=None):
    """Books with a related row (tag, format, custom column value, ...) that meets the condition.

    What relationship.any(condition) selects, as an IN on the table that names the book: SQLite
    reads that once per query, and the EXISTS of any() once per book of the library.
    """
    prop = relationship.property
    # What the related table's columns point at: the book, and for a link table also the value.
    pairs = {local.table: (local, remote) for local, remote in prop.local_remote_pairs}
    if db.Books.__table__ not in pairs or (prop.secondary is not None and len(pairs) != 2):
        return relationship.any(condition)
    query = select(pairs.pop(db.Books.__table__)[1])
    if condition is not None:
        if prop.secondary is not None:
            # Test each value once, not once for every book that has it.
            (value_id, link), = pairs.values()
            condition = link.in_(select(value_id).where(condition))
        query = query.where(condition)
    return db.Books.id.in_(query)


def _rule_values(value):
    """The values of an 'in' or 'not_in' rule: trimmed, and without empty ones."""
    values = value if isinstance(value, (list, tuple)) else [value]
    values = [v.strip() if isinstance(v, str) else v for v in values]
    return [v for v in values if v is not None and v != '']


def _custom_column_filter(column_id, operator_name, value):
    """A rule on a calibre custom column (#974): text, enumeration, comments, yes/no,
    numbers, ratings and dates. Books with no value never match a comparison."""
    from . import calibre_db, config
    column = calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.id == column_id).first()
    relationship = getattr(db.Books, 'custom_column_{}'.format(column_id), None)
    cc_class = db.cc_classes.get(column_id)
    if not column or relationship is None or cc_class is None or column.mark_for_delete:
        return false()
    if config.config_read_column and config.config_read_column == column_id:
        return false()  # the read column has its own Read status rule
    datatype = column.datatype
    col = cc_class.value

    if operator_name in ('is_empty', 'is_null'):
        return ~_related(relationship)
    if operator_name in ('is_not_empty', 'is_not_null'):
        return _related(relationship)

    if datatype == 'bool':
        try:
            wanted = bool(int(value))
        except (TypeError, ValueError):
            return false()
        has_yes = _related(relationship, col == True)  # noqa: E712 - SQL comparison
        is_yes = has_yes if wanted else ~has_yes
        if operator_name == 'equal':
            return is_yes
        if operator_name == 'not_equal':
            return ~is_yes
        return None

    if datatype == 'datetime':
        if operator_name not in DATE_RULE_OPERATORS:
            return None
        try:
            value = resolve_date_rule_value(value)
        except (ValueError, OverflowError):
            return false()
        operator = OPERATOR_MAP[DATE_RULE_OPERATORS[operator_name]]
        return _related(relationship, operator(func.date(col), value))

    if datatype in _CC_NUMBER_TYPES:
        try:
            value = float(value)
        except (TypeError, ValueError):
            return false()
        if datatype == 'rating':
            value = int(round(value))
    elif datatype in _CC_TEXT_TYPES:
        if operator_name in ('in', 'not_in'):
            value = [db.lcase(str(v)) for v in _rule_values(value)]  # as lower() folds the column
            if not value:
                return false()
        else:
            value = '' if value is None else str(value)
    else:
        return None

    negated = {'not_equal': 'equal', 'not_contains': 'contains', 'not_begins_with': 'begins_with',
               'not_ends_with': 'ends_with', 'not_in': 'in'}
    base = negated.get(operator_name, operator_name)
    operator = OPERATOR_MAP.get(base)
    if not operator:
        return None
    if datatype in _CC_TEXT_TYPES and base == 'equal':
        condition = func.lower(col) == db.lcase(value)  # text "is" ignores case, like the editors suggest
    elif datatype in _CC_TEXT_TYPES and base == 'in':
        condition = func.lower(col).in_(value)
    else:
        condition = operator(col, value)
    if condition is None:
        return None
    matched = _related(relationship, condition)
    return ~matched if base != operator_name else matched


def _rating_filter(operator_name, value):
    """A rule on the stars the book page shows. Unrated books match only "is not" and "is empty"."""
    if operator_name in ('is_empty', 'is_null'):
        return shown_rating().is_(None)
    if operator_name in ('is_not_empty', 'is_not_null'):
        return shown_rating().isnot(None)
    if operator_name not in NUMBER_OPERATORS:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return false()
    if operator_name in ('equal', 'not_equal'):
        # An average of readers is seldom a whole half star.
        same = func.coalesce(func.round(shown_rating()), 0) == value
        return same if operator_name == 'equal' else ~same
    return OPERATOR_MAP[operator_name](shown_rating(), value)


def _books_where(user_id, column, *conditions):
    """Books named by a row of app.db that is this user's and meets the conditions."""
    return db.Books.id.in_(select(column).where(column.isnot(None), column.class_.user_id == user_id, *conditions))


def _date_filter(newest, operator_name, value):
    """A date rule on {book id: day}, given as a select of book_id and day."""
    days = newest.subquery()
    if operator_name in ('is_empty', 'is_null'):
        return db.Books.id.notin_(select(days.c.book_id))
    if operator_name in ('is_not_empty', 'is_not_null'):
        return db.Books.id.in_(select(days.c.book_id))
    if operator_name not in DATE_RULE_OPERATORS:
        return None
    try:
        value = resolve_date_rule_value(value)
    except (ValueError, OverflowError):
        return false()
    return db.Books.id.in_(select(days.c.book_id).where(
        OPERATOR_MAP[DATE_RULE_OPERATORS[operator_name]](days.c.day, value)))


def _my_rating_filter(user_id, operator_name, value):
    """The user's own stars, 1 to 10. A book without them matches only "is not" and "is empty"."""
    review = ub.ReaderReview

    def rated(condition):
        # By uuid: another library can have a different book with this id.
        return db.Books.uuid.in_(select(review.book_uuid).where(review.user_id == user_id, condition))

    if operator_name in ('is_empty', 'is_null'):
        return ~rated(review.rating > 0)
    if operator_name in ('is_not_empty', 'is_not_null'):
        return rated(review.rating > 0)
    if operator_name not in NUMBER_OPERATORS:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return false()
    if operator_name == 'not_equal':
        return ~rated(review.rating == value)
    return rated(and_(review.rating > 0, OPERATOR_MAP[operator_name](review.rating, value)))


def _progress_filter(user_id, operator_name, value):
    """How far the user is, 0 to 100: 100 in a finished book, 0 in one never opened."""
    if operator_name not in NUMBER_OPERATORS:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return false()
    compare = OPERATOR_MAP[operator_name]
    state = ub.KoboReadingState
    finished = _books_where(user_id, ub.ReadBook.book_id, ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED)

    def at(condition):
        return _books_where(user_id, state.book_id, state.id.in_(
            select(ub.KoboBookmark.kobo_reading_state_id).where(condition)))

    # The percentage as the book page shows it, without decimals.
    percent = func.round(ub.KoboBookmark.progress_percent)
    matches = [and_(~finished, at(compare(percent, value)))]
    if compare(100, value):
        matches.append(finished)
    if compare(0, value):
        matches.append(and_(~finished, ~at(percent.isnot(None))))
    return or_(*matches)


def _finished_filter(user_id, operator_name, value):
    """The day the user finished the book, as "Your year in books" counts it."""
    book = ub.ReadBook
    return _date_filter(select(book.book_id, func.date(book.last_modified).label('day')).where(
        book.user_id == user_id, book.book_id.isnot(None), book.read_status == book.STATUS_FINISHED),
        operator_name, value)


def _last_read_filter(user_id, operator_name, value):
    """The last day the user read in the book: the newest sitting or saved place, or the day it was
    begun or finished."""
    from .progress_syncing.models import ReadingSession
    state, place, book = ub.KoboReadingState, ub.KoboBookmark, ub.ReadBook
    days = union_all(
        select(ReadingSession.book_id, func.date(ReadingSession.ended).label('day')).where(
            ReadingSession.user_id == user_id, ReadingSession.book_id.isnot(None)),
        select(book.book_id, func.date(book.last_modified).label('day')).where(
            book.user_id == user_id, book.book_id.isnot(None), book.read_status != book.STATUS_UNREAD),
        select(state.book_id, func.date(place.last_modified).label('day'))
        .join(place, place.kobo_reading_state_id == state.id)
        .where(state.user_id == user_id, state.book_id.isnot(None), place.progress_percent > 0)).subquery()
    return _date_filter(select(days.c.book_id, func.max(days.c.day).label('day')).group_by(days.c.book_id),
                        operator_name, value)


_PERSONAL_FILTERS = {'my_rating': _my_rating_filter, 'progress': _progress_filter,
                     'finished': _finished_filter, 'last_read': _last_read_filter}


def build_filter_from_rule(rule, user_id=None):
    """Builds a SQLAlchemy filter condition from a single rule."""
    from . import config

    field_name = rule.get('id')
    operator_name = rule.get('operator')
    value = rule.get('value')

    if not all([field_name, operator_name]):
        return None

    if isinstance(field_name, str) and field_name.startswith('cc_') and field_name[3:].isdigit():
        return _custom_column_filter(int(field_name[3:]), operator_name, value)

    if field_name == 'shelf':
        # Books on a regular shelf the user can see: their own or a public one (#1237)
        if operator_name not in ('equal', 'not_equal'):
            return None
        try:
            shelf_id = int(value)
        except (TypeError, ValueError):
            return false()
        shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf_id).first()
        user = ub.session.get(ub.User, user_id) if user_id is not None else None
        if not shelf or not (ub.shows_shelf(shelf, user) if user else shelf.is_public == 1):
            return false() if operator_name == 'equal' else None
        # app.db is attached to the calibre connection, so the shelf is read by the query itself.
        on_shelf = db.Books.id.in_(select(ub.BookShelf.book_id).where(ub.BookShelf.shelf == shelf_id,
                                                                      ub.BookShelf.book_id.isnot(None)))
        return on_shelf if operator_name == 'equal' else ~on_shelf

    if field_name == 'pages':
        # calibre 9 page counts; uncounted books (and pre-9 libraries) never match
        operator = OPERATOR_MAP.get(operator_name)
        if not operator or operator_name not in NUMBER_OPERATORS:
            return None
        if not db.HAS_PAGES_TABLE:
            return false()
        try:
            return operator(db.pages_column(), int(value))
        except (TypeError, ValueError):
            return false()

    if field_name == 'rating':
        return _rating_filter(operator_name, value)

    if field_name in _PERSONAL_FILTERS:
        return _PERSONAL_FILTERS[field_name](user_id, operator_name, value) if user_id is not None else false()

    if field_name == 'file_size':
        if operator_name not in NUMBER_OPERATORS:
            return None
        try:
            value = float(value) * 1024 * 1024
        except (TypeError, ValueError):
            return false()

    field_info = FIELD_MAP.get(field_name)
    if not field_info:
        return None
    
    model, column_name = field_info
    
    # Special handling for hardcover_id identifier
    if model == 'identifier' and column_name == 'hardcover-id':
        # Value is 1 (has hardcover ID) or 0 (doesn't have hardcover ID)
        # Similar to has_cover boolean handling
        try:
            has_hardcover = bool(int(value)) if value is not None else True
        except (ValueError, TypeError):
            has_hardcover = True
        
        hardcover_condition = _related(
            db.Books.identifiers,
            db.Identifiers.type.in_(('hardcover-id', 'hardcover-slug', 'hardcover-edition')))
        
        if operator_name == 'equal':
            # Equal to 1 (Yes) = has hardcover ID
            # Equal to 0 (No) = doesn't have hardcover ID
            return hardcover_condition if has_hardcover else ~hardcover_condition
        elif operator_name == 'not_equal':
            # Opposite of equal
            return ~hardcover_condition if has_hardcover else hardcover_condition
        else:
            # For any other operator (shouldn't happen with boolean type), default to equal
            return hardcover_condition if has_hardcover else ~hardcover_condition
    
    # Special handling for read_status custom column
    if model == 'custom_column' and column_name == 'read_status':
        use_custom_column = False
        if config.config_read_column and config.config_read_column != 0:
            if config.config_read_column in db.cc_classes:
                use_custom_column = True
            else:
                log.warning(f"Read status column {config.config_read_column} not found in cc_classes")

        if not use_custom_column:
            if user_id is not None:
                # Fallback to built-in read status
                # Value: 0 = Unread, 1 = Read/Finished, 2 = Currently Reading/In Progress
                try:
                    status_value = int(value)
                except (ValueError, TypeError):
                    status_value = 0

                if status_value == ub.ReadBook.STATUS_IN_PROGRESS:
                    # Currently reading: match STATUS_IN_PROGRESS
                    matching_books = ub.session.query(ub.ReadBook).filter(
                        ub.ReadBook.user_id == user_id,
                        ub.ReadBook.read_status == ub.ReadBook.STATUS_IN_PROGRESS
                    ).all()
                elif status_value == ub.ReadBook.STATUS_FINISHED:
                    # Finished reading
                    matching_books = ub.session.query(ub.ReadBook).filter(
                        ub.ReadBook.user_id == user_id,
                        ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED
                    ).all()
                else:
                    # Unread: books with no ReadBook entry or STATUS_UNREAD
                    matching_books = ub.session.query(ub.ReadBook).filter(
                        ub.ReadBook.user_id == user_id,
                        ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED
                    ).all()

                matching_book_ids = [rb.book_id for rb in matching_books]

                if operator_name == 'equal':
                    if status_value == ub.ReadBook.STATUS_UNREAD:
                        # Unread = NOT in finished list
                        return ~db.Books.id.in_(matching_book_ids)
                    else:
                        return db.Books.id.in_(matching_book_ids)
                elif operator_name == 'not_equal':
                    if status_value == ub.ReadBook.STATUS_UNREAD:
                        return db.Books.id.in_(matching_book_ids)
                    else:
                        return ~db.Books.id.in_(matching_book_ids)
                else:
                    return None
            else:
                log.debug("Read status column not configured and no user_id provided, skipping read_status filter")
                return None

        read_col_class = db.cc_classes[config.config_read_column]
        column = read_col_class.value
        
        # Get the operator
        operator = OPERATOR_MAP.get(operator_name)
        if not operator:
            return None
        
        # Convert integer value (0/1) to boolean (False/True) for proper comparison
        # QueryBuilder sends integers from radio buttons, but custom column expects boolean
        if isinstance(value, int):
            value = bool(value)

        # Read status custom columns are joined via relationship - get the dynamic relationship name
        cc_relationship = f'custom_column_{config.config_read_column}'
        if hasattr(db.Books, cc_relationship):
            relationship = getattr(db.Books, cc_relationship)
            if operator_name in ('equal', 'not_equal') and isinstance(value, bool):
                # A book nobody marked has no row in the column, and counts as unread:
                # "unread" is "not marked read", not "has a False row" (#1205).
                want_read = value if operator_name == 'equal' else not value
                marked_read = _related(relationship, column == True)  # noqa: E712
                return marked_read if want_read else ~marked_read
            return _related(relationship, operator(column, value))
        else:
            log.error(f"Books model does not have relationship '{cc_relationship}'")
            return None
    else:
        if not model:
            return None
        column = getattr(model, column_name)

    def stored(text):
        if not isinstance(text, str):
            return text
        if field_name == 'format':
            # calibre stores formats upper case without a dot; accept "pdf" or ".pdf"
            return text.strip().lstrip('.').upper()
        if field_name == 'author':
            # calibre stores the comma in "Kurt Vonnegut, Jr." as "|"
            return text.replace(',', '|')
        return text

    if operator_name in ('in', 'not_in'):
        value = [stored(v) for v in _rule_values(value)]
        if not value:
            return false()  # nothing chosen: match nothing, and not every book
    else:
        value = stored(value)

    if field_name == 'pubdate' and operator_name in VALUELESS_OPERATORS:
        undated = func.coalesce(func.date(column), '') <= NO_PUBDATE
        return undated if operator_name in ('is_empty', 'is_null') else ~undated

    if field_name in DATE_FIELDS and operator_name in DATE_RULE_OPERATORS:
        try:
            value = resolve_date_rule_value(value)
        except (ValueError, OverflowError) as error:
            log.warning("Invalid magic shelf date value %r: %s", value, error)
            # Do not silently drop an invalid rule and broaden the shelf.
            return false()
        # Compare calendar dates, then use the normal operator handling below.
        column = func.date(column)
        operator_name = DATE_RULE_OPERATORS[operator_name]

    operator = OPERATOR_MAP.get(operator_name)

    if not operator:
        return None

    def matching(compare):
        if field_name == 'comments' and isinstance(value, str):
            # Descriptions are HTML: "Q&A" is stored as "Q&amp;A".
            written = {value, escape(value, quote=False), escape(value)}
            return or_(*[compare(column, text) for text in sorted(written)])
        return compare(column, value)

    # Handle relationships using .any()
    relationship_name = RELATIONSHIP_MAP.get(field_name)
    negated_relationship_ops = {
        'not_equal': 'equal',
        'not_contains': 'contains',
        'not_begins_with': 'begins_with',
        'not_ends_with': 'ends_with',
        'not_in': 'in',
        'not_between': 'between',
    }
    try:
        if relationship_name:
            # Special handling for is_empty/is_null on relationships:
            # These check for absence of relationships, not null values in related records
            if operator_name in ['is_empty', 'is_null']:
                return ~_related(getattr(db.Books, relationship_name))
            elif operator_name in ['is_not_empty', 'is_not_null']:
                return _related(getattr(db.Books, relationship_name))
            elif operator_name in negated_relationship_ops:
                base_operator_name = negated_relationship_ops[operator_name]
                base_operator = OPERATOR_MAP.get(base_operator_name)
                if not base_operator:
                    return None
                filter_expr = matching(base_operator)
                if filter_expr is None:
                    return None
                return ~_related(getattr(db.Books, relationship_name), filter_expr)
            else:
                filter_expr = matching(operator)
                if filter_expr is None:
                    return None
                return _related(getattr(db.Books, relationship_name), filter_expr)
        else:
            filter_expr = operator(column, value)
            if field_name == 'pubdate' and operator_name == 'less':
                return and_(filter_expr, column > NO_PUBDATE)
            return filter_expr
    except Exception as e:
        log.error(f"Error building filter for field '{field_name}', operator '{operator_name}', value '{value}': {str(e)}", exc_info=True)
        return None


def build_query_from_rules(rules_json, user_id=None):
    """
    Recursively builds a SQLAlchemy query filter from a JSON rule structure.
    """
    if not rules_json or not rules_json.get('rules'):
        return None

    condition = rules_json.get('condition', 'AND').upper()
    rules = rules_json.get('rules', [])
    
    filters = []
    for rule in rules:
        # If 'condition' is present, it's a group, recurse
        if 'condition' in rule:
            sub_filter = build_query_from_rules(rule, user_id)
            if sub_filter is not None:
                filters.append(sub_filter)
        # Otherwise, it's a rule
        else:
            rule_filter = build_filter_from_rule(rule, user_id)
            if rule_filter is not None:
                filters.append(rule_filter)

    if not filters:
        return None

    if condition == 'AND':
        return and_(*filters)
    elif condition == 'OR':
        return or_(*filters)
    
    return None


def well_formed(rules):
    """Whether these are rules as the editors write them: known fields and operators, and plain
    values. A rule that isn't would be skipped, or fail in the database, on every visit.

    A field may name a custom column the library doesn't have (any more).
    """
    if not isinstance(rules, dict) or str(rules.get('condition', 'AND')).upper() not in ('AND', 'OR'):
        return False
    items = rules.get('rules')
    if not isinstance(items, list) or not items:
        return False

    def plain(value):
        return value is None or isinstance(value, (str, int, float))

    for rule in items:
        if not isinstance(rule, dict):
            return False
        if 'condition' in rule:
            if not well_formed(rule):
                return False
            continue
        field, operator, value = rule.get('id'), rule.get('operator'), rule.get('value')
        if not isinstance(field, str) or not isinstance(operator, str):
            return False
        if field not in FIELD_MAP and field not in OTHER_FIELDS and not (
                field.startswith('cc_') and field[3:].isdigit()):
            return False
        if operator not in OPERATOR_MAP and operator not in DATE_RULE_OPERATORS:
            return False
        if not (all(plain(v) for v in value) if isinstance(value, list) else plain(value)):
            return False
        if isinstance(value, list) and operator not in ('in', 'not_in', 'between', 'not_between'):
            return False
    return True


class UnusableRule(ValueError):
    """A rule that a library can't apply."""


def build_strict_filter(rules_json, user_id):
    """build_query_from_rules() for a library: a rule that can't be applied raises UnusableRule.

    Skipping such a rule, as an ordinary magic shelf does, would show books the library is
    there to hide.
    """
    if not isinstance(rules_json, dict) or not isinstance(rules_json.get('rules'), list) or not rules_json['rules']:
        raise UnusableRule("it has no rules")
    combine = {'AND': and_, 'OR': or_}.get(str(rules_json.get('condition', 'AND')).upper())
    if combine is None:
        raise UnusableRule("unknown condition {!r}".format(rules_json['condition']))
    return combine(*[_strict_rule(rule, user_id) for rule in rules_json['rules']])


def _strict_rule(rule, user_id):
    if not isinstance(rule, dict):
        raise UnusableRule("not a rule: {!r}".format(rule))
    if 'condition' in rule:
        return build_strict_filter(rule, user_id)
    named = "{} {} {!r}".format(rule.get('id'), rule.get('operator'), rule.get('value'))
    value = rule.get('value')
    if rule.get('operator') not in VALUELESS_OPERATORS and (
            value is None or value == [] or (isinstance(value, str) and not value.strip())):
        raise UnusableRule("a rule has no value: " + named)
    built = build_filter_from_rule(rule, user_id)
    # false() stands for a missing column or shelf, or a value of the wrong kind.
    if built is None or isinstance(built, False_):
        raise UnusableRule("a rule can't be applied: " + named)
    return built


def _matching_book_ids(shelf_id, sort_order=None, sort_param='stored', bypass_cache=False):
    """Ids of every book on a magic shelf, in order, from the cache when it is fresh.
    Raises when they can't be read, so a caller can tell that from an empty shelf."""
    from . import libraries  # it needs this module
    # The stored results are for every book the user may see, not for one library.
    use_cache = current_user.is_authenticated and libraries.chosen_restriction() is libraries.EVERYTHING
    magic_shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if not magic_shelf:
        log.warning(f"Magic shelf with ID {shelf_id} not found")
        return []

    if not bypass_cache and use_cache:
        cache = ub.session.query(ub.MagicShelfCache).filter_by(
            shelf_id=shelf_id,
            user_id=current_user.id,
            sort_param=sort_param
        ).first()
        if cache:
            # Handle potential naive/aware datetime issues
            created_at = cache.created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            # Day-count rules change at UTC midnight, even within the cache TTL.
            if (now - created_at) <= timedelta(minutes=30) and now.date() == created_at.date():
                log.debug(f"Magic shelf {shelf_id} served from cache")
                return cache.book_ids
            log.debug(f"Magic shelf {shelf_id} cache expired")

    rules = magic_shelf.rules
    log.debug(f"Loading magic shelf '{magic_shelf.name}' (ID: {shelf_id}) with {len(rules.get('rules', [])) if rules else 0} rules")
    if not rules or not rules.get('rules'):
        log.debug(f"No rules defined for magic shelf {shelf_id}")
        return []

    cdb = db.CalibreDB(init=True)
    query_filter = build_query_from_rules(rules, user_id=magic_shelf.user_id)
    if query_filter is None:
        log.warning(f"Failed to build query filter for magic shelf {shelf_id}")
        return []

    # The rules, and the standard user permission filters
    query = cdb.session.query(db.Books).filter(query_filter).filter(cdb.common_filters())

    # Join Series table if sort order references it (e.g. author sort
    # includes series name for sub-sorting within each author).
    # Without this join, ORDER BY series.name produces empty results.
    if sort_order is not None:
        order_list = sort_order if isinstance(sort_order, list) else [sort_order]
        needs_series_join = any(
            'series' in str(getattr(expr, 'element', expr)).lower()
            for expr in order_list
        )
        if needs_series_join:
            query = query.outerjoin(db.books_series_link).outerjoin(db.Series)
        for order_expr in order_list:
            query = query.order_by(order_expr)

    all_ids = [row[0] for row in query.with_entities(db.Books.id).all()]
    if use_cache:
        try:
            # Replace the old cache for this specific combo
            ub.session.query(ub.MagicShelfCache).filter_by(
                shelf_id=shelf_id,
                user_id=current_user.id,
                sort_param=sort_param
            ).delete()
            ub.session.add(ub.MagicShelfCache(
                shelf_id=shelf_id,
                user_id=current_user.id,
                sort_param=sort_param,
                book_ids=all_ids,
                total_count=len(all_ids)
            ))
            ub.session.commit()
            log.debug(f"Magic shelf {shelf_id} cache updated ({len(all_ids)} items)")
        except SQLAlchemyError as e:
            ub.session.rollback()
            log.warning(f"Could not store the results of magic shelf {shelf_id}: {e}")
    return all_ids


def get_book_ids_for_magic_shelf(shelf_id):
    """Ids of the books on a magic shelf that the current user may see now. Raises when they
    can't be read: a caller that removes what isn't on the shelf must not take that for empty."""
    ids = _matching_book_ids(shelf_id)
    if not ids:
        return set()
    cdb = db.CalibreDB(init=True)
    return {row[0] for row in cdb.session.query(db.Books.id).filter(db.ids_in(db.Books.id, ids))
            .filter(cdb.common_filters())}


def get_books_for_magic_shelf(shelf_id, page=1, page_size=None, sort_order=None, sort_param='stored', bypass_cache=False):
    """
    Takes a MagicShelf ID and returns a paginated list of book objects that match its rules.
    
    Args:
        shelf_id: ID of the magic shelf
        page: Page number (1-indexed)
        page_size: Number of books per page (None = all books)
        sort_order: SQLAlchemy order_by expression
        sort_param: String identifier for the sort order (used for cache key)
        bypass_cache: If True, forces a database query and cache update
    
    Returns:
        tuple: (books, total_count)
    """
    try:
        all_ids = _matching_book_ids(shelf_id, sort_order, sort_param, bypass_cache)
        total_count = len(all_ids)
        if page_size is not None and page_size > 0:
            start = (page - 1) * page_size
            page_ids = all_ids[start : start + page_size]
        else:
            page_ids = all_ids
        if not page_ids:
            return [], total_count

        cdb = db.CalibreDB(init=True)
        # Re-apply the user's view restrictions: they may have changed since
        # the IDs were cached (#1639).
        books = (cdb.session.query(db.Books)
                 .filter(db.ids_in(db.Books.id, page_ids))
                 .filter(cdb.common_filters())
                 .all())
        book_map = {b.id: b for b in books}
        return [book_map[bid] for bid in page_ids if bid in book_map], total_count
    except SQLAlchemyError as e:
        log.error(f"Database error retrieving books for magic shelf {shelf_id}: {e}")
        return [], 0
    except Exception as e:
        log.error(f"Unexpected error retrieving books for magic shelf {shelf_id}: {e}")
        return [], 0


def get_book_count_for_magic_shelf(shelf_id):
    """
    Efficiently gets the total count of books for a magic shelf.
    
    Args:
        shelf_id: ID of the magic shelf
    
    Returns:
        int: Total count of matching books
    """
    try:
        magic_shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
        if not magic_shelf:
            return 0

        rules = magic_shelf.rules
        if not rules or not rules.get('rules'):
            return 0

        cdb = db.CalibreDB(init=True)
        query_filter = build_query_from_rules(rules, user_id=magic_shelf.user_id)
        
        if query_filter is None:
            return 0
        
        # Build base query
        query = cdb.session.query(db.Books)
        query = query.filter(query_filter)
        
        # Apply standard user permissions filters
        query = query.filter(cdb.common_filters())
        
        return query.count()
        
    except Exception as e:
        log.error(f"Error counting books for magic shelf {shelf_id}: {e}")
        return 0


def create_system_magic_shelves(user_id, template_keys=None):
    """
    Create system magic shelves for a user from templates.
    
    Args:
        user_id: ID of the user to create shelves for
        template_keys: List of template keys to create (None = create all)
    
    Returns:
        int: Number of shelves created
    """
    if template_keys is None:
        template_keys = SYSTEM_SHELF_TEMPLATES.keys()
    
    created_count = 0
    
    for key in template_keys:
        if key not in SYSTEM_SHELF_TEMPLATES:
            log.warning(f"Unknown system shelf template: {key}")
            continue
        
        template = SYSTEM_SHELF_TEMPLATES[key]
        
        try:
            # Check if user already has this system shelf
            existing = ub.session.query(ub.MagicShelf).filter(
                ub.MagicShelf.user_id == user_id,
                ub.MagicShelf.name == template['name'],
                ub.MagicShelf.is_system == True
            ).first()
            
            if existing:
                log.debug(f"User {user_id} already has system shelf '{template['name']}'")
                continue
            
            # Create new system shelf
            new_shelf = ub.MagicShelf(
                user_id=user_id,
                name=template['name'],
                icon=template['icon'],
                rules=template['rules'],
                is_system=True,
                is_public=0
            )
            
            ub.session.add(new_shelf)
            created_count += 1
            log.info(f"Created system magic shelf '{template['name']}' for user {user_id}")
            
        except Exception as e:
            log.error(f"Error creating system shelf '{template.get('name')}' for user {user_id}: {e}")
            ub.session.rollback()
            continue
    
    if created_count > 0:
        try:
            ub.session.commit()
            log.info(f"Successfully created {created_count} system magic shelves for user {user_id}")
        except Exception as e:
            log.error(f"Error committing system shelves for user {user_id}: {e}")
            ub.session.rollback()
            return 0
    
    return created_count


def get_system_shelf_template(template_key):
    """
    Get a system shelf template by key.
    
    Args:
        template_key: Key of the template to retrieve
    
    Returns:
        dict: Template data or None if not found
    """
    return SYSTEM_SHELF_TEMPLATES.get(template_key)


def list_system_shelf_templates():
    """
    Get all available system shelf templates.
    
    Returns:
        dict: All system shelf templates
    """
    return SYSTEM_SHELF_TEMPLATES
