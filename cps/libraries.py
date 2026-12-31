# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Libraries: which books are in which, and who sees what.

There is one calibre library underneath. A CWA library is a row in app.db (ub.Library) and
either belongs to one person or is shared:

* an adult's own library starts with every book there is; a child's starts empty. Only its
  owner changes it. Somebody else can offer a book, which the owner accepts or declines; any
  adult may change a child's.
* a shared library (Comics, Work, Kids) can be changed by every adult, and may have rules like
  a magic shelf's that fill it.

``holds()`` is the definition: what a library starts with, what its rules match and what was
added by hand, minus what was taken out by hand. Calibre knows nothing of it: no tags.

Who sees what:

* ``restriction()`` is part of ``CalibreDB._restrictions()``, which book_filter adds to every
  query of a request. A child's account (``User.limited()``) sees its own library and the ones
  an administrator ticked. An adult sees every book but the ones that are only in somebody
  else's private library. Administrators see all.
* ``chosen()`` only tidies the view. The web app's top bar sends a choice with each request and
  the lists marked ``follows_library`` narrow to it, to the adult's own library when nothing was
  chosen. A book's own page, edits and downloads ignore it.
* Kobo, OPDS and automatic emails follow ``device_restriction()``.

Imports write membership from scripts/library_books.py. Nobody has a library of their own until
there are two adults (``ub.LibrarySettings.personal``); an installation that already had several
accounts asks an administrator first.
"""

import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from functools import wraps

from flask import g, has_request_context, request
from sqlalchemy import and_, event, exists, false, func, or_, select, true

from . import config, constants, logger, magic_shelf, paths as cwa_paths, ub
from .cw_login import current_user

sys.path.insert(1, cwa_paths.scripts_dir())
import library_books  # noqa: E402
from library_books import ADDED, DECLINED, OFFERED, REMOVED, WEB, folder_key  # noqa: E402

log = logger.create()

CHOICE_HEADER = "X-CWA-Library"
EVERY_BOOK = "all"
EVERYTHING = true()
DEVICE_BLUEPRINTS = ("kobo", "opds")


# --- libraries and their books ---------------------------------------------------------

def get(library_id):
    return ub.session.query(ub.Library).filter(ub.Library.id == library_id).first()


def own(user):
    """The person's own library, or None."""
    if user.id is None:
        return None
    return ub.session.query(ub.Library).filter(ub.Library.owner_id == user.id).first()


def shared():
    return ub.session.query(ub.Library).filter(ub.Library.owner_id.is_(None)).all()


def _people():
    """{library id: account} of the libraries that belong to somebody."""
    return {library_id: user for library_id, user in ub.session.query(ub.Library.id, ub.User)
            .join(ub.User, ub.User.id == ub.Library.owner_id)}


def name_of(library):
    if library.owner_id is None:
        return library.name
    return ub.session.query(ub.User.name).filter(ub.User.id == library.owner_id).scalar() or ""


def _said(library, *states):
    """Books with a LibraryBook row in one of these states, or in any."""
    from . import db
    row = ub.LibraryBook
    found = select(row.id).where(row.library_id == library.id, row.book_id == db.Books.id,
                                 row.book_uuid == db.Books.uuid)
    if states:
        found = found.where(row.state.in_(states))
    return exists(found.correlate_except(row))


def holds(library, strict=False):
    """The condition on Books for the books in a library. With rules that can't be applied it
    keeps the books added by hand, or raises if ``strict``."""
    from . import db
    base = []
    if library.starts_until:
        base.append(db.Books.id <= library.starts_until)
    if library.rules:
        try:
            base.append(magic_shelf.build_strict_filter(library.rules, library.rules_user_id))
        except Exception as ex:  # an ordinary magic shelf skips such a rule and shows more
            if strict:
                raise
            log.error("The rules of the library “%s” can't be applied, showing the books added by hand: %s",
                      library.name, ex)
    if not base:
        return _said(library, ADDED)
    return or_(_said(library, ADDED), and_(or_(*base), ~_said(library), ~_unchecked()))


