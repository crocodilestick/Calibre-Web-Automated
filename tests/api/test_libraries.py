# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Libraries: who has which book, who sees what, and who may change it.

"sam" is an adult and "kid" a child; admin, reader and german are adults too (reader may not see
Secret Diary). Every adult has a library of their own that starts with the five books. The shared
library "Kids" has a rule for the "Classic" books, Emma (3) and Der Process (4), and kid may see it.
"""

import base64
from datetime import datetime, timedelta

import pytest

from conftest import PASSWORD, _add_user, login, user_id
from test_book_filter import _telling, _walk, as_user, offline  # noqa: F401
from test_restricted_books import HIDDEN, TOKEN, VISIBLE, files  # noqa: F401

pytestmark = pytest.mark.unit

ALL = [1, 2, 3, 4, 5]
KIDS = [3, 4]


def rule(field, operator, value):
    return {"id": field, "field": field, "type": "string", "input": "text", "operator": operator, "value": value}


def rules(*items, condition="AND"):
    return {"condition": condition, "rules": list(items)}


CLASSICS = rules(rule("tag", "equal", "Classic"))
NEW_TABLES = ("Library", "LibraryBook", "LibraryAccess", "LibraryTrust", "ChildApprover", "BookAdded")


@pytest.fixture
def home(api_app, tmp_path, monkeypatch):
    """The household; the ids of its libraries by name."""
    from cps import constants, libraries, paths, ub
    ingest, originals = tmp_path / "ingest", tmp_path / "originals"
    ingest.mkdir()
    originals.mkdir()
    monkeypatch.setattr(paths, "ingest_dir", lambda: str(ingest))
    monkeypatch.setattr(paths, "default_originals_dir", lambda: str(originals))
    monkeypatch.setattr(paths, "originals_dir", lambda: str(originals))
    role = constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_UPLOAD | constants.ROLE_EDIT_SHELFS \
        | constants.ROLE_EDIT | constants.ROLE_DELETE_BOOKS
    libraries.settings()
    _add_user(ub, "sam", role=role)
    kid = _add_user(ub, "kid", role=role)
    libraries.set_personal(True)
    libraries.set_child(ub.session.get(ub.User, kid.id), True)
    ub.session.add(ub.Library(name="Kids", rules=CLASSICS, rules_user_id=user_id(ub, "admin")))
    ub.session.flush()
    # Accounts other test files left behind have none.
    for library in ub.session.query(ub.Library).all():
        if libraries.name_of(library) not in ("admin", "reader", "german", "sam", "kid", "Kids"):
            libraries.delete(library)
    ids = {libraries.name_of(library): library.id for library in ub.session.query(ub.Library)}
    ub.session.add(ub.LibraryAccess(user_id=kid.id, library_id=ids["Kids"]))
    ub.session.commit()
    yield ids
    ub.session.rollback()
    gone = [user_id(ub, name) for name in ("sam", "kid")]
    for model in (ub.KoboReadingState, ub.ReadBook, ub.ArchivedBook, ub.KoboSyncedBooks, ub.KoboWithheldBook,
                  ub.MagicShelfCache, ub.Downloads, ub.MagicShelf):
        for row in ub.session.query(model).filter(model.user_id.in_(gone)).all():
            ub.session.delete(row)
    for name in NEW_TABLES:
        ub.session.query(getattr(ub, name)).delete()
    ub.session.query(ub.User).filter(ub.User.id.in_(gone)).delete()
    libraries.settings().personal = False
    libraries.settings().loose_to_all = True
    ub.session.commit()


@pytest.fixture
def as_client(api_app, home):
    """as_client("sam"): a signed-in browser."""
    def enter(name):
        client = api_app.test_client()
        login(client, name)
        return client
    return enter


@pytest.fixture
def admin(as_client):
    return as_client("admin")


@pytest.fixture
def sam(as_client):
    return as_client("sam")


@pytest.fixture
def kid(as_client):
    return as_client("kid")


def _get(client, path, library=None):
    response = client.get("/api/v1" + path, headers={} if library is None else {"X-CWA-Library": str(library)})
    assert response.status_code == 200, (path, response.get_json())
    return response.get_json()


def _ids(body):
    return sorted(item["id"] for item in body["items"])


def _shown(client, library=None):
    return _ids(_get(client, "/books", library))


def _add(client, books, *libraries):
    response = client.post("/api/v1/libraries/add", json={"book_ids": books, "libraries": list(libraries)})
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _remove(client, books, library, **more):
    return client.post(f"/api/v1/libraries/{library}/remove", json={"book_ids": books, **more})


def _set_rules(library, new):
    from cps import ub
    ub.session.get(ub.Library, library).rules = new
    ub.session.commit()


# ---------------------------------------------------------------------------
# Your own library, and looking elsewhere
# ---------------------------------------------------------------------------

def test_everybody_starts_in_their_own_library(sam, admin, home):
    assert _shown(sam) == _shown(admin) == ALL
    assert _remove(sam, [1, 2], home["sam"]).status_code == 200
    assert _shown(sam) == [3, 4, 5] and _shown(admin) == ALL
    assert _shown(sam, "all") == ALL
    assert {b["id"] for b in _get(sam, "/books", "all")["items"] if b["mine"]} == {3, 4, 5}
    assert not any("mine" in b for b in _get(sam, "/books")["items"])
    assert _shown(sam, home["Kids"]) == KIDS
    assert _shown(sam, home["admin"]) == ALL and _shown(admin, home["sam"]) == [3, 4, 5]
    assert _add(sam, [1], home["sam"]) == {"added": [home["sam"]], "offered": [], "books": 1}
    assert _shown(sam) == [1, 3, 4, 5]


def test_the_menu(sam, kid, home):
    me = _get(sam, "/auth/me")
    assert [(item["name"], item["kind"]) for item in me["libraries"]] == [
        ("sam", "own"), ("Kids", "shared"), ("admin", "person"), ("german", "person"),
        ("kid", "person"), ("reader", "person")]
    assert me["default_library"] == home["sam"]
    assert [(t["name"], t["asks"]) for t in me["library_targets"]] == [
        ("sam", False), ("Kids", False), ("admin", True), ("german", True), ("kid", False), ("reader", True)]
    me = _get(kid, "/auth/me")
    assert [item["name"] for item in me["libraries"]] == ["kid", "Kids"]
    assert [t["name"] for t in me["library_targets"]] == ["kid"]


def test_one_person_without_libraries_sees_nothing_new(as_client, api_app):
    from cps import libraries, ub
    libraries.set_personal(False)
    ub.session.query(ub.Library).delete()
    ub.session.commit()
    admin = as_client("admin")
    me = _get(admin, "/auth/me")
    assert (me["libraries"], me["default_library"], me["library_targets"], me["library_offers"]) == ([], None, [], 0)
    assert _shown(admin) == ALL


@pytest.mark.parametrize("path", ["/lists/unread", "/lists/discover", "/search?q=e", "/table",
                                  '/books?filter={"rules":[{"id":"title","operator":"contains","value":"e"}]}'])
def test_lists_and_search_follow_the_choice(sam, home, path):
    _remove(sam, [1], home["sam"])
    everything = _ids(_get(sam, path, "all"))
    assert 1 in everything
    assert _ids(_get(sam, path)) == [i for i in everything if i != 1]
    assert _ids(_get(sam, path, home["Kids"])) == [i for i in everything if i in KIDS]


def test_browse_pages_and_quick_search_follow_it(sam, home):
    for kind in ("authors", "tags", "series", "languages", "formats", "publishers"):
        everything = {e["id"]: e["count"] for e in _get(sam, "/browse/" + kind, "all")["items"]}
        inside = {e["id"]: e["count"] for e in _get(sam, "/browse/" + kind, home["Kids"])["items"]}
        assert set(inside) <= set(everything)
        assert sum(inside.values()) < sum(everything.values()), kind
    found = _get(sam, "/search/quick?q=e&kinds=books", home["Kids"])
    assert {b["id"] for b in found["books"]["items"]} <= set(KIDS)


def test_magic_shelves_never_mix_results(sam, home, api_app):
    from cps import ub
    shelf = ub.MagicShelf(name="Any", user_id=user_id(ub, "sam"), rules=rules(rule("title", "contains", "e")))
    ub.session.add(shelf)
    ub.session.commit()

    def seen(which):
        listed = {s["id"]: s["count"] for s in _get(sam, "/magic-shelves", which)["items"]}[shelf.id]
        page = _get(sam, f"/magic-shelves/{shelf.id}/books", which)
        assert listed == page["count"] == len(page["books"]["items"])
        return _ids(page["books"])

    inside, everything = seen(home["Kids"]), seen("all")
    assert inside == [i for i in everything if i in KIDS] and len(inside) < len(everything)
    assert (seen(home["Kids"]), seen("all")) == (inside, everything)
    _remove(sam, [everything[0]], home["sam"])
    assert (seen(None), seen("all")) == (everything[1:], everything)


def test_a_book_outside_it_still_opens(sam, home):
    _remove(sam, [1], home["sam"])
    book = _get(sam, "/books/1")
    assert book["id"] == 1
    assert [item["name"] for item in book["in_libraries"]] == ["admin", "german", "reader"]


@pytest.mark.parametrize("value", ["", "0", "-3", "999999", "Kids", "1; DROP TABLE"])
def test_an_unknown_choice_is_your_own_library(sam, home, value):
    _remove(sam, [1], home["sam"])
    assert _shown(sam, value) == [2, 3, 4, 5]


# ---------------------------------------------------------------------------
# Adding, offering, removing
# ---------------------------------------------------------------------------

def _hide(client, book):
    assert client.post(f"/api/v1/books/{book}/archive", json={"archived": True}).get_json()["archived"]


def test_a_hidden_book_you_take_into_your_library_shows_again(sam, admin, home):
    for book in (1, 2, 5):
        _hide(sam, book)
        _remove(sam, [book], home["sam"])
    _add(sam, [1], home["sam"])
    _add(admin, [2, 5], home["sam"])  # an offer
    assert _shown(sam) == [1, 3, 4]
    sam.post("/api/v1/libraries/offers", json={"book_ids": [2], "accept": True})
    sam.post("/api/v1/libraries/offers", json={"book_ids": [5], "accept": False})
    assert _shown(sam) == [1, 2, 3, 4]
    assert _ids(_get(sam, "/lists/archived", "all")) == [5]


def test_putting_a_hidden_book_elsewhere_leaves_it_hidden(sam, home):
    _hide(sam, 1)
    _add(sam, [1], home["Kids"])
    assert 1 not in _shown(sam)


def test_somebody_elses_library_is_asked_first(sam, admin, home):
    _remove(sam, [1, 2], home["sam"])
    assert _add(admin, [1, 2], home["sam"], home["Kids"]) == {
        "added": [home["Kids"]], "offered": [home["sam"]], "books": 2}
    assert _shown(admin, home["Kids"]) == [1, 2, 3, 4]
    assert _shown(sam) == [3, 4, 5]
    assert _get(sam, "/auth/me")["library_offers"] == 2
    offers = _get(sam, "/libraries/offers")
    assert {(i["book"]["id"], i["from"]["name"]) for i in offers["items"]} == {(1, "admin"), (2, "admin")}
    assert _get(admin, "/libraries/offers")["items"] == []

    def answer(book, accept):
        return sam.post("/api/v1/libraries/offers", json={"book_ids": [book], "accept": accept}).get_json()
    assert answer(1, True) == {"answered": [1], "left": 1}
    assert answer(2, False) == {"answered": [2], "left": 0}
    assert answer(2, True) == {"answered": [], "left": 0}
    assert _shown(sam) == [1, 3, 4, 5]
    _add(admin, [2], home["sam"])  # declined: not asked again
    assert _get(sam, "/auth/me")["library_offers"] == 0
    _add(admin, [3], home["sam"])  # already there
    assert _get(sam, "/auth/me")["library_offers"] == 0
    _add(sam, [2], home["sam"])  # their own mind changed
    assert 2 in _shown(sam)


def test_always_accept(sam, admin, home):
    from cps import ub
    _remove(sam, [1, 2], home["sam"])
    _add(admin, [1], home["sam"])
    trust = f"/api/v1/libraries/trust/{user_id(ub, 'admin')}"
    assert sam.put(trust).status_code == 204
    assert 1 in _shown(sam)  # what was waiting
    assert _add(admin, [2], home["sam"])["added"] == [home["sam"]]
    assert _shown(sam) == ALL
    assert [p["name"] for p in _get(sam, "/libraries/offers")["trusted"]] == ["admin"]
    assert sam.delete(trust).status_code == 204
    _remove(sam, [2], home["sam"])
    assert _add(admin, [2], home["sam"])["offered"] == [home["sam"]]
    assert sam.put("/api/v1/libraries/trust/99999").status_code == 404


def test_a_removed_book_stays_out_even_if_the_rules_match(sam, home):
    assert _remove(sam, [3], home["Kids"]).status_code == 200
    assert _shown(sam, home["Kids"]) == [4]
    _add(sam, [3, 1], home["Kids"])
    assert _shown(sam, home["Kids"]) == [1, 3, 4]


def test_only_the_owner_changes_an_adults_library(sam, admin, kid, home):
    assert _remove(sam, [1], home["admin"]).status_code == 404
    assert _remove(admin, [1], home["sam"]).status_code == 404
    assert _remove(kid, [3], home["Kids"]).status_code == 404
    assert kid.post("/api/v1/libraries/add", json={"book_ids": [3], "libraries": [home["Kids"]]}).status_code == 400
    assert kid.post("/api/v1/libraries/add", json={"book_ids": [1], "libraries": [home["kid"]]}).status_code == 404
    assert _shown(sam) == _shown(admin) == ALL
    assert _add(sam, [2], home["kid"])["added"] == [home["kid"]]  # a child's gets it at once
    assert _shown(kid, home["kid"]) == [2]
    assert _add(kid, [3], home["kid"])["added"] == [home["kid"]]
    assert _remove(kid, [3], home["kid"]).status_code == 200


@pytest.mark.parametrize("body", [{}, {"book_ids": []}, {"book_ids": ["1"]}, {"book_ids": [1]},
                                  {"book_ids": [1], "libraries": "1"}, {"book_ids": [1], "libraries": [999]}])
def test_wrong_bodies(sam, body):
    assert sam.post("/api/v1/libraries/add", json=body).status_code == 400


def test_removing_tells_how_many_are_on_the_kobo(sam, home):
    from cps import ub
    sam_id = user_id(ub, "sam")
    ub.session.add_all([ub.KoboSyncedBooks(user_id=sam_id, book_id=b) for b in (1, 2)])
    ub.session.commit()
    assert _remove(sam, [1, 3], home["sam"], check=True).get_json() == {"on_kobo": 1}
    assert _shown(sam) == ALL


def test_delete_is_for_everyone_so_others_are_asked(sam, admin, home):
    answer = sam.delete("/api/v1/books/1")
    assert answer.status_code == 409 and "admin, german and reader" in answer.get_json()["error"]["message"]
    bulk = sam.post("/api/v1/books/bulk", json={"action": "delete", "book_ids": [1]}).get_json()
    assert 1 not in bulk.get("ok", []) and _shown(sam, "all") == ALL


def test_merged_books_are_kept_by_everybody(sam, admin, home, api_app):
    from cps import calibre_db, libraries, ub
    _remove(sam, [1, 2], home["sam"])
    _add(sam, [2], home["sam"])
    with api_app.test_request_context():
        libraries.merged_into(calibre_db.get_book(2), calibre_db.get_book(1))
        ub.session.commit()
    assert 1 in _shown(sam)


def test_what_waits_moves_to_the_book_that_stays(kid, sam, admin, home, api_app):
    """Duplicates are removed by themselves seconds after an import: the question must survive."""
    from cps import calibre_db, libraries, ub
    _uploaded(2)
    assert _remove(sam, [1, 2], home["sam"]).status_code == 200
    _add(admin, [2], home["sam"])  # an offer
    with api_app.test_request_context("/"):
        libraries.merged_into(calibre_db.get_book(2), calibre_db.get_book(1))
        libraries.forget_book(2)
        ub.session.commit()
    assert [i["book"]["id"] for i in _get(sam, "/libraries/offers")["items"]] == [1]
    assert [i["book"]["id"] for i in _get(admin, "/libraries/child-uploads")["items"]] == [1]
    assert [(i["title"], i["waiting"]) for i in _get(kid, "/libraries/my-uploads")["items"]] == [("Dune", True)]
    assert 1 not in _shown(kid)
    kid_id = user_id(ub, "kid")
    assert _answer(admin, kid_id, [1], False).get_json()["answered"] == [1]
    with api_app.test_request_context("/"):  # a no moves along as well, and never undoes a yes
        libraries.merged_into(calibre_db.get_book(1), calibre_db.get_book(5))
        ub.session.commit()
    assert _get(kid, "/libraries/my-uploads")["items"][0]["waiting"] is False
    assert 5 not in _shown(kid)
    _uploaded(3)  # another copy of a book that got a no: asked again
    with api_app.test_request_context("/"):
        libraries.merged_into(calibre_db.get_book(3), calibre_db.get_book(5))
        libraries.forget_book(3)
        ub.session.commit()
    assert [i["book"]["id"] for i in _get(admin, "/libraries/child-uploads")["items"]] == [5]
    assert _answer(admin, kid_id, [5], False).get_json()["answered"] == [5]
    _add(sam, [5], home["kid"])
    with api_app.test_request_context("/"):
        libraries.merged_into(calibre_db.get_book(1), calibre_db.get_book(5))
        ub.session.commit()
    assert 5 in _shown(kid)


# ---------------------------------------------------------------------------
# Private libraries
# ---------------------------------------------------------------------------

def test_a_private_library(sam, admin, as_client, home):
    from cps import ub
    german = as_client("german")
    for name in ("admin", "reader", "german"):
        ub.session.get(ub.Library, home[name]).starts_until = 0
    ub.session.query(ub.User).filter_by(name="german").one().default_language = "all"
    ub.session.commit()
    try:
        assert _shown(german, "all") == ALL
        assert sam.patch("/api/v1/libraries/own", json={"is_private": True}).status_code == 200
        assert _shown(german, "all") == KIDS  # the shared library has those as well
        assert german.get("/api/v1/books/1").status_code == 404
        assert [i["name"] for i in _get(german, "/auth/me")["libraries"]] == ["german", "Kids", "admin", "kid", "reader"]
        assert _shown(german, home["sam"]) == []
        assert _shown(admin, home["sam"]) == _shown(admin, "all") == ALL
        _add(sam, [1], home["german"])  # an offer shows the book to who gets it
        assert _get(german, "/books/1")["id"] == 1
        assert _get(german, "/libraries/offers")["items"][0]["book"]["title"] == "Dune"
        # german can put a book there without learning whether it was in
        assert _add(german, [3], home["sam"])["offered"] == [home["sam"]]
        assert "sam" not in [i["name"] for i in _get(german, "/books/3")["in_libraries"]]
    finally:
        ub.session.query(ub.User).filter_by(name="german").one().default_language = "deu"
        ub.session.commit()


# ---------------------------------------------------------------------------
# Children
# ---------------------------------------------------------------------------

def test_a_child_sees_its_own_and_the_ticked_libraries(kid, sam, home, as_user):
    from cps import calibre_db, db, ub
    assert _shown(kid) == KIDS and _shown(kid, home["kid"]) == [] and _shown(kid, home["sam"]) == KIDS
    _add(sam, [1], home["kid"])
    assert _shown(kid) == _shown(kid, "all") == [1, 3, 4]
    with as_user("kid"):
        assert [i for (i,) in calibre_db.session.query(db.Books.id).order_by(db.Books.id)] == [1, 3, 4]
    ub.session.query(ub.User).filter_by(name="kid").one().denied_tags = "Classic"  # tags still apply on top
    ub.session.commit()
    assert _shown(kid) == [1]


def test_no_route_names_a_book_a_child_cannot_have(kid, api_app, files, kobo, shelves, offline):
    from cps import ub
    ub.session.query(ub.RemoteAuthToken).filter_by(auth_token=TOKEN).update({"user_id": user_id(ub, "kid")})
    ub.session.commit()
    bodies = _walk(kid, api_app)
    assert len(bodies) > 150
    assert _telling(bodies) == []
    for secret in (b"Frank Herbert", b"german", b"reader@"):
        assert [url for url, body in bodies.items() if secret in body] == [], secret


def test_files_and_covers(kid, files):
    assert kid.get(f"/show/{VISIBLE}/epub/book.epub").data.startswith(b"PK")
    assert kid.get(f"/api/v1/books/{HIDDEN}").status_code == 404
    assert not kid.get(f"/show/{HIDDEN}/epub/book.epub").data.startswith(b"PK")


def test_a_child_never_edits_or_deletes(kid, home):
    """The account has both roles; they wait until it is an adult's."""
    assert kid.patch("/api/v1/books/3", json={"title": "Mine"}).status_code == 403
    assert kid.delete("/api/v1/books/3").status_code == 403
    assert not _get(kid, "/auth/me")["role"]["edit"]
    assert _get(kid, "/libraries/offers") == {"items": [], "trusted": []}
    assert kid.patch("/api/v1/libraries/own", json={"is_private": True}).status_code == 409


