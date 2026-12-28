# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1 shelves and magic shelves."""

import pytest

from conftest import login, user_id


@pytest.fixture
def magic(api_app):
    """admin's public magic shelf of every title containing "e" (all five books) and a
    private one."""
    from cps import ub
    admin_id = user_id(ub, "admin")
    rules = {"condition": "AND", "rules": [
        {"id": "title", "field": "title", "type": "string", "operator": "contains", "value": "e"}]}
    public = ub.MagicShelf(name="Has E", is_public=1, user_id=admin_id, icon="E", rules=rules)
    private = ub.MagicShelf(name="Admin Magic", is_public=0, user_id=admin_id, icon="M", rules=rules)
    ub.session.add_all([public, private])
    ub.session.commit()
    yield {"public": public.id, "private": private.id}
    ids = [public.id, private.id]
    ub.session.query(ub.MagicShelfCache).filter(ub.MagicShelfCache.shelf_id.in_(ids)).delete()
    ub.session.query(ub.MagicShelf).filter(ub.MagicShelf.id.in_(ids)).delete()
    ub.session.commit()


@pytest.mark.unit
class TestShelves:
    def test_requires_login(self, client):
        for path in ("/api/v1/shelves", "/api/v1/shelves/1", "/api/v1/magic-shelves",
                     "/api/v1/magic-shelves/1/books"):
            resp = client.get(path)
            assert resp.status_code == 401, path
            assert resp.get_json()["error"]["code"] == "unauthorized"

    def test_owner_sees_own_and_public_sorted_by_name(self, admin_client, shelves):
        items = admin_client.get("/api/v1/shelves").get_json()["items"]
        by_id = {s["id"]: s for s in items}
        assert by_id[shelves["private"]]["is_owner"] is True
        assert by_id[shelves["private"]]["is_public"] is False
        assert by_id[shelves["private"]]["count"] == 3
        assert by_id[shelves["public"]]["count"] == 2
        names = [s["name"] for s in items]
        assert names == sorted(names)

    def test_private_shelf_hidden_from_other_user(self, reader_client, shelves):
        ids = {s["id"] for s in reader_client.get("/api/v1/shelves").get_json()["items"]}
        assert shelves["private"] not in ids
        resp = reader_client.get(f"/api/v1/shelves/{shelves['private']}")
        assert resp.status_code == 404
        assert resp.get_json()["error"]["code"] == "not_found"

    def test_public_shelf_visible_with_filtered_count(self, reader_client, shelves):
        items = reader_client.get("/api/v1/shelves").get_json()["items"]
        public = next(s for s in items if s["id"] == shelves["public"])
        assert public["is_owner"] is False
        assert public["count"] == 1  # Secret Diary is tagged "Private", denied to reader
        data = reader_client.get(f"/api/v1/shelves/{shelves['public']}").get_json()
        assert [b["title"] for b in data["books"]["items"]] == ["Dune"]
        assert data["books"]["total"] == 1

    def test_missing_shelf_is_404(self, admin_client):
        assert admin_client.get("/api/v1/shelves/99999").status_code == 404

    def test_books_in_shelf_order(self, admin_client, shelves):
        data = admin_client.get(f"/api/v1/shelves/{shelves['private']}").get_json()
        assert data["name"] == "Admin Private"
        assert data["sort"] == "stored"
        assert [b["id"] for b in data["books"]["items"]] == [3, 1, 2]
        assert data["books"]["total"] == 3

    def test_sort_and_paging(self, admin_client, shelves):
        url = f"/api/v1/shelves/{shelves['private']}"
        data = admin_client.get(url + "?sort=abc&per_page=2").get_json()["books"]
        assert [b["title"] for b in data["items"]] == ["Dune", "Dune Messiah"]
        assert (data["page"], data["per_page"], data["total"], data["pages"]) == (1, 2, 3, 2)
        data = admin_client.get(url + "?sort=abc&per_page=2&page=2").get_json()["books"]
        assert [b["title"] for b in data["items"]] == ["Emma"]
        authors = admin_client.get(url + "?sort=authza").get_json()["books"]["items"]
        assert [b["id"] for b in authors] == [3, 2, 1]
        # Read-only: the stored order is unchanged.
        stored = admin_client.get(url).get_json()["books"]["items"]
        assert [b["id"] for b in stored] == [3, 1, 2]

    def test_unknown_sort_is_400(self, admin_client, shelves):
        resp = admin_client.get(f"/api/v1/shelves/{shelves['private']}?sort=nope")
        assert resp.status_code == 400


