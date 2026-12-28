# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Where the pages of the classic interface (4.x) went.

Bookmarks, links in old emails and reverse-proxy dashboards still name their addresses, so each
one sends its visitor to the page of the web app (cps/spa.py) that replaced it. Classic pages
whose address the app has too, such as /book/3, need no entry.
"""

from datetime import date, timedelta

from flask import Blueprint, redirect, request
from werkzeug.exceptions import NotFound

from . import calibre_db, db, spa
from .cw_login import current_user

old_links = Blueprint("old_links", __name__)

# Classic book lists (/<data>/<sort>/<id>) that became a browse page or a reading list.
_BROWSE = {
    "author": "authors", "series": "series", "category": "tags", "publisher": "publishers",
    "language": "languages", "ratings": "ratings", "formats": "formats",
}
_LISTS = {
    "hot": "hot", "rated": "rated", "discover": "discover", "read": "read", "unread": "unread",
    "archived": "archived", "download": "downloads",
}


def _books_list(data, sort_param, book_id=None, page=1):
    if data in _BROWSE:
        return "browse/{}/{}".format(_BROWSE[data], book_id) if book_id else "browse/{}".format(_BROWSE[data])
    if data in _LISTS:
        return "lists/{}".format(_LISTS[data])
    if data in ("newest", "root"):
        return ""
    if data == "search":
        return _search()
    if data == "advsearch":
        return ""
    raise NotFound()


def _search():
    query = (request.args.get("query") or "").strip()
    return ("search", {"q": query}) if query else "search"


def _names(field, relationship, table):
    """The names behind ?field=<id>&field=<id>, of books this reader may see."""
    ids = [int(i) for i in request.args.getlist(field) if i.isdigit()]
    if not ids or not current_user.is_authenticated:
        return []
    rows = calibre_db.session.query(table.name).select_from(db.Books).join(relationship) \
        .filter(table.id.in_(ids), calibre_db.common_filters()).distinct()
    return sorted(name for name, in rows)


def _year(field, days):
    """The year of a date, which itself was left out of the search."""
    try:
        return (date.fromisoformat(request.args.get(field) or "") + timedelta(days=days)).year
    except (ValueError, OverflowError):
        return ""


def _advanced_search():
    """The Advanced search page's address: the same choices, made with the Filter button
    (frontend/src/lib/filters.ts names them)."""
    args = request.args
    since, until = _year("pubdate_from", 1), _year("pubdate_to", -1)
    query = {
        "q": args.get("title") or args.get("author") or args.get("publisher"),
        "about": args.get("description"),
        "read": args.get("read_status") if args.get("read_status") in ("read", "unread") else None,
        "stars": args.get("rating_min") if args.get("rating_min") in ("1", "2", "3", "4", "5") else None,
        "rated": "no" if args.get("rating_max") == "0" else None,
        "files": args.get("files") if args.get("files") in ("none", "some") else None,
        "year": "{}..{}".format(since, until) if since or until else None,
        "tag": _names("tag", db.Books.tags, db.Tags),
        "tags": "all" if len(args.getlist("tag")) > 1 else None,
        "notag": _names("exclude_tag", db.Books.tags, db.Tags),
        "series": _names("series", db.Books.series, db.Series),
        "lang": args.getlist("language"),
        "format": [f.upper() for f in args.getlist("format")],
        "sort": args.get("sort"),
    }
    query = {key: value for key, value in query.items() if value}
    return ("search" if "q" in query else "", query)


# Classic address -> path inside the app, with the {arguments} of the address filled in; or a
# function returning the path or (path, query).
PAGES = {
    "/page/<int:page>": "",
    "/<data>/<sort_param>": _books_list,
    "/<data>/<sort_param>/": _books_list,
    "/<data>/<sort_param>/<book_id>": _books_list,
    "/<data>/<sort_param>/<book_id>/<int:page>": _books_list,
    "/author": "browse/authors",
    "/series": "browse/series",
    "/category": "browse/tags",
    "/publisher": "browse/publishers",
    "/language": "browse/languages",
    "/ratings": "browse/ratings",
    "/formats": "browse/formats",
    "/downloadlist": "lists/downloads",
    "/magicshelf": "magic-shelves/new",
    "/magicshelf/<int:shelf_id>": "magic-shelves/{shelf_id}",
    "/magicshelf/<int:shelf_id>/<sort_param>": "magic-shelves/{shelf_id}",
    "/magicshelf/<int:shelf_id>/<sort_param>/<int:page>": "magic-shelves/{shelf_id}",
    "/me": "settings",
    "/me/profile-picture": "settings",
    "/kosync": "settings/koreader",
    "/kobo_auth/generate_auth_token/<int:user_id>": "settings",
    "/remote/login": "remote",
    "/advsearch": "",
    "/search/advanced": _advanced_search,
    "/shelf/<int:shelf_id>": "shelves/{shelf_id}",
    "/shelf/<int:shelf_id>/<sort_param>": "shelves/{shelf_id}",
    "/shelf/<int:shelf_id>/<sort_param>/<int:page>": "shelves/{shelf_id}",
    "/simpleshelf/<int:shelf_id>": "shelves/{shelf_id}",
    "/shelf/edit/<int:shelf_id>": "shelves/{shelf_id}",
    "/shelf/order/<int:shelf_id>": "shelves/{shelf_id}",
    "/shelf/create": lambda: ("shelves", {"new": "1"}),
    "/admin/book/<int:book_id>": "book/{book_id}/edit",
    "/stats": "admin/stats",
    "/package-versions": "admin/server",
    "/duplicates": "admin/duplicates",
    "/admin/dbconfig": "admin/libraries/folders",
    "/admin/viewconfig": "admin/view",
    "/admin/usertable": "admin/users",
    "/admin/user/new": "admin/users",
    "/admin/user/<int:user_id>": "admin/users/{user_id}",
    "/admin/mailsettings": "admin/mail",
    "/admin/scheduledtasks": "admin/maintenance",
    "/admin/logfile": "admin/logs",
    "/admin/hardcover/review-matches": "admin/review/hardcover",
    "/cwa-settings": "admin",
    "/cwa-switch-theme": "",
    "/cwa-logs/read/<log_filename>": "admin/logs",
    "/cwa-stats-show": "admin/stats",
    "/cwa-stats-show/<path:table>": "admin/stats",
    "/cwa-convert-library-overview": "admin/tasks",
    "/cwa-convert-library/log-archive": "admin/tasks",
    "/cwa-epub-fixer-overview": "admin/tasks",
    "/cwa-epub-fixer/log-archive": "admin/tasks",
}


def _to(target):
    path, query = target if isinstance(target, tuple) else (target, {})
    # 302: a browser never asks again after a 301, and these addresses may get new uses.
    return redirect(spa.address(path, **query))


def _view(target):
    return lambda **args: _to(target(**args) if callable(target) else target.format(**args))


for _number, (_rule, _target) in enumerate(PAGES.items()):
    old_links.add_url_rule(_rule, "page_{}".format(_number), _view(_target))


@old_links.before_app_request
def classic_search():
    """The app's search page has the address of the classic one, but asks with ?q=."""
    if request.path == "/search" and "query" in request.args and request.method in ("GET", "HEAD"):
        return _to(_search())
    return None