def _uploaded(book_id, by="kid", new=True):
    """The child uploaded this book, as scripts/library_books.py records it."""
    from cps import calibre_db, db, libraries, ub
    who = ub.session.query(ub.User).filter_by(name=by).one()
    uuid = calibre_db.session.query(db.Books.uuid).filter(db.Books.id == book_id).scalar()
    ub.session.add(ub.LibraryBook(library_id=libraries.own(who).id, book_id=book_id, book_uuid=uuid, state="offered",
                                  by_user_id=who.id, via="web", at=f"2026-12-24T10:00:0{book_id}Z"))
    if new:
        ub.session.add(ub.BookAdded(book_id=book_id, book_uuid=uuid, user_id=who.id, via="web", at="x"))
    ub.session.commit()


def _answer(client, child, books, accept):
    return client.post("/api/v1/libraries/child-uploads", json={"child": child, "book_ids": books, "accept": accept})


def test_a_childs_upload_waits_for_an_adult(kid, sam, admin, home, api_app):
    from cps import ub
    kid_id = user_id(ub, "kid")
    me = _get(kid, "/auth/me")
    assert me["uploads_checked"] and me["child_uploads"] == 0 and not _get(sam, "/auth/me")["uploads_checked"]
    _uploaded(1)
    _uploaded(3)  # tagged Classic, so the rule of Kids would take it in
    assert _shown(kid) == _shown(kid, home["Kids"]) == [4]
    assert kid.get("/api/v1/books/3").status_code == 404
    assert _shown(sam, home["Kids"]) == [4] and 3 in _shown(admin, "all")
    assert _get(kid, "/libraries/my-uploads")["items"] == [
        {"title": "Emma", "waiting": True, "at": "2026-12-24T10:00:03Z", "denied_by": None},
        {"title": "Dune", "waiting": True, "at": "2026-12-24T10:00:01Z", "denied_by": None}]

    assert _get(admin, "/auth/me")["child_uploads"] == 2 and _get(admin, "/admin/review/summary")["kids"] == 2
    assert [(i["book"]["id"], i["child"]) for i in _get(admin, "/libraries/child-uploads")["items"]] == [
        (3, {"id": kid_id, "name": "kid"}), (1, {"id": kid_id, "name": "kid"})]
    for client in (sam, kid):  # sam isn't one of those who answer
        assert _get(client, "/auth/me")["child_uploads"] == 0
        assert _get(client, "/libraries/child-uploads") == {"items": []}
        assert _answer(client, kid_id, [1], True).status_code == 404
    assert _shown(kid) == [4]

    assert admin.patch(f"/api/v1/admin/users/{kid_id}", json={"approvers": [user_id(ub, "sam")]}).status_code == 200
    assert _get(sam, "/auth/me")["child_uploads"] == 2
    assert _answer(sam, kid_id, [3], True).get_json() == {"answered": [3], "left": 1}
    assert _shown(kid) == _shown(kid, home["Kids"]) == [3, 4] and _shown(kid, home["kid"]) == [3]
    assert _answer(admin, kid_id, [1], False).get_json() == {"answered": [1], "left": 0}
    assert _answer(admin, kid_id, [1], True).get_json()["answered"] == []
    assert _shown(kid) == [3, 4] and 1 in _shown(admin, "all")
    denied = _get(kid, "/libraries/my-uploads")["items"][0]
    assert (denied["waiting"], denied["denied_by"]) == (False, "admin")
    assert _add(sam, [1], home["kid"])["added"] == [home["kid"]]  # an adult can still change that
    assert _shown(kid) == [1, 3, 4] and _get(kid, "/libraries/my-uploads") == {"items": []}
    for body in ({"child": kid_id, "book_ids": [1]}, {"child": kid_id, "book_ids": [], "accept": True}):
        assert admin.post("/api/v1/libraries/child-uploads", json=body).status_code == 400