@pytest.mark.unit
class TestMagicShelves:
    def test_admin_list_includes_system_shelves(self, admin_client, magic):
        items = admin_client.get("/api/v1/magic-shelves").get_json()["items"]
        assert sum(1 for s in items if s["is_system"]) >= 5
        own = next(s for s in items if s["id"] == magic["public"])
        assert own.pop("rules")["rules"][0]["field"] == "title"
        assert own == {"id": magic["public"], "name": "Has E", "icon": "E", "is_public": True,
                       "is_system": False, "is_owner": True, "kobo_sync": False, "count": 5}

    def test_other_user_sees_public_not_private(self, reader_client, magic):
        items = reader_client.get("/api/v1/magic-shelves").get_json()["items"]
        ids = {s["id"] for s in items}
        assert magic["public"] in ids
        assert magic["private"] not in ids
        # Rules are for the owner's editor only.
        assert next(s for s in items if s["id"] == magic["public"])["rules"] is None
        assert not any(s["is_system"] and s["is_owner"] is False for s in items)
        resp = reader_client.get(f"/api/v1/magic-shelves/{magic['private']}/books")
        assert resp.status_code == 404

    def test_books_envelope(self, admin_client, magic):
        data = admin_client.get(f"/api/v1/magic-shelves/{magic['public']}/books?sort=abc&per_page=2").get_json()
        assert data["name"] == "Has E"
        books = data["books"]
        assert set(books) == {"items", "page", "per_page", "total", "pages"}
        assert (books["total"], books["pages"], len(books["items"])) == (5, 3, 2)
        assert [b["title"] for b in books["items"]] == ["Der Process", "Dune"]

    def test_books_respect_common_filters(self, client, magic):
        login(client, "reader")
        books = client.get(f"/api/v1/magic-shelves/{magic['public']}/books").get_json()["books"]
        titles = {b["title"] for b in books["items"]}
        assert books["total"] == 4
        assert "Secret Diary" not in titles

    def test_missing_magic_shelf_is_404(self, admin_client):
        assert admin_client.get("/api/v1/magic-shelves/99999/books").status_code == 404


@pytest.fixture
def created(api_app):
    """Names of shelves and magic shelves a test makes; removed afterwards with their
    links, Kobo archive rows, caches and hide records."""
    from cps import ub
    names = []
    yield names
    shelves = ub.session.query(ub.Shelf).filter(ub.Shelf.name.in_(names)).all()
    ids = [s.id for s in shelves]
    ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf.in_(ids)).delete(synchronize_session=False)
    for s in shelves:
        ub.session.delete(s)
    magic = ub.session.query(ub.MagicShelf).filter(ub.MagicShelf.name.in_(names)).all()
    magic_ids = [m.id for m in magic]
    ub.session.query(ub.MagicShelfCache).filter(ub.MagicShelfCache.shelf_id.in_(magic_ids)) \
        .delete(synchronize_session=False)
    ub.session.query(ub.HiddenMagicShelfTemplate).filter(
        ub.HiddenMagicShelfTemplate.shelf_id.in_(magic_ids)).delete(synchronize_session=False)
    for m in magic:
        ub.session.delete(m)
    ub.session.query(ub.ShelfArchive).delete(synchronize_session=False)
    ub.session.commit()


def _shelf_book_ids(client, shelf_id):
    return [b["id"] for b in client.get(f"/api/v1/shelves/{shelf_id}").get_json()["books"]["items"]]


