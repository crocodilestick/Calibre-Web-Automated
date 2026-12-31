# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import datetime
import hashlib
import hmac
import json
import re
from functools import wraps
from urllib.parse import unquote_plus

from flask import Blueprint, request, render_template, make_response, abort, Response, current_app, g, url_for
from flask_babel import get_locale
from flask_babel import gettext as _


from sqlalchemy.sql.expression import func, text, true
from sqlalchemy.exc import InvalidRequestError, OperationalError

from . import logger, config, db, calibre_db, ub, isoLanguages, constants, magic_shelf
from .book_filter import whole_library
from .cw_login import current_user
from .usermanagement import requires_basic_auth_if_no_ano, auth
from .helper import get_download_link, get_book_cover
from .pagination import Pagination
from .shown_rating import is_best_rated, shown_rating
from .web import read_books_page


opds = Blueprint('opds', __name__)

log = logger.create()

# The home of the catalog: what you are reading, what is new, your own shelves, then
# the ways to browse. Everything else follows.
OPDS_ROOT_ORDER_DEFAULT = [
    'reading',
    'recent',
    'my_shelves',
    'authors',
    'series',
    'shelves',
    'magic_shelves',
    'books',
    'hot',
    'top_rated',
    'random',
    'read',
    'unread',
    'publishers',
    'categories',
    'languages',
    'ratings',
    'formats',
]

# Entries added after people had saved their own order: they go to the top of a saved
# order instead of its end, so the home still opens with them.
OPDS_ROOT_NEW_FIRST = ('reading', 'my_shelves')

def _signed_in(user, __):
    return user.is_authenticated and not user.is_anonymous


OPDS_ROOT_ENTRY_DEFS = {
    'reading': {
        'endpoint': 'opds.feed_reading',
        'title': 'Continue reading',
        'description': 'Books you are reading, on any device',
        'visible': _signed_in,
    },
    'my_shelves': {
        # Stands for one entry per shelf of the user's own, listed on the home itself.
        'endpoint': 'opds.feed_shelfindex',
        'title': 'Your shelves',
        'description': 'Each of your own shelves, listed on the home',
        'visible': _signed_in,
    },
    'books': {
        'endpoint': 'opds.feed_booksindex',
        'title': 'Alphabetical Books',
        'description': 'Books sorted alphabetically',
        'visible': lambda user, allow_anonymous: True,
    },
    'hot': {
        'endpoint': 'opds.feed_hot',
        'title': 'Hot Books',
        'description': 'Popular publications from this catalog based on Downloads.',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_HOT),
    },
    'top_rated': {
        'endpoint': 'opds.feed_best_rated',
        'title': 'Top Rated Books',
        'description': 'Popular publications from this catalog based on Rating.',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_BEST_RATED),
    },
    'recent': {
        'endpoint': 'opds.feed_new',
        'title': 'Recently added Books',
        'description': 'The latest Books',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_RECENT),
    },
    'random': {
        'endpoint': 'opds.feed_discover',
        'title': 'Random Books',
        'description': 'Show Random Books',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_RANDOM),
    },
    'read': {
        'endpoint': 'opds.feed_read_books',
        'title': 'Read Books',
        'description': 'Read Books',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_READ_AND_UNREAD) and not user.is_anonymous,
    },
    'unread': {
        'endpoint': 'opds.feed_unread_books',
        'title': 'Unread Books',
        'description': 'Unread Books',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_READ_AND_UNREAD) and not user.is_anonymous,
    },
    'authors': {
        'endpoint': 'opds.feed_authorindex',
        'title': 'Authors',
        'description': 'Books ordered by Author',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_AUTHOR),
    },
    'publishers': {
        'endpoint': 'opds.feed_publisherindex',
        'title': 'Publishers',
        'description': 'Books ordered by publisher',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_PUBLISHER),
    },
    'categories': {
        'endpoint': 'opds.feed_categoryindex',
        'title': 'Categories',
        'description': 'Books ordered by category',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_CATEGORY),
    },
    'series': {
        'endpoint': 'opds.feed_seriesindex',
        'title': 'Series',
        'description': 'Books ordered by series',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_SERIES),
    },
    'languages': {
        'endpoint': 'opds.feed_languagesindex',
        'title': 'Languages',
        'description': 'Books ordered by Languages',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_LANGUAGE),
    },
    'ratings': {
        'endpoint': 'opds.feed_ratingindex',
        'title': 'Ratings',
        'description': 'Books ordered by Rating',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_RATING),
    },
    'formats': {
        'endpoint': 'opds.feed_formatindex',
        'title': 'File formats',
        'description': 'Books ordered by file formats',
        'visible': lambda user, __: user.check_visibility(constants.SIDEBAR_FORMAT),
    },
    'shelves': {
        'endpoint': 'opds.feed_shelfindex',
        'title': 'Shelves',
        'description': 'Books organized in shelves',
        'visible': lambda user, allow_anonymous: user.is_authenticated or allow_anonymous,
    },
    'magic_shelves': {
        'endpoint': 'opds.feed_magic_shelfindex',
        'title': 'Magic Shelves',
        'description': 'Books organized in magic shelves',
        'visible': lambda user, allow_anonymous: user.is_authenticated or allow_anonymous,
    },
}