def test_a_copy_of_a_book_a_child_can_see_hides_nothing(kid, home):
    _uploaded(3, new=False)
    assert _shown(kid) == KIDS


def test_checking_uploads_can_be_turned_off(admin, kid, home):
    from cps import ub
    path = f"/api/v1/admin/users/{user_id(ub, 'kid')}"
    assert admin.get(path).get_json()["check_uploads"] is True
    assert admin.patch(path, json={"check_uploads": "no"}).status_code == 400
    assert admin.patch(path, json={"check_uploads": False}).get_json()["check_uploads"] is False
    assert not _get(kid, "/auth/me")["uploads_checked"]
    assert {p["name"]: p["check_uploads"] for p in _get(admin, "/admin/libraries")["people"]}["kid"] is False


def test_what_children_ask_for_has_its_own_tab(kid, admin, home):
    import cwa_external_downloads as downloads
    before = _get(admin, "/admin/review/summary")
    asked = kid.post("/api/v1/downloads/ask", json={"title": "Matilda"})
    assert asked.status_code == 202
    after = _get(admin, "/admin/review/summary")
    assert (after["kids"], after["requests"]) == (before["kids"] + 1, before["requests"])
    waiting = "/downloads?all=1&waiting=1&children="
    assert "Matilda" in [d["title"] for d in _get(admin, waiting + "1")["items"]]
    assert "Matilda" not in [d["title"] for d in _get(admin, waiting + "0")["items"]]
    downloads.remove(asked.get_json()["download"]["id"], (downloads.WAITING,))