@pytest.mark.unit
class TestShelfWrites:
    def test_writes_require_login(self, client, shelves, magic):
        calls = [("post", "/api/v1/shelves"), ("patch", f"/api/v1/shelves/{shelves['private']}"),
                 ("delete", f"/api/v1/shelves/{shelves['private']}"),
                 ("post", f"/api/v1/shelves/{shelves['private']}/books"),
                 ("delete", f"/api/v1/shelves/{shelves['private']}/books/1"),
                 ("put", f"/api/v1/shelves/{shelves['private']}/order"),
                 ("post", "/api/v1/magic-shelves"), ("patch", f"/api/v1/magic-shelves/{magic['public']}"),
                 ("delete", f"/api/v1/magic-shelves/{magic['public']}"),
                 ("post", f"/api/v1/magic-shelves/{magic['public']}/hide"),
                 ("post", f"/api/v1/magic-shelves/{magic['public']}/unhide")]
        for method, path in calls:
            resp = getattr(client, method)(path, json={})
            assert resp.status_code == 401, (method, path)
            assert resp.get_json()["error"]["code"] == "unauthorized"

    def test_create_rename_delete_round_trip(self, admin_client, created):
        from cps import ub
        created += ["API Shelf", "API Shelf Renamed"]
        resp = admin_client.post("/api/v1/shelves", json={"name": "  API Shelf ", "is_public": False})
        assert resp.status_code == 201
        shelf = resp.get_json()
        assert (shelf["name"], shelf["is_public"], shelf["is_owner"], shelf["count"]) == \
            ("API Shelf", False, True, 0)
        resp = admin_client.patch(f"/api/v1/shelves/{shelf['id']}",
                                  json={"name": "API Shelf Renamed", "is_public": True})
        assert resp.status_code == 200
        assert (resp.get_json()["name"], resp.get_json()["is_public"]) == ("API Shelf Renamed", True)
        assert admin_client.get(f"/api/v1/shelves/{shelf['id']}").get_json()["name"] == "API Shelf Renamed"
        uuid = ub.session.query(ub.Shelf).get(shelf["id"]).uuid
        assert admin_client.delete(f"/api/v1/shelves/{shelf['id']}").status_code == 204
        assert admin_client.get(f"/api/v1/shelves/{shelf['id']}").status_code == 404
        # As classic: an archive row tells paired Kobo devices the shelf is gone.
        assert ub.session.query(ub.ShelfArchive).filter(ub.ShelfArchive.uuid == uuid).count() == 1

    def test_validation(self, admin_client, shelves):
        assert admin_client.post("/api/v1/shelves", json={"name": "  "}).status_code == 400
        assert admin_client.post("/api/v1/shelves", json={"name": "X", "is_public": "yes"}).status_code == 400
        assert admin_client.post("/api/v1/shelves", data="nope").status_code == 400
        assert admin_client.patch(f"/api/v1/shelves/{shelves['private']}", json={"name": 3}).status_code == 400

    def test_duplicate_names(self, admin_client, client, shelves, created):
        created += ["Admin Private"]
        # Private names are unique per user, public names across public shelves.
        resp = admin_client.post("/api/v1/shelves", json={"name": "Admin Private"})
        assert resp.status_code == 409
        assert resp.get_json()["error"]["code"] == "duplicate_name"
        assert admin_client.post("/api/v1/shelves", json={"name": "Everyone", "is_public": True}).status_code == 409
        assert admin_client.patch(f"/api/v1/shelves/{shelves['private']}",
                                  json={"name": "Everyone", "is_public": True}).status_code == 409
        # Another user's private shelf may share the name.
        client.post("/api/v1/auth/logout")
        login(client, "reader")
        assert client.post("/api/v1/shelves", json={"name": "Admin Private"}).status_code == 201

    def test_reader_cannot_edit_public_or_see_private(self, reader_client, shelves, created):
        created += ["Reader Public"]
        public, private = shelves["public"], shelves["private"]
        for method, path, body in [("patch", f"/api/v1/shelves/{public}", {"name": "Hacked"}),
                                   ("delete", f"/api/v1/shelves/{public}", None),
                                   ("post", f"/api/v1/shelves/{public}/books", {"book_ids": [3]}),
                                   ("delete", f"/api/v1/shelves/{public}/books/1", None),
                                   ("put", f"/api/v1/shelves/{public}/order", {"book_ids": [1]})]:
            resp = getattr(reader_client, method)(path, json=body)
            assert resp.status_code == 403, (method, path)
            assert resp.get_json()["error"]["code"] == "forbidden"
        for method, path in [("patch", f"/api/v1/shelves/{private}"), ("delete", f"/api/v1/shelves/{private}"),
                             ("post", f"/api/v1/shelves/{private}/books"),
                             ("put", f"/api/v1/shelves/{private}/order")]:
            assert getattr(reader_client, method)(path, json={"book_ids": [1]}).status_code == 404, path
        assert reader_client.patch("/api/v1/shelves/99999", json={}).status_code == 404
        # Without the edit-shelves role a reader may not publish a shelf.
        assert reader_client.post("/api/v1/shelves", json={"name": "Reader Public", "is_public": True}) \
            .status_code == 403
        assert _shelf_book_ids(reader_client, public) == [1]

    def test_add_and_remove_books(self, client, shelves, created):
        created += ["Reader Shelf"]
        login(client, "reader")
        shelf_id = client.post("/api/v1/shelves", json={"name": "Reader Shelf"}).get_json()["id"]
        url = f"/api/v1/shelves/{shelf_id}/books"
        resp = client.post(url, json={"book_ids": [3, 1, 3]})
        assert resp.status_code == 200
        assert resp.get_json()["count"] == 2
        resp = client.post(url, json={"book_ids": [1, 2, 5, 9999]})
        data = resp.get_json()
        assert data["results"] == [{"book_id": 1, "status": "already_present"},
                                   {"book_id": 2, "status": "added"},
                                   {"book_id": 5, "status": "not_found"},  # tagged "Private", hidden
                                   {"book_id": 9999, "status": "not_found"}]
        assert data["count"] == 3
        assert _shelf_book_ids(client, shelf_id) == [3, 1, 2]
        for bad in ({}, {"book_ids": []}, {"book_ids": ["1"]}, {"book_ids": [True]}, {"book_ids": 1}):
            assert client.post(url, json=bad).status_code == 400, bad
        assert client.delete(f"{url}/1").status_code == 204
        assert client.delete(f"{url}/1").status_code == 404
        assert client.delete(f"{url}/5").status_code == 404
        assert _shelf_book_ids(client, shelf_id) == [3, 2]
        items = client.get("/api/v1/shelves").get_json()["items"]
        assert next(s for s in items if s["id"] == shelf_id)["count"] == 2

    def test_order_persists(self, admin_client, shelves):
        url = f"/api/v1/shelves/{shelves['private']}/order"
        resp = admin_client.put(url, json={"book_ids": [2, 3, 1]})
        assert resp.status_code == 200
        assert resp.get_json()["book_ids"] == [2, 3, 1]
        assert _shelf_book_ids(admin_client, shelves["private"]) == [2, 3, 1]
        # Unlisted books keep their relative order after the listed ones.
        assert admin_client.put(url, json={"book_ids": [1]}).status_code == 200
        assert _shelf_book_ids(admin_client, shelves["private"]) == [1, 2, 3]
        assert admin_client.put(url, json={"book_ids": [4]}).status_code == 400
        assert admin_client.put(url, json={"book_ids": "1,2"}).status_code == 400
        assert _shelf_book_ids(admin_client, shelves["private"]) == [1, 2, 3]

    def test_order_hides_filtered_books(self, client, shelves):
        from cps import ub, constants
        login(client, "admin")
        # Give reader edit rights on public shelves for this test only.
        reader = ub.session.query(ub.User).filter(ub.User.name == "reader").one()
        old_role = reader.role
        reader.role = old_role | constants.ROLE_EDIT_SHELFS
        ub.session.commit()
        try:
            client.post("/api/v1/auth/logout")
            login(client, "reader")
            url = f"/api/v1/shelves/{shelves['public']}/order"
            # Secret Diary (5) is hidden from reader: it can't be named, and stays on the shelf.
            assert client.put(url, json={"book_ids": [5, 1]}).status_code == 400
            assert client.put(url, json={"book_ids": [1]}).status_code == 200
            assert ub.session.query(ub.BookShelf).filter(ub.BookShelf.shelf == shelves["public"]).count() == 2
        finally:
            reader.role = old_role
            ub.session.commit()

    def test_csrf_enforced(self, admin_client, csrf_enabled, created):
        created += ["CSRF Shelf"]
        resp = admin_client.post("/api/v1/shelves", json={"name": "CSRF Shelf"})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "bad_request"
        token = admin_client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
        resp = admin_client.post("/api/v1/shelves", json={"name": "CSRF Shelf"}, headers={"X-CSRFToken": token})
        assert resp.status_code == 201