def normalize_opds_root_order(order):
    if not isinstance(order, list):
        order = []
    seen = set()
    normalized = []
    for key in order:
        if key in OPDS_ROOT_ENTRY_DEFS and key not in seen:
            normalized.append(key)
            seen.add(key)
    if normalized:
        first = [key for key in OPDS_ROOT_NEW_FIRST if key not in seen]
        normalized = first + normalized
        seen.update(first)
    for key in OPDS_ROOT_ORDER_DEFAULT:
        if key not in seen:
            normalized.append(key)
            seen.add(key)
    return normalized


def get_opds_root_order_for_user(user):
    try:
        order = (user.view_settings or {}).get('opds', {}).get('root_order', [])
    except Exception:
        order = []
    if not order:
        return OPDS_ROOT_ORDER_DEFAULT
    return normalize_opds_root_order(order)


def get_opds_hidden_entries_for_user(user):
    try:
        hidden = (user.view_settings or {}).get('opds', {}).get('hidden_entries', [])
    except Exception:
        hidden = []
    if not isinstance(hidden, list):
        return set()
    return {key for key in hidden if key in OPDS_ROOT_ENTRY_DEFS}


def get_opds_root_entries(user, allow_anonymous):
    hidden_entries = get_opds_hidden_entries_for_user(user)
    entries = []
    for key in get_opds_root_order_for_user(user):
        entry_def = OPDS_ROOT_ENTRY_DEFS.get(key)
        if not entry_def:
            continue
        if key in hidden_entries:
            continue
        if not entry_def['visible'](user, allow_anonymous):
            continue
        if key == 'my_shelves':
            entries.extend(_own_shelf_entries(user))
            continue
        entries.append({
            'key': key,
            'title': _(entry_def['title']),
            'description': _(entry_def['description']),
            'url': url_for(entry_def['endpoint']),
        })
    return entries


def _own_shelf_entries(user):
    try:
        shelves = (ub.session.query(ub.Shelf).filter(ub.Shelf.user_id == int(user.id))
                   .order_by(ub.Shelf.name).all())
    except (OperationalError, InvalidRequestError) as e:
        ub.session.rollback()
        log.error_or_exception("Settings Database error: {}".format(e))
        return []
    return [{
        'key': 'shelf-{}'.format(shelf.id),
        'title': shelf.name,
        'description': _('Your shelf'),
        'url': url_for('opds.feed_shelf', book_id=shelf.id),
    } for shelf in shelves]


def _offset():
    """?offset= of a page link; the first page for anything else."""
    try:
        return min(max(int(request.args.get("offset") or 0), 0), 2 ** 31)
    except ValueError:
        return 0