def test_a_library_with_broken_rules_keeps_what_was_added_by_hand(kid, sam, home):
    _add(sam, [1], home["Kids"])
    _set_rules(home["Kids"], rules(rule("no_such_field", "equal", "x")))
    assert _shown(kid) == [1]


def test_turning_an_adult_into_a_child_and_back(admin, sam, home):
    from cps import ub
    url = f"/api/v1/admin/users/{user_id(ub, 'sam')}"
    answer = admin.patch(url, json={"is_child": True, "libraries": [home["Kids"]], "approvers": [user_id(ub, "admin")]})
    assert answer.status_code == 200, answer.get_json()
    assert _shown(sam) == KIDS
    assert admin.patch(url, json={"is_child": False}).status_code == 200
    assert _shown(sam) == ALL
    assert ub.session.query(ub.LibraryAccess).filter_by(user_id=user_id(ub, "sam")).count() == 0


def test_an_administrator_is_no_child(admin):
    from cps import ub
    assert admin.patch(f"/api/v1/admin/users/{user_id(ub, 'admin')}", json={"is_child": True}).status_code == 400


def test_a_new_account_gets_its_library(admin, home):
    from cps import libraries, ub
    new = {"name": "tom", "email": "tom@example.com", "password": "Tom-123-books", "is_child": True, "libraries": [home["Kids"]]}
    made = admin.post("/api/v1/admin/users", json=new)
    assert made.status_code == 201, made.get_json()
    tom = ub.session.query(ub.User).filter_by(name="tom").one()
    assert libraries.own(tom).starts_until == 0 and [lib.name for lib in libraries.allowed(tom)].count("Kids") == 1
    tom_id = tom.id
    assert admin.delete(f"/api/v1/admin/users/{tom_id}").status_code in (200, 204)
    assert ub.session.query(ub.Library).filter_by(owner_id=tom_id).count() == 0
    assert ub.session.query(ub.LibraryAccess).filter_by(user_id=tom_id).count() == 0