def _unchecked():
    """Books a child uploaded that no adult has let into the child's library. Rules leave them
    alone, or a file with the right tag would get into a shared library unseen."""
    from . import db
    found = select(ub.LibraryBook.id).join(ub.Library, ub.Library.id == ub.LibraryBook.library_id) \
        .join(ub.User, ub.User.id == ub.Library.owner_id) \
        .join(ub.BookAdded, and_(ub.BookAdded.book_id == ub.LibraryBook.book_id,
                                 ub.BookAdded.book_uuid == ub.LibraryBook.book_uuid,
                                 ub.BookAdded.user_id == ub.Library.owner_id)) \
        .where(ub.User.is_child == True,  # noqa: E712
               ub.LibraryBook.book_id == db.Books.id, ub.LibraryBook.book_uuid == db.Books.uuid,
               ub.LibraryBook.state.in_((OFFERED, DECLINED)))
    return exists(found.correlate(db.Books))


def of_book(book_id, libraries):
    """Which of these libraries hold a book."""
    from . import calibre_db, db
    libraries = list(libraries)
    if not libraries:
        return []
    row = calibre_db.session.query(*[holds(library).label("in_{}".format(n)) for n, library in enumerate(libraries)]) \
        .select_from(db.Books).filter(db.Books.id == book_id).first()
    return [library for library, inside in zip(libraries, row or ()) if inside]


# --- who sees what ---------------------------------------------------------------------

def allowed(user):
    """The libraries a limited account sees."""
    ticked = select(ub.LibraryAccess.library_id).where(ub.LibraryAccess.user_id == user.id)
    return ub.session.query(ub.Library).filter(or_(
        ub.Library.owner_id == user.id,
        and_(ub.Library.owner_id.is_(None), ub.Library.id.in_(ticked)))).all()


def restriction(user, strict=False):
    """What the account may see at all, as a condition on Books. No books if that can't be told,
    unless ``strict``, which raises."""
    if user.role_admin():
        return true()
    try:
        # Reading app.db here must not flush a change some route is in the middle of making.
        with ub.session.no_autoflush:
            if user.limited():
                return or_(false(), *[holds(library, strict) for library in allowed(user)])
            private = ub.session.query(ub.Library).filter(ub.Library.is_private == True,  # noqa: E712
                                                          ub.Library.owner_id != user.id).all()
            if not private:
                return true()
            hidden = {library.id for library in private}
            others = [library for library in ub.session.query(ub.Library) if library.id not in hidden]
            mine = [_said(library, OFFERED) for library in others if library.owner_id == user.id]
            return or_(and_(*[~holds(library) for library in private]), *[holds(library) for library in others], *mine)
    except Exception as ex:
        if strict:
            raise
        log.error("The libraries of %s can't be read, showing no books: %s", user.name, ex)
        return false()


def is_in_use():
    """Whether there is anything to choose between."""
    return ub.session.query(ub.Library.id).limit(2).count() > 1


def default(user):
    """The library an adult starts in, or None for every book."""
    if user.is_anonymous or user.limited() or not is_in_use():
        return None
    return own(user)


def choices(user):
    """The libraries this account can switch to: its own, the shared ones, the other people's."""
    if user.limited():
        found = allowed(user)
        return sorted(found, key=lambda lib: (lib.owner_id is None, name_of(lib).casefold())) if len(found) > 1 else []
    if not is_in_use():
        return shared()
    people = _people() if not user.is_anonymous else {}

    def order(library):
        kind = 0 if library.owner_id == user.id else 1 if library.owner_id is None else 2
        return kind, (people[library.id].name if library.id in people else library.name).casefold()
    return sorted((library for library in ub.session.query(ub.Library)
                   if library.owner_id is None or (library.id in people and (
                       library.owner_id == user.id or not library.is_private or user.role_admin()))), key=order)