def _page_of(items):
    """(the requested page of a list held in memory, its pagination)"""
    off, per_page = _offset(), int(config.config_books_per_page)
    return items[off:off + per_page], Pagination(off // per_page + 1, per_page, len(items))


@opds.before_request
def track_opds_access():
    """Track OPDS feed access for analytics"""
    try:
        from scripts.cwa_db import CWA_DB
        from .cw_login import current_user
        import json as json_lib
        
        # Only track if user is authenticated
        if current_user and hasattr(current_user, 'is_authenticated') and current_user.is_authenticated:
            cwa_db = CWA_DB()
            cwa_db.log_activity(
                user_id=int(current_user.id),
                user_name=current_user.name,
                event_type='OPDS_ACCESS',
                extra_data=json_lib.dumps({
                    'endpoint': request.path,
                    'method': request.method
                })
            )
    except Exception as e:
        log.debug(f"Failed to log OPDS access: {e}")


@opds.route("/opds/")
@opds.route("/opds")
@requires_basic_auth_if_no_ano
def feed_index():
    entries = get_opds_root_entries(auth.current_user(), getattr(g, 'allow_anonymous', config.config_anonbrowse))
    return render_xml_template('index.xml', entries=entries)


@opds.route("/opds/osd")
@requires_basic_auth_if_no_ano
def feed_osd():
    return render_xml_template('osd.xml', lang='en-EN')


# @opds.route("/opds/search", defaults={'query': ""})
@opds.route("/opds/search/<path:query>")
@requires_basic_auth_if_no_ano
def feed_cc_search(query):
    # Libera Reader sends + for spaces; only the undecoded path tells that from a real plus (%2B)
    raw = request.environ.get('RAW_URI', '').partition('?')[0].partition('/opds/search/')[2]
    return feed_search((unquote_plus(raw) if raw else query).strip())


@opds.route("/opds/search", methods=["GET"])
@requires_basic_auth_if_no_ano
def feed_normal_search():
    # "q" too: the usual name for search terms in scripts and other OPDS clients (#261)
    return feed_search((request.args.get("query") or request.args.get("q") or "").strip())


@opds.route("/opds/books")
@requires_basic_auth_if_no_ano
def feed_booksindex():
    return render_element_index(db.Books.sort, None, 'opds.feed_letter_books')


@opds.route("/opds/books/letter/<book_id>")
@requires_basic_auth_if_no_ano
def feed_letter_books(book_id):
    off = _offset()
    letter = true() if book_id == "00" else func.upper(db.Books.sort).startswith(book_id, autoescape=True)
    entries, __, pagination = calibre_db.fill_indexpage((int(off) / (int(config.config_books_per_page)) + 1), 0,
                                                        db.Books,
                                                        letter,
                                                        [db.Books.sort],
                                                        True, config.config_read_column)

    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


@opds.route("/opds/new")
@requires_basic_auth_if_no_ano
def feed_new():
    if not auth.current_user().check_visibility(constants.SIDEBAR_RECENT):
        abort(404)
    off = _offset()
    entries, __, pagination = calibre_db.fill_indexpage((int(off) / (int(config.config_books_per_page)) + 1), 0,
                                                        db.Books, True, [db.Books.timestamp.desc()],
                                                        True, config.config_read_column)
    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


@opds.route("/opds/reading")
@requires_basic_auth_if_no_ano
def feed_reading():
    user = auth.current_user()
    if not _signed_in(user, None):
        abort(404)
    from .progress_syncing.reading_now import books_in_progress
    per_page = int(config.config_books_per_page)
    off = _offset()
    # Hidden and restricted books drop out here, so page through the visible ones.
    order = books_in_progress(int(user.id))[:900]  # stays under SQLite's 999 bound parameters
    visible = {}
    if order:
        query = calibre_db.generate_linked_query(config.config_read_column, db.Books)
        for row in query.filter(calibre_db.common_filters()).filter(db.Books.id.in_(order)).all():
            visible[row[0].id] = row
    ordered = [visible[book_id] for book_id in order if book_id in visible]
    pagination = Pagination(off // per_page + 1, per_page, len(ordered))
    return render_xml_template('feed.xml', entries=ordered[off:off + per_page], pagination=pagination)


@opds.route("/opds/discover")
@requires_basic_auth_if_no_ano
def feed_discover():
    if not auth.current_user().check_visibility(constants.SIDEBAR_RANDOM):
        abort(404)
    query = calibre_db.generate_linked_query(config.config_read_column, db.Books)
    entries = query.filter(calibre_db.common_filters()).order_by(func.random()).limit(config.config_books_per_page)
    pagination = Pagination(1, config.config_books_per_page, int(config.config_books_per_page))
    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


@opds.route("/opds/rated")
@requires_basic_auth_if_no_ano
def feed_best_rated():
    if not auth.current_user().check_visibility(constants.SIDEBAR_BEST_RATED):
        abort(404)
    off = _offset()
    entries, __, pagination = calibre_db.fill_indexpage((int(off) / (int(config.config_books_per_page)) + 1), 0,
                                                        db.Books, is_best_rated(),
                                                        [shown_rating().desc(), db.Books.sort, db.Books.id],
                                                        True, config.config_read_column)
    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


def _library_has_books():
    """False on an empty library, such as the new one made when the drive with the books is not
    mounted at startup. Nothing may be cleaned up then: every book looks deleted."""
    return calibre_db.session.query(db.Books.id).first() is not None


@opds.route("/opds/hot")
@requires_basic_auth_if_no_ano
def feed_hot():
    if not auth.current_user().check_visibility(constants.SIDEBAR_HOT):
        abort(404)
    ranked = [row[0] for row in ub.session.query(ub.Downloads.book_id).group_by(ub.Downloads.book_id)
              .order_by(func.count(ub.Downloads.book_id).desc(), ub.Downloads.book_id)]
    with whole_library():  # a book hidden from this user still exists, and so do its downloads
        existing = {row[0] for row in calibre_db.session.query(db.Books.id).filter(db.ids_in(db.Books.id, ranked))}
        has_books = _library_has_books()
    for book_id in ranked:
        if has_books and book_id not in existing:
            ub.delete_download(book_id)
    visible = {row[0] for row in calibre_db.session.query(db.Books.id).filter(db.ids_in(db.Books.id, ranked))
               .filter(calibre_db.common_filters())}
    page, pagination = _page_of([book_id for book_id in ranked if book_id in visible])
    query = calibre_db.generate_linked_query(config.config_read_column, db.Books)
    rows = {row[0].id: row for row in query.filter(db.ids_in(db.Books.id, page)).all()}
    return render_xml_template('feed.xml', entries=[rows[book_id] for book_id in page if book_id in rows],
                               pagination=pagination)


@opds.route("/opds/author")
@requires_basic_auth_if_no_ano
def feed_authorindex():
    if not auth.current_user().check_visibility(constants.SIDEBAR_AUTHOR):
        abort(404)
    return render_element_index(db.Authors.sort, db.books_authors_link, 'opds.feed_letter_author')


@opds.route("/opds/author/letter/<book_id>")
@requires_basic_auth_if_no_ano
def feed_letter_author(book_id):
    if not auth.current_user().check_visibility(constants.SIDEBAR_AUTHOR):
        abort(404)
    off = _offset()
    letter = true() if book_id == "00" else func.upper(db.Authors.sort).startswith(book_id, autoescape=True)
    entries = calibre_db.session.query(db.Authors).join(db.books_authors_link).join(db.Books)\
        .filter(calibre_db.common_filters()).filter(letter)\
        .group_by(text('books_authors_link.author'))\
        .order_by(db.Authors.sort)
    pagination = Pagination((int(off) / (int(config.config_books_per_page)) + 1), config.config_books_per_page,
                            entries.count())
    entries = entries.limit(config.config_books_per_page).offset(off).all()
    return render_xml_template('feed.xml', listelements=entries, folder='opds.feed_author', pagination=pagination)


@opds.route("/opds/author/<int:book_id>")
@requires_basic_auth_if_no_ano
def feed_author(book_id):
    return render_xml_dataset(db.Authors, book_id)


@opds.route("/opds/publisher")
@requires_basic_auth_if_no_ano
def feed_publisherindex():
    if not auth.current_user().check_visibility(constants.SIDEBAR_PUBLISHER):
        abort(404)
    off = _offset()
    entries = calibre_db.session.query(db.Publishers)\
        .join(db.books_publishers_link)\
        .join(db.Books).filter(calibre_db.common_filters())\
        .group_by(text('books_publishers_link.publisher'))\
        .order_by(db.Publishers.sort)
    pagination = Pagination((int(off) / (int(config.config_books_per_page)) + 1), config.config_books_per_page,
                            entries.count())
    entries = entries.limit(config.config_books_per_page).offset(off).all()
    return render_xml_template('feed.xml', listelements=entries, folder='opds.feed_publisher', pagination=pagination)


@opds.route("/opds/publisher/<int:book_id>")
@requires_basic_auth_if_no_ano
def feed_publisher(book_id):
    return render_xml_dataset(db.Publishers, book_id)


@opds.route("/opds/category")
@requires_basic_auth_if_no_ano
def feed_categoryindex():
    if not auth.current_user().check_visibility(constants.SIDEBAR_CATEGORY):
        abort(404)
    return render_element_index(db.Tags.name, db.books_tags_link, 'opds.feed_letter_category')


@opds.route("/opds/category/letter/<book_id>")
@requires_basic_auth_if_no_ano
def feed_letter_category(book_id):
    if not auth.current_user().check_visibility(constants.SIDEBAR_CATEGORY):
        abort(404)
    off = _offset()
    letter = true() if book_id == "00" else func.upper(db.Tags.name).startswith(book_id, autoescape=True)
    entries = calibre_db.session.query(db.Tags)\
        .join(db.books_tags_link)\
        .join(db.Books)\
        .filter(calibre_db.common_filters()).filter(letter)\
        .group_by(text('books_tags_link.tag'))\
        .order_by(db.Tags.name)
    pagination = Pagination((int(off) / (int(config.config_books_per_page)) + 1), config.config_books_per_page,
                            entries.count())
    entries = entries.offset(off).limit(config.config_books_per_page).all()
    return render_xml_template('feed.xml', listelements=entries, folder='opds.feed_category', pagination=pagination)


@opds.route("/opds/category/<int:book_id>")
@requires_basic_auth_if_no_ano
def feed_category(book_id):
    return render_xml_dataset(db.Tags, book_id)


@opds.route("/opds/series")
@requires_basic_auth_if_no_ano
def feed_seriesindex():
    if not auth.current_user().check_visibility(constants.SIDEBAR_SERIES):
        abort(404)
    return render_element_index(db.Series.sort, db.books_series_link, 'opds.feed_letter_series')


@opds.route("/opds/series/letter/<book_id>")
@requires_basic_auth_if_no_ano
def feed_letter_series(book_id):
    if not auth.current_user().check_visibility(constants.SIDEBAR_SERIES):
        abort(404)
    off = _offset()
    letter = true() if book_id == "00" else func.upper(db.Series.sort).startswith(book_id, autoescape=True)
    entries = calibre_db.session.query(db.Series)\
        .join(db.books_series_link)\
        .join(db.Books)\
        .filter(calibre_db.common_filters()).filter(letter)\
        .group_by(text('books_series_link.series'))\
        .order_by(db.Series.sort)
    pagination = Pagination((int(off) / (int(config.config_books_per_page)) + 1), config.config_books_per_page,
                            entries.count())
    entries = entries.offset(off).limit(config.config_books_per_page).all()
    return render_xml_template('feed.xml', listelements=entries, folder='opds.feed_series', pagination=pagination)


@opds.route("/opds/series/<int:book_id>")
@requires_basic_auth_if_no_ano
def feed_series(book_id):
    off = _offset()
    entries, __, pagination = calibre_db.fill_indexpage((int(off) / (int(config.config_books_per_page)) + 1), 0,
                                                        db.Books,
                                                        db.Books.series.any(db.Series.id == book_id),
                                                        [db.Books.series_index],
                                                        True, config.config_read_column)
    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


@opds.route("/opds/ratings")
@requires_basic_auth_if_no_ano
def feed_ratingindex():
    if not auth.current_user().check_visibility(constants.SIDEBAR_RATING):
        abort(404)
    entries = calibre_db.session.query(db.Ratings, func.count('books_ratings_link.book').label('count'),
                                       (db.Ratings.rating / 2).label('name')) \
        .join(db.books_ratings_link)\
        .join(db.Books)\
        .filter(calibre_db.common_filters()) \
        .group_by(text('books_ratings_link.rating'))\
        .order_by(db.Ratings.rating).all()

    entries, pagination = _page_of(entries)
    element = list()
    for entry in entries:
        element.append(FeedObject(entry[0].id, _("{} Stars").format(entry.name)))
    return render_xml_template('feed.xml', listelements=element, folder='opds.feed_ratings', pagination=pagination)


@opds.route("/opds/ratings/<book_id>")
@requires_basic_auth_if_no_ano
def feed_ratings(book_id):
    return render_xml_dataset(db.Ratings, book_id)


@opds.route("/opds/formats")
@requires_basic_auth_if_no_ano
def feed_formatindex():
    if not auth.current_user().check_visibility(constants.SIDEBAR_FORMAT):
        abort(404)
    entries = calibre_db.session.query(db.Data).join(db.Books)\
        .filter(calibre_db.common_filters()) \
        .group_by(db.Data.format)\
        .order_by(db.Data.format).all()
    entries, pagination = _page_of(entries)
    element = list()
    for entry in entries:
        element.append(FeedObject(entry.format, entry.format))
    return render_xml_template('feed.xml', listelements=element, folder='opds.feed_format', pagination=pagination)


@opds.route("/opds/formats/<book_id>")
@requires_basic_auth_if_no_ano
def feed_format(book_id):
    off = _offset()
    entries, __, pagination = calibre_db.fill_indexpage((int(off) / (int(config.config_books_per_page)) + 1), 0,
                                                        db.Books,
                                                        db.Books.data.any(db.Data.format == book_id.upper()),
                                                        [db.Books.timestamp.desc()],
                                                        True, config.config_read_column)
    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


@opds.route("/opds/language")
@opds.route("/opds/language/")
@requires_basic_auth_if_no_ano
def feed_languagesindex():
    if not auth.current_user().check_visibility(constants.SIDEBAR_LANGUAGE):
        abort(404)
    if auth.current_user().filter_language() == "all":
        languages = calibre_db.speaking_language()
    else:
        languages = calibre_db.session.query(db.Languages).filter(
            db.Languages.lang_code == auth.current_user().filter_language()).all()
        for language in languages:  # none while no book has the user's language
            language.name = isoLanguages.get_language_name(get_locale(), language.lang_code)
    languages, pagination = _page_of(languages)
    return render_xml_template('feed.xml', listelements=languages, folder='opds.feed_languages', pagination=pagination)


@opds.route("/opds/language/<int:book_id>")
@requires_basic_auth_if_no_ano
def feed_languages(book_id):
    off = _offset()
    entries, __, pagination = calibre_db.fill_indexpage((int(off) / (int(config.config_books_per_page)) + 1), 0,
                                                        db.Books,
                                                        db.Books.languages.any(db.Languages.id == book_id),
                                                        [db.Books.timestamp.desc()],
                                                        True, config.config_read_column)
    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


@opds.route("/opds/shelfindex")
@requires_basic_auth_if_no_ano
def feed_shelfindex():
    if not (auth.current_user().is_authenticated or g.allow_anonymous):
        abort(404)
    if auth.current_user().is_anonymous:
        shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.is_public == 1).order_by(ub.Shelf.name).all()
    else:
        shelf = ub.session.query(ub.Shelf).filter(
            ub.shelves_shown(ub.Shelf, auth.current_user())).order_by(ub.Shelf.name).all()
    shelf, pagination = _page_of(shelf)
    return render_xml_template('feed.xml', listelements=shelf, folder='opds.feed_shelf', pagination=pagination)


@opds.route("/opds/magicshelfindex")
@requires_basic_auth_if_no_ano
def feed_magic_shelfindex():
    if not (auth.current_user().is_authenticated or g.allow_anonymous):
        abort(404)

    if auth.current_user().is_anonymous:
        magic_shelves = ub.session.query(ub.MagicShelf).filter(
            ub.MagicShelf.is_public == 1).order_by(ub.MagicShelf.name).all()
    else:
        magic_shelves = ub.session.query(ub.MagicShelf).filter(
            ub.shelves_shown(ub.MagicShelf, auth.current_user())
        ).order_by(ub.MagicShelf.name).all()

    class OpdsMagicShelfEntry:
        def __init__(self, magic):
            self.id = magic.id
            self.name = magic_shelf.display_name(magic)
            self.is_public = magic.is_public
            self.icon = magic.icon
            self.is_magic_shelf = True
            self.opds_url = url_for('opds.feed_magic_shelf', shelf_id=magic.id)

    magic_shelves, pagination = _page_of(magic_shelves)
    listelements = [OpdsMagicShelfEntry(magic) for magic in magic_shelves]
    return render_xml_template('feed.xml', listelements=listelements, folder='opds.feed_magic_shelf', pagination=pagination)


@opds.route("/opds/shelf/<int:book_id>")
@requires_basic_auth_if_no_ano
def feed_shelf(book_id):
    if not (auth.current_user().is_authenticated or g.allow_anonymous):
        abort(404)
    off = _offset()
    if auth.current_user().is_anonymous:
        shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.is_public == 1,
                                                  ub.Shelf.id == book_id).first()
    else:
        shelf = ub.session.query(ub.Shelf).filter(ub.shelves_shown(ub.Shelf, auth.current_user()),
                                                  ub.Shelf.id == book_id).first()
    result = list()
    pagination = list()
    # user is allowed to access shelf
    if shelf:
        from .api.sorting import SHELF_SORT_ORDERS  # lazy: cps.api loads every API module
        sort = _opds_shelf_sort(auth.current_user(), SHELF_SORT_ORDERS)
        joins = []
        if sort in ("authaz", "authza"):
            # fill_indexpage takes joins in groups of 3, then 2: the series group goes first.
            joins = [db.books_series_link, db.Books.id == db.books_series_link.c.book, db.Series]
        joins += [ub.BookShelf, ub.BookShelf.book_id == db.Books.id]
        result, __, pagination = calibre_db.fill_indexpage((int(off) / (int(config.config_books_per_page)) + 1),
                                                           config.config_books_per_page,
                                                           db.Books,
                                                           ub.BookShelf.shelf == shelf.id,
                                                           SHELF_SORT_ORDERS[sort] + [ub.BookShelf.order.asc()],
                                                           True, config.config_read_column, *joins)
        # delete shelf entries where book is not existent anymore, can happen if book is deleted outside calibre-web
        with whole_library():  # a book hidden from this user still exists
            wrong_entries = calibre_db.session.query(ub.BookShelf) \
                .join(db.Books, ub.BookShelf.book_id == db.Books.id, isouter=True) \
                .filter(db.Books.id == None).all()
            if wrong_entries and not _library_has_books():
                log.warning("The library has no books: keeping the entries of %s", shelf)
                wrong_entries = []
        for entry in wrong_entries:
            log.info('Not existing book {} in {} deleted'.format(entry.book_id, shelf))
            try:
                ub.session.query(ub.BookShelf).filter(ub.BookShelf.book_id == entry.book_id).delete()
                ub.session.commit()
            except (OperationalError, InvalidRequestError) as e:
                ub.session.rollback()
                log.error_or_exception("Settings Database error: {}".format(e))
    return render_xml_template('feed.xml', entries=result, pagination=pagination)


