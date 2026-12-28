# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Addresses of the classic interface lead to the web app (cps/old_links.py)."""

import pytest

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("old, new", [
    ("/page/3", "/"),
    ("/admin/book/5", "/book/5/edit"),
    ("/cwa-logs/read/cwa-epub-fixer.log", "/admin/logs"),
    ("/read/5/epub", "/read/5?format=EPUB"),
    ("/read/5/pdf", "/read/5?format=PDF"),
    ("/author", "/browse/authors"),
    ("/author/stored/7", "/browse/authors/7"),
    ("/category/new/-1/2", "/browse/tags/-1"),
    ("/language/stored/eng", "/browse/languages/eng"),
    ("/hot/stored/", "/lists/hot"),
    ("/rated/stored/", "/lists/rated"),
    ("/download/stored/1", "/lists/downloads"),
    ("/newest/stored/", "/"),
    ("/advsearch", "/"),
    ("/advsearch/stored/", "/"),
    ("/search/advanced", "/"),
    ("/search/advanced?title=dune&format=pdf", "/search?q=dune&format=PDF"),
    ("/search/advanced?pubdate_from=1999-12-31&pubdate_to=2010-06-01&rating_min=4&language=eng",
     "/?stars=4&year=2000..2010&lang=eng"),
    ("/search/advanced?rating_max=0&read_status=unread&files=none", "/?read=unread&rated=no&files=none"),
    ("/search/advanced?tag=1", "/"),  # nobody is signed in, so no names
    ("/shelf/4", "/shelves/4"),
    ("/shelf/4/new/2", "/shelves/4"),
    ("/shelf/create", "/shelves?new=1"),
    ("/magicshelf/2", "/magic-shelves/2"),
    ("/search?query=le+guin", "/search?q=le+guin"),
    ("/me", "/settings"),
    ("/remote/login", "/remote"),
    ("/admin/user/2", "/admin/users/2"),
    ("/admin/mailsettings", "/admin/mail"),
    ("/cwa-settings", "/admin"),
    ("/cwa-stats-show", "/admin/stats"),
    ("/duplicates", "/admin/duplicates"),
])
def test_a_classic_address_leads_to_its_page_in_the_app(client, old, new):
    from urllib.parse import unquote
    resp = client.get(old)
    assert resp.status_code == 302
    assert unquote(resp.headers["Location"]) == new


    # A redirect to an address that redirects again, or to none of the app's, helps nobody.
    from cps import spa
    assert spa.is_page(new.split("?")[0])


def test_a_path_prefix_stays_in_front(client):
    resp = client.get("/cwa/author/stored/5", headers={"X-Script-Name": "/cwa"})
    assert resp.headers["Location"].endswith("/cwa/browse/authors/5")


@pytest.mark.parametrize("path", ["/", "/book/5", "/login", "/login?next=/book/3", "/register", "/verify/abc123",
                                  "/table", "/tasks", "/search", "/search?q=dune", "/admin/view"])
def test_a_page_that_kept_its_address_is_the_app(client, path, monkeypatch, tmp_path):
    from cps import spa
    (tmp_path / "index.html").write_text("<title>the app</title>")
    monkeypatch.setattr(spa, "FRONTEND_DIR", str(tmp_path))
    resp = client.get(path)
    assert resp.status_code == 200 and b"the app" in resp.data


def test_an_unknown_list_is_not_found(client):
    assert client.get("/wp-login/php/").status_code == 404


def test_what_is_not_a_page_still_answers(admin_client):
    assert admin_client.get("/health").status_code == 200
    assert admin_client.get("/robots.txt").status_code != 302
    assert admin_client.get("/cover/1").headers.get("Location") is None