def follows_library(view):
    """Mark an API route as a list that shows the library chosen in the top bar."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        wanted = request.headers.get(CHOICE_HEADER) or ""
        if wanted == EVERY_BOOK:
            g.chosen_library = None
        else:
            # One that is gone or was never theirs counts as no choice; the browser drops it too.
            g.chosen_library = next((library for library in choices(current_user) if str(library.id) == wanted), None) \
                if wanted else None
            if g.chosen_library is None:
                g.chosen_library = default(current_user)
        return view(*args, **kwargs)
    return wrapper


def chosen():
    """The library this request's lists show, or None for every book."""
    return getattr(g, "chosen_library", None) if has_request_context() else None


def device_library(user):
    """The library this adult's e-readers and automatic emails follow, or None for every book
    the account may see. A Kobo that syncs chosen shelves goes by those shelves."""
    return default(user)


def _on_device():
    if not has_request_context() or request.blueprint not in DEVICE_BLUEPRINTS:
        return None
    if request.blueprint == "kobo" and current_user.kobo_only_shelves_sync:
        return None
    return device_library(current_user)


def chosen_restriction():
    """What chosen(), or the library of the device that asks, adds to CalibreDB.common_filters()."""
    library = chosen() or _on_device()
    return EVERYTHING if library is None else holds(library)


def kobo_filter(user):
    """What belongs on this account's Kobo, or None when nothing narrows it. Raises when the
    rules of a library can't be applied: that is no reason to clear the device."""
    library = None if user.limited() or user.kobo_only_shelves_sync else device_library(user)
    if library is None:
        return None if user.role_admin() else restriction(user, strict=True)
    return and_(holds(library, strict=True), restriction(user, strict=True))


# --- changing a library ----------------------------------------------------------------

def may_change(user, library):
    """Whether this account may add and remove books without asking anybody."""
    if user.is_anonymous:
        return False
    if library.owner_id == user.id:
        return True
    if user.limited():
        return False
    return library.owner_id is None or _is_child(library.owner_id)


def _is_child(user_id):
    user = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
    return user is not None and user.limited()


def targets(user):
    """[(library, asks first)] this account can put a book into. Someone who always accepts
    from this person isn't asked."""
    if user.is_anonymous:
        return []
    if user.limited():
        mine = own(user)
        return [(mine, False)] if mine else []
    trusted = {i for (i,) in ub.session.query(ub.LibraryTrust.user_id)
               .filter(ub.LibraryTrust.from_user_id == user.id)}
    people = _people()
    found = []
    for library in ub.session.query(ub.Library):
        if library.owner_id is None or library.id in people:
            asks = not may_change(user, library) and library.owner_id not in trusted
            found.append((library, asks))
    return sorted(found, key=lambda t: (0 if t[0].owner_id == user.id else 1 if t[0].owner_id is None else 2,
                                        (people[t[0].id].name if t[0].id in people else t[0].name).casefold()))


class NotATarget(ValueError):
    """The account can't put books into this library."""


def checked_targets(user, library_ids):
    """The ids, if this account may put a book into each of them. Raises NotATarget."""
    if not isinstance(library_ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in library_ids):
        raise NotATarget("libraries must be a list of ids")
    known = {library.id for library, _asks in targets(user)}
    if set(library_ids) - known:
        raise NotATarget("This library is gone, or you can't put books into it")
    return sorted(set(library_ids))


def _raw():
    """The DBAPI connection of the current app.db transaction, for scripts/library_books.py."""
    ub.session.flush()
    return ub.session.connection().connection.driver_connection


def put(user, books, library_ids):
    """Put books into libraries as this account, or offer them where the owner is asked first.
    Returns (added to, offered to): library ids. The caller commits."""
    asks = {library.id: first for library, first in targets(user)}
    mine = own(user)
    if mine is not None and mine.id in library_ids:
        _unhide(user, [book.id for book in books])
    con = _raw()
    added, offered = [], []
    for library_id in library_ids:
        first = asks[library_id]
        (offered if first else added).append(library_id)
        for book in books:
            library_books.write(con, library_id, book.id, book.uuid, OFFERED if first else ADDED, user.id, WEB)
            if not first:
                library_books.resend(con, library_id, book.id)
    _forget_results(added)
    return added, offered