def _opds_shelf_sort(user, orders):
    """The order of an OPDS shelf feed (#1209).

    ?sort= wins (any key the shelf page takes, e.g. /opds/shelf/3?sort=shelfnew for
    KOReader's incremental sync, which stops at the first entry it already has).
    Otherwise the sort the user last chose for shelves in the classic UI, unless
    they turned manual order on. The classic UI only rewrites the stored order when
    the shelf page is opened, so books added since then sat at the end of the feed.
    """
    key = (request.args.get("sort") or "").lower()
    if key in orders:
        return key
    try:
        if user.is_authenticated and not user.is_anonymous \
                and user.get_view_property("shelf", "man") != "on":
            stored = user.get_view_property("shelf", "stored")
            if stored in orders:
                return stored
    except AttributeError:
        pass
    return "stored"


@opds.route("/opds/send-to-device")
@requires_basic_auth_if_no_ano
def feed_send_to_device():
    """The user's Send to device shelf, newest added first, for KOReader's "Sync catalog"."""
    user = auth.current_user()
    if not user.is_authenticated or user.is_anonymous:
        abort(404)
    from .send_to_device import send_shelf
    shelf = send_shelf(user)
    off = _offset()
    per_page = int(config.config_books_per_page)
    if shelf is None:
        return render_xml_template('feed.xml', entries=[], pagination=Pagination(1, per_page, 0))
    result, __, pagination = calibre_db.fill_indexpage(off // per_page + 1, per_page,
                                                       db.Books,
                                                       ub.BookShelf.shelf == shelf.id,
                                                       [ub.BookShelf.date_added.desc(), ub.BookShelf.id.desc()],
                                                       True, config.config_read_column,
                                                       ub.BookShelf, ub.BookShelf.book_id == db.Books.id)
    return render_xml_template('feed.xml', entries=result, pagination=pagination)