def test_the_second_adult_turns_personal_libraries_on(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from cps import constants, libraries, ub
    monkeypatch.setattr(libraries, "_highest_book_id", lambda: 7)

    def people(*names, existing=0):
        engine = create_engine(f"sqlite:///{tmp_path}/{'-'.join(names)}{existing}.db")
        ub.Base.metadata.create_all(engine)
        s = sessionmaker(engine)()
        for n, name in enumerate(names):
            if n == existing:
                s.add(ub.LibrarySettings(id=1))
                s.commit()
            s.add(ub.User(name=name, role=constants.ROLE_ANONYMOUS if name == "Guest" else 0,
                          is_child=name == "kid", email=name))
            s.commit()
        owners = {u.id: u.name for u in s.query(ub.User)}
        return s.query(ub.LibrarySettings).one().personal, \
            {owners[lib.owner_id]: lib.starts_until for lib in s.query(ub.Library)}

    assert people("Guest", "ann") == (None, {})
    assert people("Guest", "ann", "bob") == (True, {"ann": 7, "bob": 7})
    assert people("ann", "kid") == (None, {"kid": 0})
    # An installation that already had several accounts: an administrator decides first.
    assert people("ann", "bob", "cy", existing=2) == (None, {})


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_the_page(admin, sam, home):
    page = _get(admin, "/admin/libraries")
    assert [(i["name"], i["count"], i["seen_by"]) for i in page["items"]] == [("Kids", 2, ["kid"])]
    assert {p["name"]: p["count"] for p in page["people"] if p["name"] in ("sam", "kid")} == {"sam": 5, "kid": 0}
    assert (page["personal"], page["needs_decision"], page["loose_to_all"], page["in_no_library"]) == (True, False, True, 0)
    for method, url in (("get", ""), ("get", "/unclaimed"), ("post", ""), ("patch", "/settings"), ("put", "/children"),
                        ("patch", f"/{home['Kids']}"), ("delete", f"/{home['Kids']}")):
        assert getattr(sam, method)("/api/v1/admin/libraries" + url, **({} if method == "get" else {"json": {}})) \
            .status_code == 403


def test_books_in_no_library(admin, as_client, home):
    from cps import ub
    ub.session.query(ub.Library).filter(ub.Library.owner_id.isnot(None)).update({"starts_until": 0})
    ub.session.commit()
    assert _get(admin, "/admin/libraries")["in_no_library"] == 3
    assert [b["id"] for b in _get(admin, "/admin/libraries/unclaimed")["items"]] == [5, 2, 1]


def test_shared_libraries(admin, home, tmp_path):
    ingest, originals = tmp_path / "ingest", tmp_path / "originals"
    url = "/api/v1/admin/libraries"
    made = admin.post(url, json={"name": " Comics ", "icon": "🦸"})
    assert made.status_code == 201 and made.get_json()["count"] == 0
    comics = made.get_json()["id"]
    assert _names(ingest) == _names(originals) == ["Comics"]
    for name in ("", "kids", "SAM", "a/b", ".x", "Kids: 8+", "Who?", "Etc.", "x" * 61, 5):
        assert admin.post(url, json={"name": name}).status_code in (400, 409), name
    assert admin.patch(f"{url}/{comics}", json={"name": "comics"}).status_code == 200  # its own folder
    assert _names(ingest) == ["Comics"]
    assert admin.patch(f"{url}/{comics}", json={"rules": rules(rule("nope", "equal", "x"))}).status_code == 400
    assert admin.patch(f"{url}/{comics}", json={"rules": CLASSICS}).get_json()["count"] == 2
    (originals / "Comics" / "a.epub").write_bytes(b"x")
    assert admin.patch(f"{url}/{comics}", json={"name": "Manga", "rules": None}).get_json()["count"] == 0
    assert _names(ingest) == ["Manga"] and _names(originals) == ["Comics", "Manga"]  # one holds a file
    assert admin.delete(f"{url}/{comics}").status_code == 204
    assert _names(ingest) == [] and _names(originals) == ["Comics"]
    assert admin.delete(f"{url}/{home['sam']}").status_code == 404
    assert admin.post(url, json={"name": "Comics", "originals_folder": False}).status_code == 201
    assert _shown(admin, "all") == ALL


def test_a_renamed_account_takes_its_folder_along(admin, home, tmp_path):
    from cps import libraries, ub
    libraries.start()
    ingest = tmp_path / "ingest"
    assert _names(ingest) == ["Kids", "admin", "german", "kid", "reader", "sam"]
    sam = f"/api/v1/admin/users/{user_id(ub, 'sam')}"
    assert admin.patch(sam, json={"name": "Kids"}).status_code in (400, 409)
    assert admin.patch(sam, json={"name": "sammy"}).status_code == 200
    assert "sammy" in _names(ingest) and "sam" not in _names(ingest)
    assert admin.patch(sam, json={"name": "sam"}).status_code == 200


def test_personal_libraries_off_and_on(admin, sam, kid, home, tmp_path):
    url = "/api/v1/admin/libraries/settings"
    _remove(sam, [1], home["sam"])
    page = admin.patch(url, json={"personal": False}).get_json()
    assert page["personal"] is False and {p["name"] for p in page["people"] if p["count"] is not None} == {"kid"}
    assert _shown(sam) == ALL and _shown(kid) == KIDS
    assert admin.patch(url, json={"personal": True, "loose_to_all": False}).get_json()["loose_to_all"] is False
    assert _shown(sam) == ALL
    for wrong in ({}, {"personal": 1}, {"x": True}):
        assert admin.patch(url, json=wrong).status_code == 400


def test_saying_who_is_a_child(admin, sam, home):
    from cps import ub
    ids = [user_id(ub, "sam"), user_id(ub, "kid"), user_id(ub, "admin")]
    page = admin.put("/api/v1/admin/libraries/children", json={"user_ids": ids}).get_json()
    assert {p["name"] for p in page["people"] if p["is_child"]} == {"sam", "kid"}  # an administrator never is
    assert _shown(sam) == []


def test_a_shelf_the_rules_use_stays(admin, home, shelves):
    _set_rules(home["Kids"], rules(rule("shelf", "equal", shelves["private"])))
    assert _shown(admin, home["Kids"]) == [1, 2, 3]
    assert admin.delete(f"/api/v1/shelves/{shelves['private']}").status_code == 409
    _set_rules(home["Kids"], CLASSICS)


# ---------------------------------------------------------------------------
# Devices
# ---------------------------------------------------------------------------

@pytest.fixture
def kobo(api_app, home):
    """sam's Kobo."""
    from cps import config, ub
    saved = (config.config_kobo_sync, config.config_kobo_proxy)
    config.config_kobo_sync, config.config_kobo_proxy = True, False
    token = ub.RemoteAuthToken()
    token.auth_token, token.token_type, token.user_id = TOKEN, 1, user_id(ub, "sam")
    token.expiration = datetime.now() + timedelta(days=1)
    ub.session.add(token)
    ub.session.commit()
    yield token.user_id
    ub.session.rollback()
    ub.session.query(ub.RemoteAuthToken).filter(ub.RemoteAuthToken.auth_token == TOKEN).delete()
    ub.session.commit()
    config.config_kobo_sync, config.config_kobo_proxy = saved


class _Kobo:
    """A device that keeps its sync token. sync() returns {kind: {title: item}}."""

    def __init__(self, client):
        self.client, self.token = client, None

    def sync(self):
        reply = self.client.get(f"/kobo/{TOKEN}/v1/library/sync",
                                headers={"x-kobo-synctoken": self.token} if self.token else {})
        assert reply.status_code == 200
        self.token = reply.headers["x-kobo-synctoken"]
        out = {"new": {}, "changed": {}, "removed": {}, "shelves": {}}
        for item in reply.get_json():
            for kind in ("NewEntitlement", "ChangedEntitlement"):
                if kind in item:
                    removed = item[kind]["BookEntitlement"]["IsRemoved"]
                    key = "removed" if removed else kind[:-len("Entitlement")].lower()
                    out[key][item[kind]["BookMetadata"]["Title"]] = item[kind]
            for kind in ("NewTag", "ChangedTag"):
                if kind in item:
                    out["shelves"][item[kind]["Tag"]["Name"]] = len(item[kind]["Tag"]["Items"])
        return out


def test_a_kobo_follows_your_own_library(client, sam, admin, home, kobo, offline):
    _remove(sam, [3], home["sam"])
    device = _Kobo(client)
    first = device.sync()["new"]
    assert "Secret Diary" in first and "Emma" not in first
    assert not any(device.sync().values())
    _remove(sam, [HIDDEN], home["sam"])
    assert set(device.sync()["removed"]) == {"Secret Diary"}
    _add(admin, [HIDDEN], home["sam"])
    assert not any(device.sync().values())  # an offer isn't in yet
    sam.post("/api/v1/libraries/offers", json={"book_ids": [HIDDEN], "accept": True})
    _add(sam, [3], home["sam"])  # older than the last sync, and never on the device
    assert set(device.sync()["new"]) == {"Secret Diary", "Emma"}
    assert not any(device.sync().values())


def test_a_hidden_book_taken_back_returns_to_the_kobo(client, sam, home, kobo, offline):
    device = _Kobo(client)
    device.sync()
    _hide(sam, 3)
    assert set(device.sync()["removed"]) == {"Emma"}
    _remove(sam, [3], home["sam"])
    device.sync()
    _add(sam, [3], home["sam"])
    back = device.sync()
    assert set(back["new"]) | set(back["changed"]) == {"Emma"}
    assert not any(device.sync().values())


def test_chosen_shelves_decide_for_an_adults_kobo(client, sam, home, kobo, offline):
    from cps import ub
    shelf = ub.Shelf(name="Kobo", user_id=kobo, kobo_sync=True)
    shelf.books = [ub.BookShelf(book_id=b, order=b) for b in (VISIBLE, HIDDEN)]
    ub.session.get(ub.User, kobo).kobo_only_shelves_sync = 1
    ub.session.add(shelf)
    ub.session.commit()
    try:
        _remove(sam, [HIDDEN], home["sam"])
        device = _Kobo(client)
        assert set(device.sync()["new"]) == {"Emma", "Secret Diary"}
        assert not device.sync()["removed"]
    finally:
        ub.session.query(ub.BookShelf).filter_by(shelf=shelf.id).delete()
        ub.session.query(ub.Shelf).filter_by(id=shelf.id).delete()
        ub.session.commit()


def test_a_childs_kobo(client, sam, home, kobo, offline):
    from cps import ub
    kid_id = user_id(ub, "kid")
    ub.session.query(ub.RemoteAuthToken).filter_by(auth_token=TOKEN).update({"user_id": kid_id})
    ub.session.commit()
    device = _Kobo(client)
    assert set(device.sync()["new"]) == {"Emma"}  # Der Process has no format a Kobo reads
    _add(sam, [HIDDEN], home["Kids"])
    assert set(device.sync()["new"]) == {"Secret Diary"}
    _set_rules(home["Kids"], rules(rule("shelf", "equal", 99999)))  # broken: nothing is taken off
    assert not device.sync()["removed"]
    _set_rules(home["Kids"], CLASSICS)
    _remove(sam, [HIDDEN], home["Kids"])
    assert set(device.sync()["removed"]) == {"Secret Diary"}


def _feed(api_app, name, path="/opds/new"):
    basic = {"Authorization": "Basic " + base64.b64encode(f"{name}:{PASSWORD}".encode()).decode()}
    return api_app.test_client().get(path, headers=basic).get_data(as_text=True)


def test_opds_follows_it(api_app, sam, home):
    _remove(sam, [1], home["sam"])
    feed = _feed(api_app, "sam")
    assert "Emma" in feed and "Dune Messiah" in feed and "<title>Dune</title>" not in feed
    feed = _feed(api_app, "kid")
    assert "Emma" in feed and "Dune" not in feed and "Secret" not in feed


def test_a_child_sees_no_shelf_of_an_adult(api_app, sam, kid, home):
    """A public shelf is for the adults: its name alone can say too much."""
    from cps import kobo_sync_status, ub
    owner = user_id(ub, "sam")
    shelf = ub.Shelf(name="Grown-ups", is_public=1, user_id=owner, kobo_sync=True)
    magic = ub.MagicShelf(name="Adults only", is_public=1, user_id=owner, rules=rules(rule("title", "contains", "e")))
    own = ub.MagicShelf(name="My own", user_id=user_id(ub, "kid"), rules=rules(rule("title", "contains", "e")))
    shelf.books = [ub.BookShelf(book_id=VISIBLE, order=1)]
    ub.session.add_all([shelf, magic, own])
    ub.session.commit()
    paths = (f"/api/v1/shelves/{shelf.id}", f"/api/v1/magic-shelves/{magic.id}/books")
    try:
        for client, sees in ((sam, True), (kid, False)):
            assert ("Grown-ups" in str(_get(client, "/shelves"))) is sees
            names = [s["name"] for s in _get(client, "/magic-shelves")["items"]]
            assert ("Adults only" in names, "My own" in names) == (sees, not sees)
            assert "Adults only" not in str(_get(client, "/auth/me/profile")) or sees
            for path in paths:
                assert (client.get(path).status_code == 200) is sees, path
        for name, sees in (("sam", True), ("kid", False)):
            assert ("Grown-ups" in _feed(api_app, name, "/opds/shelfindex")) is sees
            assert ("Adults only" in _feed(api_app, name, "/opds/magicshelfindex")) is sees
            assert ("Emma" in _feed(api_app, name, f"/opds/magicshelf/{magic.id}")) is sees
        child = ub.session.query(ub.User).filter_by(name="kid").one()
        child.kobo_sync_public_shelves = 1
        assert not child.role_edit_shelfs()
        assert kobo_sync_status.public_shelf_book_ids(child) == set() == kobo_sync_status.synced_shelf_book_ids(child)
    finally:
        ub.session.rollback()
        ub.session.delete(shelf)
        ub.session.commit()


def test_an_account_that_becomes_a_childs_loses_public_shelves_on_its_kobo(home):
    from cps import libraries, ub
    shelf = ub.Shelf(name="Grown-ups", is_public=1, user_id=user_id(ub, "admin"), kobo_sync=True)
    ub.session.add(shelf)
    sam = ub.session.query(ub.User).filter_by(name="sam").one()
    sam.kobo_sync_public_shelves = 1
    ub.session.flush()
    try:
        libraries.set_child(sam, True)
        assert sam.kobo_sync_public_shelves == 0
        assert ub.session.query(ub.ShelfArchive).filter_by(user_id=sam.id, uuid=shelf.uuid).count() == 1
    finally:
        ub.session.rollback()


def test_automatic_emails_follow_it(api_app, sam, home, monkeypatch):
    from cps import helper, ub
    from cps.tasks.auto_send import TaskAutoSend
    sent = []
    monkeypatch.setattr(helper, "send_mail", lambda book_id, **_kw: sent.append(book_id))
    monkeypatch.setattr(helper, "check_send_to_ereader", lambda _book: [{"format": "Epub", "convert": 0}])
    _remove(sam, [HIDDEN], home["sam"])
    for name, expected in (("sam", [VISIBLE]), ("kid", [VISIBLE])):
        user = ub.session.query(ub.User).filter_by(name=name).one()
        user.auto_send_enabled, user.kindle_mail = True, "x@example.com"
        ub.session.commit()
        for book_id in (HIDDEN, VISIBLE):
            task = TaskAutoSend("Auto-sending", book_id, user.id)
            with api_app.app_context():
                task.run(None)
            assert "Secret" not in str(task)
        assert sent == expected
        sent.clear()


# ---------------------------------------------------------------------------
# Uploads, and app.db from 4.x
# ---------------------------------------------------------------------------

def test_an_upload_names_its_libraries(sam, kid, home, tmp_path, monkeypatch):
    import io
    import json
    from cps import config, editbooks, ub
    folder = tmp_path / "uploads"
    folder.mkdir()
    monkeypatch.setattr(editbooks, "get_ingest_dir", lambda: str(folder))
    monkeypatch.setattr(editbooks.ingest_queue, "queue_ready", lambda path: None)
    saved = config.config_uploading, config.config_check_extensions
    config.config_uploading, config.config_check_extensions = 1, 0

    def upload(client, **more):
        answer = client.post("/api/v1/upload", data={"file": [(io.BytesIO(b"x"), "a.epub")], **more},
                             content_type="multipart/form-data")
        found = [json.loads(p.read_text()) for p in folder.glob("*.cwa.json")]
        for path in folder.iterdir():
            path.unlink()
        return answer.status_code, found[0] if found else None
    try:
        sam_id = user_id(ub, "sam")
        assert upload(sam) == (202, {"action": "import", "uploaded_by": sam_id})
        assert upload(sam, libraries=f"{home['sam']},{home['Kids']}") == (
            202, {"action": "import", "uploaded_by": sam_id, "libraries": sorted([home["sam"], home["Kids"]])})
        assert upload(sam, libraries="999") == (400, None)
        assert upload(kid, libraries=str(home["Kids"])) == (400, None)
        assert upload(kid)[0] == 202
    finally:
        config.config_uploading, config.config_check_extensions = saved


def test_an_older_app_db_gets_the_column_and_tables(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.orm import sessionmaker
    from cps import constants, ub
    monkeypatch.setattr(constants, "CONFIG_DIR", str(tmp_path))  # where a one-time migration leaves its marker
    engine = create_engine(f"sqlite:///{tmp_path}/app.db")
    ub.Base.metadata.create_all(engine)
    with engine.begin() as con:
        con.execute(text("ALTER TABLE user DROP COLUMN is_child"))
        con.execute(text("INSERT INTO user (name) VALUES ('old')"))
        for name in NEW_TABLES + ("LibrarySettings",):
            con.execute(text(f"DROP TABLE {getattr(ub, name).__tablename__}"))
    s = sessionmaker(engine)()
    ub.add_missing_tables(engine, s)
    ub.migrate_user_table(engine, s)
    assert s.query(ub.User).one().limited() is False
    assert set(inspect(engine).get_table_names()) >= {getattr(ub, name).__tablename__ for name in NEW_TABLES}


def test_a_library_can_go_by_the_stars_shown(kid, home):
    """Books the readers here rate well, for a child: the rule is part of every query, joined or aliased."""
    from cps import calibre_db, db, ub
    from cps.shown_rating import shown_rating
    from sqlalchemy.orm import aliased, with_loader_criteria
    library = ub.session.get(ub.Library, home["Kids"])
    library.rules = rules(rule("rating", "greater_or_equal", 9))
    uuid = calibre_db.session.query(db.Books.uuid).filter(db.Books.id == 3).scalar()
    ub.session.add(ub.ReaderReview(user_id=user_id(ub, "admin"), book_id=3, book_uuid=uuid, rating=10, text="", shared=True))
    ub.session.commit()
    try:
        assert 3 in _ids(_get(kid, "/books")) and 4 not in _ids(_get(kid, "/books"))
        for path in ("/lists/unread", "/lists/discover", "/search?q=e"):
            assert 4 not in _ids(_get(kid, path)), path
        assert {e["id"] for e in _get(kid, "/browse/languages")["items"]} >= {"eng"}
        assert kid.get("/api/v1/books/3").status_code == 200
        assert kid.get("/api/v1/books/4").status_code == 404
        other = aliased(db.Books)
        rows = calibre_db.session.query(other.id).options(
            with_loader_criteria(db.Books, shown_rating() >= 9, include_aliases=True)).all()
        assert 3 in {i for i, in rows} and 4 not in {i for i, in rows}
    finally:
        ub.session.query(ub.ReaderReview).delete()
        ub.session.commit()