def _unhide(user, book_ids):
    """Books someone takes into their own library show again there and on their Kobo, even when
    they had hidden them (ArchivedBook) before. The caller commits."""
    rows = ub.session.query(ub.ArchivedBook).filter(
        ub.ArchivedBook.user_id == user.id, ub.ArchivedBook.book_id.in_(book_ids),
        ub.ArchivedBook.is_archived == True).all()  # noqa: E712
    for row in rows:
        row.is_archived, row.last_modified = False, datetime.now(timezone.utc)
        ub.session.query(ub.KoboSyncedBooks).filter(
            ub.KoboSyncedBooks.user_id == user.id, ub.KoboSyncedBooks.book_id == row.book_id).delete()


def take_out(user, books, library):
    """Take books out of a library this account may change. The caller commits."""
    con = _raw()
    for book in books:
        library_books.write(con, library.id, book.id, book.uuid, ADDED, user.id, WEB)
        ub.session.query(ub.LibraryBook).filter(
            ub.LibraryBook.library_id == library.id, ub.LibraryBook.book_id == book.id).update(
            {"state": REMOVED, "by_user_id": user.id, "at": library_books.now()}, synchronize_session=False)
    _forget_results([library.id])


def forget_book(book_id):
    """A book was deleted. The caller commits."""
    ub.session.query(ub.LibraryBook).filter(ub.LibraryBook.book_id == book_id).delete()
    ub.session.query(ub.BookAdded).filter(ub.BookAdded.book_id == book_id).delete()


def merged_into(book, kept):
    """Whoever has ``book`` gets ``kept``, which it is merged into. What waits for an answer, or
    got a no, is about ``kept`` from now on. The caller commits."""
    con = _raw()
    for library in of_book(book.id, ub.session.query(ub.Library).all()):
        library_books.write(con, library.id, kept.id, kept.uuid, ADDED, None, "merge")
        library_books.resend(con, library.id, kept.id)
    for row in ub.session.query(ub.LibraryBook).filter(
            ub.LibraryBook.book_id == book.id, ub.LibraryBook.book_uuid == book.uuid,
            ub.LibraryBook.state.in_((OFFERED, DECLINED))).all():
        library_books.write(con, row.library_id, kept.id, kept.uuid, row.state, row.by_user_id, row.via)


def others_with(book_id, user):
    """The libraries of other people that hold a book: deleting it takes it from them."""
    people = _people()
    return of_book(book_id, [library for library in ub.session.query(ub.Library)
                             if library.id in people and library.owner_id != user.id])


def delete_problem(book_id, user):
    """Why this account can't delete a book for everyone, or None."""
    if user.role_admin():
        return None
    names = sorted(name_of(library) for library in others_with(book_id, user)
                   if not library.is_private and not user.limited())
    if names:
        return "This book is also in the library of {}. Remove it from yours, or ask an administrator to " \
               "delete it for everyone.".format(names[0] if len(names) == 1 else
                                                "{} and {}".format(", ".join(names[:-1]), names[-1]))
    if others_with(book_id, user):
        return "This book is also in another library, so only an administrator can delete it for everyone."
    return None


def place_requested(user, book, library_ids, arrived):
    """Put a requested book into the libraries its asker chose, None for their own. The file may have
    come in as a loose book: then it leaves everybody else's again. That goes only for a book that
    ``arrived`` after the request; one that was here before stays in the libraries that have it."""
    known = {library.id for library, _asks in targets(user)}
    mine = own(user)
    wanted = [i for i in library_ids if i in known] if library_ids is not None else [mine.id] if mine else []
    added = ub.session.query(ub.BookAdded).filter(ub.BookAdded.book_id == book.id,
                                                  ub.BookAdded.book_uuid == book.uuid).first()
    if arrived and added is not None and added.user_id is None:
        added.user_id, added.via = user.id, WEB
        if wanted:
            ub.session.query(ub.LibraryBook).filter(
                ub.LibraryBook.book_id == book.id, ub.LibraryBook.via == library_books.LOOSE).delete()
    put(user, [book], wanted)
    ub.session.commit()