@opds.route("/opds/magicshelf/<int:shelf_id>")
@requires_basic_auth_if_no_ano
def feed_magic_shelf(shelf_id):
    if not (auth.current_user().is_authenticated or g.allow_anonymous):
        abort(404)
    off = _offset()

    shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if not shelf:
        abort(404)

    if auth.current_user().is_anonymous:
        if shelf.is_public != 1:
            abort(404)
    else:
        if not ub.shows_shelf(shelf, auth.current_user()):
            abort(403)

    per_page = int(config.config_books_per_page) if config.config_books_per_page else 20
    page = int(off) // per_page + 1
    sort_order = [db.Books.timestamp.desc()]

    books, total_count = magic_shelf.get_books_for_magic_shelf(
        shelf_id,
        page=page,
        page_size=per_page,
        sort_order=sort_order,
        sort_param='opds',
        bypass_cache=True
    )

    class Entry:
        def __init__(self, book):
            self.Books = book

    entries = [Entry(book) for book in books]
    pagination = Pagination(page, per_page, total_count)
    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


@opds.route("/opds/download/<book_id>/<book_format>/")
@requires_basic_auth_if_no_ano
def opds_download_link(book_id, book_format):
    if not auth.current_user().role_download():
        return abort(401)
    client = "kobo" if "Kobo" in request.headers.get('User-Agent', "") else ""
    return get_download_link(book_id, book_format.lower(), client)