RULES = {"condition": "AND", "rules": [
    {"id": "title", "field": "title", "type": "string", "operator": "contains", "value": "Dune"}]}


def _magic_ids(client):
    return {s["id"] for s in client.get("/api/v1/magic-shelves").get_json()["items"]}


@pytest.mark.unit
class TestMagicShelfWrites:
    def test_create_update_delete(self, admin_client, created):
        from cps import ub
        created += ["API Magic", "API Magic 2"]
        resp = admin_client.post("/api/v1/magic-shelves", json={"name": "API Magic", "rules": RULES})
        assert resp.status_code == 201
        shelf = resp.get_json()
        assert (shelf["name"], shelf["is_public"], shelf["is_owner"], shelf["count"]) == \
            ("API Magic", False, True, 2)
        assert shelf["icon"]
        books = admin_client.get(f"/api/v1/magic-shelves/{shelf['id']}/books").get_json()["books"]
        assert books["total"] == 2
        assert ub.session.query(ub.MagicShelfCache).filter_by(shelf_id=shelf["id"]).count() >= 1
        rules = {"condition": "AND", "rules": [dict(RULES["rules"][0], value="Emma")]}
        resp = admin_client.patch(f"/api/v1/magic-shelves/{shelf['id']}",
                                  json={"name": "API Magic 2", "icon": "X", "rules": rules, "is_public": True})
        assert resp.status_code == 200
        data = resp.get_json()
        assert (data["name"], data["icon"], data["is_public"], data["count"]) == ("API Magic 2", "X", True, 1)
        # The cached result of the old rules is gone.
        books = admin_client.get(f"/api/v1/magic-shelves/{shelf['id']}/books").get_json()["books"]
        assert [b["title"] for b in books["items"]] == ["Emma"]
        assert admin_client.delete(f"/api/v1/magic-shelves/{shelf['id']}").status_code == 204
        assert admin_client.get(f"/api/v1/magic-shelves/{shelf['id']}/books").status_code == 404
        assert ub.session.query(ub.MagicShelfCache).filter_by(shelf_id=shelf["id"]).count() == 0

    def test_validation_and_duplicates(self, admin_client, magic, created):
        created += ["Has E"]
        url = "/api/v1/magic-shelves"
        assert admin_client.post(url, json={"name": "x" * 101, "rules": RULES}).status_code == 400
        assert admin_client.post(url, json={"name": "", "rules": RULES}).status_code == 400
        assert admin_client.post(url, json={"name": "Bad", "rules": {"rules": []}}).status_code == 400
        assert admin_client.post(url, json={"name": "Bad", "rules": {"rules": [{"field": "nope"}]}}) \
            .status_code == 400
        assert admin_client.post(url, json={"name": "Bad", "rules": RULES, "icon": 7}).status_code == 400
        resp = admin_client.post(url, json={"name": "Has E", "rules": RULES})
        assert resp.status_code == 409
        assert admin_client.patch(f"{url}/{magic['private']}", json={"name": "Has E"}).status_code == 409
        assert admin_client.patch(f"{url}/{magic['private']}", json={"rules": "x"}).status_code == 400

    def test_permissions(self, reader_client, magic, created):
        created += ["Reader Magic", "Reader Public Magic"]
        url = "/api/v1/magic-shelves"
        assert reader_client.patch(f"{url}/{magic['public']}", json={"name": "Mine"}).status_code == 403
        assert reader_client.delete(f"{url}/{magic['public']}").status_code == 403
        assert reader_client.patch(f"{url}/{magic['private']}", json={"name": "Mine"}).status_code == 404
        assert reader_client.delete(f"{url}/{magic['private']}").status_code == 404
        assert reader_client.post(f"{url}/{magic['private']}/hide").status_code == 404
        assert reader_client.post(url, json={"name": "Reader Public Magic", "rules": RULES, "is_public": True}) \
            .status_code == 403
        own = reader_client.post(url, json={"name": "Reader Magic", "rules": RULES}).get_json()
        assert reader_client.patch(f"{url}/{own['id']}", json={"is_public": True}).status_code == 403
        assert reader_client.patch(f"{url}/{own['id']}", json={"icon": "R"}).get_json()["icon"] == "R"
        # A user's own custom shelf is deleted, not hidden.
        assert reader_client.post(f"{url}/{own['id']}/hide").status_code == 400

    def test_hide_unhide_public_shelf(self, reader_client, magic):
        url = f"/api/v1/magic-shelves/{magic['public']}"
        assert magic["public"] in _magic_ids(reader_client)
        resp = reader_client.post(url + "/hide")
        assert resp.status_code == 200
        assert resp.get_json() == {"id": magic["public"], "is_hidden": True}
        assert reader_client.post(url + "/hide").status_code == 200  # idempotent
        assert magic["public"] not in _magic_ids(reader_client)
        assert reader_client.post(url + "/unhide").get_json() == {"id": magic["public"], "is_hidden": False}
        assert magic["public"] in _magic_ids(reader_client)

    def test_hide_unhide_system_shelf(self, admin_client):
        from cps import ub
        system = next(s for s in admin_client.get("/api/v1/magic-shelves").get_json()["items"]
                      if s["is_system"] and s["name"] == "Recently Added")
        url = f"/api/v1/magic-shelves/{system['id']}"
        try:
            assert admin_client.post(url + "/hide").status_code == 200
            assert system["id"] not in _magic_ids(admin_client)
            assert admin_client.delete(url).status_code == 400  # system shelves can't be deleted
        finally:
            assert admin_client.post(url + "/unhide").status_code == 200
        assert system["id"] in _magic_ids(admin_client)
        assert ub.session.query(ub.HiddenMagicShelfTemplate).filter_by(template_key="recently_added").count() == 0


def _stored_order(shelf_id):
    from cps import ub
    ub.session.expire_all()
    return [row.book_id for row in ub.session.query(ub.BookShelf)
            .filter(ub.BookShelf.shelf == shelf_id).order_by(ub.BookShelf.order.asc())]