def added_by(book_id, book_uuid):
    """The name of who added a book, or None."""
    return ub.session.query(ub.User.name).join(ub.BookAdded, ub.BookAdded.user_id == ub.User.id).filter(
        ub.BookAdded.book_id == book_id, ub.BookAdded.book_uuid == book_uuid).scalar()


def _forget_results(library_ids):
    """Drop the stored magic shelf results of the accounts that see only these libraries."""
    limited = select(ub.User.id).where(ub.User.is_child == True, or_(  # noqa: E712
        ub.User.id.in_(select(ub.Library.owner_id).where(ub.Library.id.in_(library_ids))),
        ub.User.id.in_(select(ub.LibraryAccess.user_id).where(ub.LibraryAccess.library_id.in_(library_ids)))))
    ub.session.query(ub.MagicShelfCache).filter(ub.MagicShelfCache.user_id.in_(limited)).delete(
        synchronize_session=False)


# --- offers ----------------------------------------------------------------------------

def offers(user):
    """[(LibraryBook, name of who offers it)] waiting for this person's answer, newest first."""
    mine = own(user)
    if mine is None or user.limited():
        return []
    return ub.session.query(ub.LibraryBook, ub.User.name) \
        .outerjoin(ub.User, ub.User.id == ub.LibraryBook.by_user_id) \
        .filter(ub.LibraryBook.library_id == mine.id, ub.LibraryBook.state == OFFERED) \
        .order_by(ub.LibraryBook.at.desc(), ub.LibraryBook.id.desc()).all()


def answer(user, book_ids, accept):
    """Accept or decline offers. Returns the ids that were waiting. The caller commits."""
    waiting = [row for row, _name in offers(user) if row.book_id in set(book_ids)]
    for row in waiting:
        row.state, row.at = ADDED if accept else DECLINED, library_books.now()
    if accept and waiting:
        _unhide(user, [row.book_id for row in waiting])
        con = _raw()
        for row in waiting:
            library_books.resend(con, row.library_id, row.book_id)
    return [row.book_id for row in waiting]


def trust(user, from_user_id, on):
    """Always accept from this person, or ask again. The caller commits."""
    if on:
        ub.session.merge(ub.LibraryTrust(user_id=user.id, from_user_id=from_user_id))
    else:
        ub.session.query(ub.LibraryTrust).filter(ub.LibraryTrust.user_id == user.id,
                                                 ub.LibraryTrust.from_user_id == from_user_id).delete()


def approver_of(user):
    """Ids of the children whose requests this adult answers."""
    if user.limited() or user.is_anonymous:
        return set()
    return {i for (i,) in ub.session.query(ub.ChildApprover.child_id)
            .join(ub.User, ub.User.id == ub.ChildApprover.child_id)
            .filter(ub.ChildApprover.user_id == user.id, ub.User.is_child == True)}  # noqa: E712


def answers_for(user):
    """Ids of the children whose requests this adult hears of: the ones naming them, and all of
    them for an administrator."""
    if user.role_admin():
        return {i for (i,) in ub.session.query(ub.User.id).filter(ub.User.is_child == True)}  # noqa: E712
    return approver_of(user)


def checks_uploads(user):
    """Whether what this account uploads waits for an adult."""
    return not user.is_anonymous and user.limited() and bool(user.check_uploads)


def child_uploads(user):
    """[(LibraryBook, child's name, child's id)] of children's uploads that wait for this adult,
    newest first."""
    children = answers_for(user)
    if not children:
        return []
    return ub.session.query(ub.LibraryBook, ub.User.name, ub.User.id) \
        .join(ub.Library, ub.Library.id == ub.LibraryBook.library_id) \
        .join(ub.User, ub.User.id == ub.Library.owner_id) \
        .filter(ub.Library.owner_id.in_(children), ub.LibraryBook.state == OFFERED) \
        .order_by(ub.LibraryBook.at.desc(), ub.LibraryBook.id.desc()).all()