@opds.route("/ajax/book/<string:uuid>/<library>")
@opds.route("/ajax/book/<string:uuid>", defaults={'library': ""})
@requires_basic_auth_if_no_ano
def get_metadata_calibre_companion(uuid, library):
    entry = (calibre_db.session.query(db.Books).filter(db.Books.uuid.like("%" + uuid + "%"))
             .filter(calibre_db.common_filters(allow_show_archived=True)).first())
    if entry is not None:
        js = render_template('json.txt', entry=entry)
        response = make_response(js)
        response.headers["Content-Type"] = "application/json; charset=utf-8"
        return response
    else:
        return ""


@opds.route("/opds/stats")
@requires_basic_auth_if_no_ano
def get_database_stats():
    stat = dict()
    stat['books'] = calibre_db.session.query(db.Books).filter(calibre_db.not_held()).count()
    stat['authors'] = calibre_db.session.query(db.Authors).count()
    stat['categories'] = calibre_db.session.query(db.Tags).count()
    stat['series'] = calibre_db.session.query(db.Series).count()
    return Response(json.dumps(stat), mimetype="application/json")


# Many reading apps sign in for the catalog and then ask for its pictures without the
# password. So each cover link carries a key made for one person and one book: it opens that
# cover, as long as the person may see the book, and nothing else. It stays the same, for apps
# that keep pictures by address, until the person's password or the server's secret key changes.

