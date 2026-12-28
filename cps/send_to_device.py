# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A "Send to device" shelf that KOReader downloads from by itself.

Each user can have one private shelf for this. Its OPDS feed (/opds/send-to-device)
lists the books newest added first, which is what KOReader's "Sync catalog" needs: it
downloads entries from the top of the feed until it reaches the one it fetched last
time, into its sync folder. KOReader versions after 2026.07 have a Profiles action,
"Sync all OPDS catalogs", so a book added here in CWA can turn up on the device unasked.

The shelf is an ordinary shelf: books go on it with "Add to shelf" anywhere in CWA,
and it can be renamed. Its id is kept in the user's view_settings. Pairing a KOReader with the
CWA plugin makes it too, for its library sync downloads what is on it.
"""

from sqlalchemy.exc import InvalidRequestError, OperationalError
from sqlalchemy.orm.attributes import flag_modified

from . import logger, ub

log = logger.create()

SHELF_NAME = "Send to device"
_SETTINGS_KEY = "koreader"


def _stored_id(user):
    try:
        return int((user.view_settings or {}).get(_SETTINGS_KEY, {}).get("send_shelf"))
    except (TypeError, ValueError, AttributeError):
        return None


def send_shelf(user, create=False):
    """The user's Send to device shelf, made on request; None when there is none."""
    shelf_id = _stored_id(user)
    shelf = None
    if shelf_id:
        shelf = ub.session.query(ub.Shelf).filter(ub.Shelf.id == shelf_id,
                                                  ub.Shelf.user_id == int(user.id)).first()
    if shelf is None and not create:
        return None
    if shelf is None:
        shelf = ub.Shelf(name=SHELF_NAME, is_public=0, user_id=int(user.id))
        ub.session.add(shelf)
        try:
            ub.session.flush()
            settings = dict(user.view_settings or {})
            settings[_SETTINGS_KEY] = {**settings.get(_SETTINGS_KEY, {}), "send_shelf": shelf.id}
            user.view_settings = settings
            flag_modified(user, "view_settings")
            ub.session.commit()
        except (OperationalError, InvalidRequestError) as e:
            ub.session.rollback()
            log.error_or_exception("Could not create the Send to device shelf: {}".format(e))
            raise
    return shelf


def first_send_shelf(user):
    """Make the shelf for a user who never had one. A deleted one stays deleted."""
    if _stored_id(user) is None:
        send_shelf(user, create=True)