def answer_uploads(user, child_id, book_ids, accept):
    """Let a child's uploads into its library, or not. Returns the ids that were waiting. The
    caller commits."""
    waiting = [row for row, _name, whose in child_uploads(user) if whose == child_id and row.book_id in set(book_ids)]
    if not waiting:
        return []
    for row in waiting:
        row.state, row.at, row.by_user_id = ADDED if accept else DECLINED, library_books.now(), user.id
    if accept:
        # The rules of shared libraries may take the books in from now on as well.
        joined = [waiting[0].library_id] + [library.id for library in shared() if library.rules]
        con = _raw()
        for row in waiting:
            for library_id in joined:
                library_books.resend(con, library_id, row.book_id)
        ub.session.query(ub.MagicShelfCache).delete()
    return [row.book_id for row in waiting]


def own_uploads(child):
    """This child's uploads that wait for an adult or were turned down, newest first."""
    mine = own(child)
    if mine is None:
        return []
    return ub.session.query(ub.LibraryBook).filter(
        ub.LibraryBook.library_id == mine.id, ub.LibraryBook.state.in_((OFFERED, DECLINED))) \
        .order_by(ub.LibraryBook.at.desc(), ub.LibraryBook.id.desc()).all()


# --- accounts --------------------------------------------------------------------------

def _metadata_db():
    return os.path.join(config.config_calibre_dir or cwa_paths.library_dir(), "metadata.db")


def _highest_book_id():
    try:
        return library_books.highest_book_id(_metadata_db())
    except Exception as ex:
        log.error("Could not read the newest book id: %s", ex)
        return 0


def settings():
    row = ub.session.query(ub.LibrarySettings).first()
    if row is None:
        row = ub.LibrarySettings(id=1, loose_to_all=True)
        ub.session.add(row)
    if row.adopt_after is None and os.path.exists(_metadata_db()):
        row.adopt_after = _highest_book_id()
        ub.session.commit()
    return row


def _adults(connection, but=None):
    users = ub.User.__table__
    return [row[0] for row in connection.execute(select(users.c.id).where(
        func.coalesce(users.c.is_child, 0) == 0, users.c.role.op("&")(constants.ROLE_ANONYMOUS) == 0,
        users.c.id != (but or 0)))]


def _give(connection, user_ids, starts_until):
    libraries = ub.Library.__table__
    have = {row[0] for row in connection.execute(select(libraries.c.owner_id))}
    for user_id in user_ids:
        if user_id not in have:
            connection.execute(libraries.insert().values(owner_id=user_id, name="", icon="",
                                                         starts_until=starts_until, is_private=False))


@event.listens_for(ub.User, "after_insert")
def _new_account(_mapper, connection, user):
    """Every way to create an account comes through here: a child gets its own library, an adult
    one when adults have them, which starts with the second adult."""
    if (user.role or 0) & constants.ROLE_ANONYMOUS:
        return
    if user.is_child:
        _give(connection, [user.id], 0)
        return
    table = ub.LibrarySettings.__table__
    row = connection.execute(select(table.c.id, table.c.personal)).first()
    others = _adults(connection, but=user.id)
    if row is not None and row[1] is None and len(others) == 1:
        connection.execute(table.update().values(personal=True))
        _give(connection, others + [user.id], _highest_book_id())
    elif row is not None and row[1]:
        _give(connection, [user.id], _highest_book_id())


def needs_decision():
    """Several adults, and nobody has said yet whether each gets a library."""
    return settings().personal is None and len(_adults(ub.session.connection())) > 1


def set_personal(on):
    """Give every adult a library of their own with every book, or take those away. The books
    stay. The caller commits."""
    settings().personal = on
    ub.session.flush()
    adults = _adults(ub.session.connection())
    if on:
        _give(ub.session.connection(), adults, _highest_book_id())
    else:
        for library in ub.session.query(ub.Library).filter(ub.Library.owner_id.in_(adults)):
            delete(library)
    ub.session.expire_all()