def _cover_key(user, book_id):
    secret = current_app.secret_key
    secret = secret if isinstance(secret, bytes) else str(secret).encode("utf-8")
    message = json.dumps(["opds-cover", user.id, str(book_id), user.password or ""])
    return "{}-{}".format(user.id, hmac.new(secret, message.encode("utf-8"), hashlib.sha256).hexdigest()[:32])


def _cover_key_user(book_id):
    """Who the key in this request was made for, or None when there is none that fits."""
    key = request.args.get("key", "")
    user_id = key.partition("-")[0]
    if not re.fullmatch("[0-9]{1,18}", user_id):
        return None
    user = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
    if user and hmac.compare_digest(_cover_key(user, book_id).encode("utf-8"), key.encode("utf-8")):
        return user
    return None


@opds.app_template_global()
def opds_cover_url(book_id):
    # Guests need no key: their covers are open while browsing without an account is on.
    key = None if current_user.is_anonymous else _cover_key(current_user, book_id)
    return url_for("opds.feed_get_cover", book_id=book_id, key=key)


def _cover_key_or_sign_in(f):
    signed_in = requires_basic_auth_if_no_ano(f)

    @wraps(f)
    def decorated(book_id):
        user = None if request.authorization else _cover_key_user(book_id)
        if user is None:
            return signed_in(book_id)
        g.flask_httpauth_user = user
        return f(book_id)
    return decorated


