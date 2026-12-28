# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/lists: archived, hot, discover, read, unread and downloads."""

import pytest

from conftest import login, user_id


def _ids(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return [item["id"] for item in resp.get_json()["items"]]


@pytest.fixture
def state(api_app):
    """add(model_row, user_name) and drop every read/archive/download row afterwards."""
    from cps import ub

    def add(row, name="admin"):
        row.user_id = user_id(ub, name)
        ub.session.add(row)
        ub.session.commit()

    yield add
    for model in (ub.ReadBook, ub.ArchivedBook, ub.Downloads):
        ub.session.query(model).delete()
    ub.session.commit()


@pytest.fixture
def sidebar(api_app):
    """set(name, bit, on) for a user's sidebar flag; restores the default afterwards."""
    from cps import ub
    saved = {}

    def set_bit(name, bit, on):
        user = ub.session.query(ub.User).filter(ub.User.name == name).one()
        saved.setdefault(name, user.sidebar_view)
        user.sidebar_view = (user.sidebar_view | bit) if on else (user.sidebar_view & ~bit)
        ub.session.commit()

    yield set_bit
    for name, value in saved.items():
        ub.session.query(ub.User).filter(ub.User.name == name).one().sidebar_view = value
    ub.session.commit()


@pytest.mark.unit
class TestLists:
    def test_unknown_kind(self, admin_client):
        resp = admin_client.get("/api/v1/lists/nope")
        assert resp.status_code == 404
        assert resp.get_json()["error"]["code"] == "not_found"

    def test_requires_login(self, client):
        assert client.get("/api/v1/lists/read").status_code == 401

    def test_archived(self, admin_client, state):
        from cps import ub
        assert _ids(admin_client.get("/api/v1/lists/archived")) == []
        state(ub.ArchivedBook(book_id=2, is_archived=True))
        state(ub.ArchivedBook(book_id=3, is_archived=True))
        data = admin_client.get("/api/v1/lists/archived?sort=abc").get_json()
        assert data["kind"] == "archived" and data["sort"] == "abc"
        assert [i["id"] for i in data["items"]] == [2, 3]
        assert all(i["archived"] for i in data["items"])
        assert data["total"] == 2
        # Archived books drop out of the main list.
        assert 2 not in _ids(admin_client.get("/api/v1/books"))

    def test_archived_is_per_user(self, client, state):
        from cps import ub
        state(ub.ArchivedBook(book_id=2, is_archived=True), "admin")
        login(client, "reader")
        assert _ids(client.get("/api/v1/lists/archived")) == []

    def test_read_and_unread(self, admin_client, state):
        from cps import ub
        state(ub.ReadBook(book_id=3, read_status=ub.ReadBook.STATUS_FINISHED))
        state(ub.ReadBook(book_id=1, read_status=ub.ReadBook.STATUS_IN_PROGRESS))
        read = admin_client.get("/api/v1/lists/read").get_json()
        assert [i["id"] for i in read["items"]] == [3]
        assert read["items"][0]["read"] is True
        assert sorted(_ids(admin_client.get("/api/v1/lists/unread"))) == [1, 2, 4, 5]

    def test_unread_respects_filters(self, reader_client):
        # Secret Diary carries reader's denied tag.
        assert 5 not in _ids(reader_client.get("/api/v1/lists/unread"))

    def test_read_paging_and_sort(self, admin_client):
        data = admin_client.get("/api/v1/lists/unread?per_page=2&page=2&sort=old").get_json()
        assert [i["id"] for i in data["items"]] == [3, 4]
        assert data["pages"] == 3 and data["sort"] == "old"

    def test_hot(self, admin_client, state):
        from cps import ub
        for book_id in (1, 1, 1, 1, 3, 3, 2):
            state(ub.Downloads(book_id=book_id))
        state(ub.Downloads(book_id=3), "reader")
        data = admin_client.get("/api/v1/lists/hot").get_json()
        assert data["sort"] == "hotdesc" and data["total"] == 3
        assert [i["id"] for i in data["items"]] == [1, 3, 2]
        assert _ids(admin_client.get("/api/v1/lists/hot?sort=hotasc"))[0] == 2

    def test_hot_hides_filtered_books_without_deleting(self, reader_client, state):
        from cps import ub
        state(ub.Downloads(book_id=5))
        assert _ids(reader_client.get("/api/v1/lists/hot")) == []
        assert ub.session.query(ub.Downloads).filter_by(book_id=5).count() == 1

    def test_discover(self, admin_client):
        data = admin_client.get("/api/v1/lists/discover?per_page=3").get_json()
        assert len(data["items"]) == 3 and data["sort"] == "random"
        assert data["pages"] == 1

    def test_discover_unread_only(self, admin_client, state):
        """#598: ?unread=1 leaves finished books out of the random pick."""
        from cps import ub
        state(ub.ReadBook(book_id=3, read_status=ub.ReadBook.STATUS_FINISHED))
        state(ub.ReadBook(book_id=1, read_status=ub.ReadBook.STATUS_IN_PROGRESS))
        for _ in range(3):
            ids = _ids(admin_client.get("/api/v1/lists/discover?per_page=10&unread=1"))
            assert sorted(ids) == [1, 2, 4, 5]

    def test_sidebar_bit_hides_list(self, admin_client, sidebar):
        from cps import constants
        sidebar("admin", constants.SIDEBAR_HOT, False)
        assert admin_client.get("/api/v1/lists/hot").status_code == 404
        sidebar("admin", constants.SIDEBAR_BEST_RATED, False)
        assert admin_client.get("/api/v1/lists/rated").status_code == 404
        sidebar("admin", constants.SIDEBAR_RANDOM, False)
        assert admin_client.get("/api/v1/lists/discover").status_code == 404
        sidebar("admin", constants.SIDEBAR_DOWNLOAD, False)
        assert admin_client.get("/api/v1/lists/downloads").status_code == 404

    def test_own_downloads(self, reader_client, state):
        from cps import ub
        state(ub.Downloads(book_id=1), "reader")
        state(ub.Downloads(book_id=2), "admin")
        data = reader_client.get("/api/v1/lists/downloads").get_json()
        assert [i["id"] for i in data["items"]] == [1]
        assert data["user"]["name"] == "reader"

    def test_other_users_downloads_admin_only(self, api_app, client, state):
        from cps import ub
        state(ub.Downloads(book_id=1), "reader")
        admin_id = user_id(ub, "admin")
        login(client, "reader")
        resp = client.get(f"/api/v1/lists/downloads?user_id={admin_id}")
        assert resp.status_code == 403
        assert client.get("/api/v1/lists/downloads/users").status_code == 404
        client = api_app.test_client()
        login(client, "admin")
        reader_id = user_id(ub, "reader")
        data = client.get(f"/api/v1/lists/downloads?user_id={reader_id}").get_json()
        assert [i["id"] for i in data["items"]] == [1]
        assert data["user"] == {"id": reader_id, "name": "reader"}
        assert client.get("/api/v1/lists/downloads?user_id=99999").status_code == 404
        users = client.get("/api/v1/lists/downloads/users").get_json()["items"]
        assert {"id": reader_id, "name": "reader", "count": 1} in users