def set_child(user, child):
    """Make an account a child's, whose library starts empty, or an adult's, whose library
    starts with every book. The caller commits."""
    if bool(user.is_child) == child:
        return
    user.is_child = child
    ub.session.flush()
    library = own(user)
    if library is not None:
        delete(library)
    ub.session.query(ub.LibraryAccess).filter(ub.LibraryAccess.user_id == user.id).delete()
    ub.session.query(ub.ChildApprover).filter(or_(ub.ChildApprover.child_id == user.id,
                                                  ub.ChildApprover.user_id == user.id)).delete()
    if child and user.kobo_sync_public_shelves:  # a child gets no public shelves: take them off the Kobo
        from . import kobo_sync_status
        kobo_sync_status.update_on_public_shelves_change(user.id, 1, 0)
        user.kobo_sync_public_shelves = 0
    if not user.role_anonymous() and (child or settings().personal):
        _give(ub.session.connection(), [user.id], 0 if child else _highest_book_id())
    forget_results([user.id])


def set_access(user, library_ids):
    """Tick the shared libraries a child sees. The caller commits."""
    ub.session.query(ub.LibraryAccess).filter(ub.LibraryAccess.user_id == user.id).delete()
    for library_id in set(library_ids):
        ub.session.add(ub.LibraryAccess(user_id=user.id, library_id=library_id))
    forget_results([user.id])


def set_approvers(child, user_ids):
    """Name the adults who answer a child's requests. The caller commits."""
    ub.session.query(ub.ChildApprover).filter(ub.ChildApprover.child_id == child.id).delete()
    for user_id in set(user_ids):
        ub.session.add(ub.ChildApprover(child_id=child.id, user_id=user_id))


def forget_results(user_ids):
    """Drop the stored magic shelf results of these accounts; their counts are out of date."""
    if user_ids:
        ub.session.query(ub.MagicShelfCache).filter(
            ub.MagicShelfCache.user_id.in_(user_ids)).delete(synchronize_session=False)


def delete(library):
    """Delete a library; its books stay. The caller commits."""
    for table in (ub.LibraryBook, ub.LibraryAccess):
        ub.session.query(table).filter(table.library_id == library.id).delete()
    ub.session.delete(library)
    ub.session.flush()


def forget_user(user, heir_id=None):
    """An account is being deleted. ``heir_id``: the administrator whose shelves the rules of
    its shared libraries are read with from now on. The caller commits."""
    library = own(user)
    if library is not None:
        delete(library)
    for table in (ub.LibraryAccess, ub.LibraryTrust):
        ub.session.query(table).filter(table.user_id == user.id).delete()
    ub.session.query(ub.LibraryTrust).filter(ub.LibraryTrust.from_user_id == user.id).delete()
    ub.session.query(ub.ChildApprover).filter(or_(ub.ChildApprover.child_id == user.id,
                                                  ub.ChildApprover.user_id == user.id)).delete()
    ub.session.query(ub.Library).filter(ub.Library.rules_user_id == user.id).update({"rules_user_id": heir_id})


# --- folders ---------------------------------------------------------------------------

def folder_problem(name, library_id=None, user_id=None):
    """Why a shared library (or, with user_id, an account) can't have this name, or None: it is
    also the name of its folder below the ingest folder."""
    key = folder_key(name)
    if user_id is None:
        if "/" in name or "\\" in name or key.startswith("."):
            return "The name is also the name of a folder: no slashes, no dot in front"
        if re.search(r'[<>:"|?*]|\.$', name):  # its folder would be unusable from Windows
            return "The name is also the name of a folder, and Windows allows none with < > : \" | ? * or a dot at the end"
        if any(folder_key(other) == key for (other,) in ub.session.query(ub.User.name)):
            return "“{}” is also the name of an account, and both would use the same folder".format(name)
    if any(folder_key(library.name) == key and library.id != library_id for library in shared()):
        return "There is already a library named “{}”".format(name) if user_id is None else \
            "“{}” is also the name of a library, and both would use the same folder".format(name)
    return None