@opds.route("/opds/thumb_240_240/<book_id>")
@opds.route("/opds/cover_240_240/<book_id>")
@opds.route("/opds/cover_90_90/<book_id>")
@opds.route("/opds/cover/<book_id>")
@_cover_key_or_sign_in
def feed_get_cover(book_id):
    # feed.xml / json.txt link every book's cover AND thumbnail rel to this one
    # route, and it's used for every book in every catalog page (i.e. mostly
    # list/grid browsing, not single-cover detail views) -- MEDIUM is truthy
    # (so it already hits the cache/on-demand generation in
    # get_book_cover_internal) and keeps per-book cost down for that common
    # case, while still being plenty for the occasional single-cover view.
    return get_book_cover(book_id, constants.COVER_THUMBNAIL_MEDIUM)


@opds.route("/opds/readbooks")
@requires_basic_auth_if_no_ano
def feed_read_books():
    if not (auth.current_user().check_visibility(constants.SIDEBAR_READ_AND_UNREAD) and not auth.current_user().is_anonymous):
        return abort(403)
    off = _offset()
    result, pagination = read_books_page(int(off) / (int(config.config_books_per_page)) + 1, True)
    return render_xml_template('feed.xml', entries=result, pagination=pagination)


@opds.route("/opds/unreadbooks")
@requires_basic_auth_if_no_ano
def feed_unread_books():
    if not (auth.current_user().check_visibility(constants.SIDEBAR_READ_AND_UNREAD) and not auth.current_user().is_anonymous):
        return abort(403)
    off = _offset()
    result, pagination = read_books_page(int(off) / (int(config.config_books_per_page)) + 1, False)
    return render_xml_template('feed.xml', entries=result, pagination=pagination)


class FeedObject:
    def __init__(self, rating_id, rating_name):
        self.rating_id = rating_id
        self.rating_name = rating_name

    @property
    def id(self):
        return self.rating_id

    @property
    def name(self):
        return self.rating_name


def feed_search(term):
    if term:
        entries, __, pagination = calibre_db.get_search_results(term, config=config, offset=_offset(),
                                                                limit=int(config.config_books_per_page))
        return render_xml_template('feed.xml', searchterm=term, entries=entries, pagination=pagination)
    else:
        return render_xml_template('feed.xml', searchterm="")


# What XML 1.0 has no way to say, not even escaped. One such character in a title or a
# description made the whole feed unreadable.
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def render_xml_template(*args, **kwargs):
    currtime = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    xml = render_template(current_time=currtime, instance=config.config_calibre_web_title, constants=constants.sidebar_settings, *args, **kwargs)
    response = make_response(_NOT_XML.sub("", xml))
    response.headers["Content-Type"] = "application/atom+xml; charset=utf-8"
    return response


def render_xml_dataset(data_table, book_id):
    off = _offset()
    entries, __, pagination = calibre_db.fill_indexpage((int(off) / (int(config.config_books_per_page)) + 1), 0,
                                                        db.Books,
                                                        getattr(db.Books, data_table.__tablename__).any(data_table.id == book_id),
                                                        [db.Books.timestamp.desc()],
                                                        True, config.config_read_column)
    return render_xml_template('feed.xml', entries=entries, pagination=pagination)


def render_element_index(database_column, linked_table, folder):
    entries = calibre_db.session.query(func.upper(func.substr(database_column, 1, 1)).label('id'), None, None)
    # query = calibre_db.generate_linked_query(config.config_read_column, db.Books)
    if linked_table is not None:
        entries = entries.join(linked_table).join(db.Books)
    entries = entries.filter(calibre_db.common_filters()).group_by(func.upper(func.substr(database_column, 1, 1))).all()
    elements = [{'id': "00", 'name': _("All")}] if entries else []
    # Without a letter (an empty sort name) there is no address for the entry; "All" has it.
    elements += [{'id': entry.id, 'name': entry.id} for entry in entries if entry.id]
    elements, pagination = _page_of(elements)
    return render_xml_template('feed.xml',
                               letterelements=elements,
                               folder=folder,
                               pagination=pagination)
