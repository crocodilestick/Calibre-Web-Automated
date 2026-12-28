# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What CWA sends messages about, and the words it uses.

A new kind of message needs an entry in EVENTS and a text in _own_text(). The switches, the text
editor and its preview are built from those; notifications.tell() sends it.

An admin's own text holds the fields in braces, "{title} is here". It is filled in by replacing the
names listed in EVENTS and nothing else, never with str.format(), which would let a text reach into
the program.
"""

import re
from datetime import date

from flask_babel import format_date, gettext as _, ngettext

EVERYONE, ANSWERS, ADMIN = "everyone", "answers", "admin"


class Event:
    def __init__(self, who, fields, default=False, switch=None):
        self.who = who          # EVERYONE, ANSWERS (admins, and adults who answer a child's requests) or ADMIN
        self.fields = fields    # what an own text can hold
        self.default = default  # on until somebody turns it off
        self.switch = switch    # the event whose switch this one follows


# What went out before there were switches stays on; the rest has to be asked for.
EVENTS = {
    "approved": Event(EVERYONE, ("title", "author"), default=True),
    "declined": Event(EVERYONE, ("title", "author", "reason"), default=True),
    "failed": Event(EVERYONE, ("title", "author", "reason"), switch="declined"),
    "arrived": Event(EVERYONE, ("title", "author", "link"), default=True),
    "series": Event(EVERYONE, ("list", "link"), default=True),
    "new_books": Event(EVERYONE, ("count", "list", "link")),  # has a timetable for a switch
    "asked": Event(ANSWERS, ("person", "title", "author", "note", "link"), default=True),
    "request_failed": Event(ANSWERS, ("person", "title", "author", "reason", "link"), default=True),
    "import_failed": Event(ADMIN, ("count", "list")),
    "review": Event(ADMIN, ("count", "link")),
    "update": Event(ADMIN, ("version", "installed", "link")),
}
DIGEST = "new_books"
SWITCHES = [key for key, event in EVENTS.items() if event.switch is None and key != DIGEST]
ALERT_SWITCHES = [key for key in SWITCHES if EVENTS[key].who != EVERYONE]

MAX_TITLE = 200
MAX_BODY = 1500
_FIELD = re.compile(r"\{(\w+)\}")


def _book(v):
    return _("“%(title)s” by %(author)s", title=v["title"], author=v["author"]) if v.get("author") \
        else _("“%(title)s”", title=v["title"])


def _lines(*parts):
    return "\n".join(str(p) for p in parts if p)


def _own_text(key, v, n):
    """CWA's own (title, body), in the language of whoever it is for. ``n`` picks the plural."""
    if key == "approved":
        return _("Request approved"), _("Your request for %(book)s was approved.", book=_book(v))
    if key == "arrived":
        return _("Your book is here"), _lines(_("%(book)s is in the library.", book=_book(v)), v.get("link"))
    if key in ("declined", "failed"):
        return (_("Request declined") if key == "declined" else _("Request failed"),
                _lines(_book(v), v.get("reason")))
    if key == "asked":
        return _("New book request"), _lines(_("%(name)s asks for %(book)s.", name=v["person"], book=_book(v)),
                                             v.get("note"), v.get("link"))
    if key == "request_failed":
        return _("Requested book failed"), _lines(_("%(book)s, requested by %(name)s.", name=v["person"],
                                                    book=_book(v)), v.get("reason"), v.get("link"))
    if key == "new_books":
        return (ngettext("%(count)s new book", "%(count)s new books", n, count=v["count"]),
                _lines(v["list"], v.get("link")))
    if key == "series":
        return _("News about your series"), _lines(v["list"], v.get("link"))
    if key == "import_failed":
        return _("Import failed"), _lines(
            ngettext("%(count)s file could not be imported or converted:",
                     "%(count)s files could not be imported or converted:", n, count=v["count"]),
            v["list"], _("CWA keeps a copy in processed_books/failed."))
    if key == "review":
        return _("Books to review"), _lines(ngettext("%(count)s new book waits in Review.",
                                                     "%(count)s new books wait in Review.", n, count=v["count"]),
                                            v.get("link"))
    if key == "update":
        return _("CWA %(version)s is out", version=v["version"]), _lines(
            _("This server runs %(installed)s.", installed=v["installed"]), v.get("link"))
    raise KeyError(key)


def series_line(news):
    """An announced book as a line: "Rivers of London 11: In High Places, out July 6, 2027"."""
    book = "{} {:g}: {}".format(news["series"], news["position"], news["title"])
    if not news["release_date"]:
        return _("%(book)s, no date yet", book=book)
    when = date.fromisoformat(news["release_date"])
    if when <= date.today():
        return _("%(book)s, out now", book=book)
    return _("%(book)s, out %(date)s", book=book, date=when.year if news["date_rough"] else format_date(when, "long"))


def template(key):
    """CWA's own text with the fields in braces: where an admin's own text starts from."""
    return _own_text(key, {field: "{%s}" % field for field in EVENTS[key].fields}, 2)


def _fill(text, key, v):
    """``text`` with its fields filled in. A line that held only empty fields goes."""
    fields, kept = EVENTS[key].fields, []
    for line in text.splitlines():
        filled = _FIELD.sub(lambda m: str(v.get(m[1]) or "") if m[1] in fields else m[0], line)
        if filled.strip() or not line.strip():
            kept.append(filled)
    return "\n".join(kept).strip()


def compose(key, values, texts):
    """(title, body) for one event. ``texts`` are the admin's own: {event: {"title", "body"}}.
    A value may be a function: it is called here, in the reader's language."""
    v = {name: value() if callable(value) else value for name, value in values.items()}
    own = texts.get(key)
    if not own:
        return _own_text(key, v, v.get("count") or 0)
    return _fill(own["title"], key, v), _fill(own["body"], key, v) or _own_text(key, v, v.get("count") or 0)[1]


def listed(lines, total, most):
    """The first lines, and how many more there are."""
    rest = total - len(lines[:most])
    return "\n".join(lines[:most] + ([_("and %(count)s more", count=rest)] if rest > 0 else []))