def _own_originals():
    """CWA's own originals folder when it is the one in use, or None for one somebody mounted."""
    root = cwa_paths.originals_dir()
    return root if root == cwa_paths.default_originals_dir() else None


def find_folder(root, name):
    """The folder in root that counts as this library's (any case, any Unicode form), or None."""
    try:
        with os.scandir(root) as entries:
            return next((e.path for e in entries if folder_key(e.name) == folder_key(name) and e.is_dir()), None)
    except OSError:
        return None


def _make_folder(root, name):
    if os.path.isdir(root) and not find_folder(root, name):
        try:
            os.mkdir(os.path.join(root, name))
        except OSError as ex:
            log.warning("Could not create the folder of library '%s' in %s: %s", name, root, ex)


def folder_name(library):
    """The name of the folders this library has, or None for an account's name that is no folder."""
    name = name_of(library)
    return name if name and "/" not in name and not name.startswith(".") else None


def folder_missing(library):
    """True when books can't be dropped into this library's ingest folder, because there is none."""
    name = folder_name(library)
    return bool(name) and find_folder(cwa_paths.ingest_dir(), name) is None


def make_folders(library, originals=True):
    """Give a library its folder in the ingest folder and in the originals folder. A failure is
    only logged: the library works without."""
    name = folder_name(library)
    if name:
        _make_folder(cwa_paths.ingest_dir(), name)
        if originals:
            _make_folder(cwa_paths.originals_dir(), name)


def drop_folders(name):
    """Remove the empty folders of a library that is gone or has another name now, but nothing
    from an originals folder somebody mounted."""
    for root in filter(None, (cwa_paths.ingest_dir(), _own_originals())):
        old = find_folder(root, name)
        try:
            if old:
                os.rmdir(old)
        except OSError:
            pass  # it still holds files


def renamed(library, old_name):
    """The library, or the person it belongs to, has a new name."""
    name = folder_name(library)
    if name and folder_key(name) != folder_key(old_name):
        make_folders(library, originals=bool(find_folder(cwa_paths.originals_dir(), old_name)))
        drop_folders(old_name)


def start():
    """At startup: the settings row, and folders for libraries that have none."""
    settings()
    ub.session.commit()
    for library in ub.session.query(ub.Library):
        make_folders(library)


ADOPT_SECONDS = 600


def start_worker(app):
    """Every ten minutes, in the leading web worker: put books that no import recorded (added with
    desktop calibre, say) where loose books go, and make missing folders."""
    from .services import scheduler_leader

    def loop():
        while True:
            time.sleep(ADOPT_SECONDS)
            if not scheduler_leader.is_leader():
                continue
            try:
                with app.app_context():
                    start()
                found = library_books.adopt(ub.app_DB_path, _metadata_db())
                if found:
                    log.info("%s book(s) nobody recorded went where loose books go", found)
            except Exception as ex:  # never let a bad tick stop the worker
                log.warning("Looking for books nobody recorded failed: %s", ex)
    threading.Thread(target=loop, name="cwa-libraries", daemon=True).start()


# --- shelves that rules use ------------------------------------------------------------

def _shelf_ids(rules):
    """Ids of the ordinary shelves a rule set mentions."""
    found = set()
    for rule in (rules or {}).get("rules") or []:
        if "condition" in rule:
            found |= _shelf_ids(rule)
        elif rule.get("id") == "shelf":
            try:
                found.add(int(rule.get("value")))
            except (TypeError, ValueError):
                pass
    return found


def needs_shelf(shelf_id):
    """Why this ordinary shelf can't be deleted, or None if it can: SQLite may give its id to
    the next shelf anyone creates."""
    for library in shared():
        if shelf_id in _shelf_ids(library.rules):
            return "The library “{}” uses this shelf. Change the library's rules first.".format(library.name)
    return None
