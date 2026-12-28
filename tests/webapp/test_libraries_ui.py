# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Libraries in the browser: the menu, adding and removing, offers, children and the settings page.

"sam" is an adult and "kid" a child who may see the shared library "Kids" (Emma, by its rule);
each adult's library starts with every book.
"""

import json
import re

import pytest

from webapp_helpers import PHONE, login

pytestmark = pytest.mark.webapp

TABLES = ("Library", "LibraryBook", "LibraryAccess", "LibraryTrust", "ChildApprover", "BookAdded")


@pytest.fixture
def people(api_app, tmp_path, monkeypatch):
    """The accounts sam and kid, both adults, and no libraries yet."""
    from cps import constants, libraries, paths, ub
    from werkzeug.security import generate_password_hash
    ingest, originals = tmp_path / "ingest", tmp_path / "originals"
    ingest.mkdir()
    originals.mkdir()
    monkeypatch.setattr(paths, "ingest_dir", lambda: str(ingest))
    monkeypatch.setattr(paths, "default_originals_dir", lambda: str(originals))
    monkeypatch.setattr(paths, "originals_dir", lambda: str(originals))
    monkeypatch.setenv("CWA_INGEST_DIR", str(ingest))
    monkeypatch.setenv("CWA_ORIGINALS_DIR", str(originals))
    before = {i for (i,) in ub.session.query(ub.User.id)}
    libraries.settings()
    for name in ("sam", "kid"):
        ub.session.add(ub.User(
            name=name, email=name + "@example.com", password=generate_password_hash("secret123"), locale="en",
            role=constants.ROLE_DOWNLOAD | constants.ROLE_VIEWER | constants.ROLE_EDIT | constants.ROLE_UPLOAD,
            default_language="all", sidebar_view=constants.ADMIN_USER_SIDEBAR))
    ub.session.commit()
    yield {name: i for i, name in ub.session.query(ub.User.id, ub.User.name)}
    ub.session.rollback()
    ub.session.query(ub.MagicShelfCache).delete()
    for name in TABLES:
        ub.session.query(getattr(ub, name)).delete()
    ub.session.query(ub.User).filter(ub.User.id.notin_(before)).delete()
    libraries.settings().personal = False
    libraries.settings().loose_to_all = True
    ub.session.commit()


@pytest.fixture
def home(people):
    """The household; the ids of its libraries by name."""
    from cps import libraries, ub
    libraries.set_personal(True)
    libraries.set_child(ub.session.get(ub.User, people["kid"]), True)
    ub.session.add(ub.Library(name="Kids", icon="🧸", rules_user_id=people["admin"], rules={
        "condition": "AND", "rules": [{"id": "tag", "field": "tag", "type": "string", "input": "text",
                                       "operator": "equal", "value": "Classic"}]}))
    ub.session.flush()
    ids = {libraries.name_of(library): library.id for library in ub.session.query(ub.Library)}
    ub.session.add(ub.LibraryAccess(user_id=people["kid"], library_id=ids["Kids"]))
    ub.session.commit()
    return ids


@pytest.fixture
def sign_in(browser, live_server):
    """sign_in("sam"): a page of another account in its own browser."""
    contexts = []

    def enter(name, **options):
        contexts.append(browser.new_context(**options))
        page = contexts[-1].new_page()
        login(page, live_server, name, "secret123")
        page.wait_for_url(lambda u: "/login" not in u)
        return page
    yield enter
    for context in contexts:
        context.close()


def _menu(page):
    return page.get_by_role("button", name=re.compile("^Library:"))


def _choose(page, name):
    _menu(page).click()
    page.get_by_role("radio", name=name).click()


def _book(page, title):
    return page.locator("main").get_by_text(title, exact=True)


def _remove(page, choice):
    """Pick a choice in the Remove popup; what the page says afterwards."""
    page.get_by_role("button", name="Remove…").click()
    page.get_by_role("dialog").get_by_role("button", name=choice).click()
    return page.get_by_role("status").filter(has_text=re.compile("^Removed|^Hidden"))


def _choices(page):
    page.get_by_role("button", name="Remove…").click()
    names = page.get_by_role("dialog").locator("ul button span.font-medium").all_inner_texts()
    page.get_by_role("button", name="Cancel").click()
    return names


def _holds(library, book):
    from cps import libraries, ub
    ub.session.expire_all()
    return bool(libraries.of_book(book, [ub.session.get(ub.Library, library)]))


def _put(name, books, library):
    """``name`` puts books into a library, as the API does."""
    from cps import calibre_db, db, libraries, ub
    user = ub.session.query(ub.User).filter_by(name=name).one()
    libraries.put(user, calibre_db.session.query(db.Books).filter(db.Books.id.in_(books)).all(), [library])
    ub.session.commit()


def _fits(page):
    return page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# --- the menu --------------------------------------------------------------------------

def test_the_menu_switches_and_is_remembered(page, live_server, home, sign_in):
    page.goto(live_server + "/?page=1")
    page.get_by_role("button", name="Library: My library").wait_for()
    _book(page, "Dune").first.wait_for()
    _choose(page, "Kids")
    _book(page, "Dune").first.wait_for(state="detached")
    _book(page, "Emma").first.wait_for()
    page.reload()
    _book(page, "Emma").first.wait_for()
    assert _book(page, "Dune").count() == 0

    # A search that only misses because of the library says how many there are elsewhere.
    page.goto(live_server + "/search?q=dune")
    page.get_by_role("button", name="2 in All books").click()
    _book(page, "Dune").first.wait_for()
    page.get_by_role("button", name="Library: All books").wait_for()

    # The books table follows without a reload.
    page.goto(live_server + "/table")
    page.get_by_text("Dune", exact=True).first.wait_for()
    _choose(page, "Kids")
    page.get_by_text("Dune", exact=True).first.wait_for(state="detached")

    # Another browser of the same person keeps its own choice, here a phone.
    phone = sign_in("sam", viewport=PHONE)
    phone.goto(live_server + "/")
    _book(phone, "Dune").first.wait_for()
    assert phone.get_by_text("Showing").count() == 0
    _choose(phone, "admin")
    phone.get_by_text("Showing admin").wait_for()
    assert _fits(phone)
    phone.get_by_role("button", name="Back to my library").click()
    phone.get_by_text("Showing admin").wait_for(state="detached")


def test_switching_keeps_unsaved_edits(page, live_server, home):
    page.goto(live_server + "/book/1/edit")
    page.get_by_text("changes for everyone who has it").wait_for()
    title = page.get_by_label("Title", exact=True)
    title.fill("Dune, changed")
    _choose(page, "Kids")
    page.get_by_role("button", name="Library: Kids").wait_for()
    assert title.input_value() == "Dune, changed"


def test_a_library_that_is_gone_is_forgotten(page, live_server, home):
    from cps import libraries, ub
    page.goto(live_server + "/")
    _choose(page, "Kids")
    page.get_by_role("button", name="Library: Kids").wait_for()
    libraries.delete(ub.session.get(ub.Library, home["Kids"]))
    ub.session.commit()
    page.reload()
    page.get_by_role("button", name="Library: My library").wait_for()
    assert page.evaluate("localStorage.getItem('cwa-library')") is None


def test_without_libraries_nothing_shows(page, live_server, people):
    page.goto(live_server + "/book/1")
    page.get_by_role("heading", name="Dune").first.wait_for()
    assert _menu(page).count() == 0
    assert page.get_by_role("region", name="Libraries").count() == 0
    page.goto(live_server + "/upload")
    page.get_by_text("Drop books anywhere on this page").wait_for()
    assert page.get_by_role("group", name="Add to").count() == 0


# --- in and out ------------------------------------------------------------------------

def test_remove_a_book_and_add_it_again(page, live_server, home):
    page.goto(live_server + "/book/1")
    _remove(page, "Remove from my library").wait_for()
    page.get_by_role("button", name="Add to my library").wait_for()
    assert not _holds(home["admin"], 1) and _holds(home["sam"], 1)

    page.evaluate("localStorage.setItem('cwa-book-view', 'covers')")
    page.goto(live_server + "/")
    _book(page, "Emma").first.wait_for()
    assert _book(page, "Dune").count() == 0
    _choose(page, "All books")
    _book(page, "Dune").first.wait_for()
    page.get_by_role("button", name="Add to my library: Dune", exact=True).click()
    page.get_by_role("button", name="In my library: Dune", exact=True).wait_for()
    assert _holds(home["admin"], 1)

    page.goto(live_server + "/book/1")
    page.get_by_role("button", name="Add to another library").click()
    page.get_by_role("button", name="Kids", exact=True).click()
    page.get_by_text("Added to Kids.").wait_for()
    assert _holds(home["Kids"], 1)


def test_removing_a_book_that_is_on_your_kobo_says_so(page, live_server, home, people):
    from cps import ub
    row = ub.KoboSyncedBooks(user_id=people["admin"], book_id=1)
    ub.session.add(row)
    ub.session.commit()
    try:
        def with_kobo(route):
            answer = route.fetch()
            body = answer.json()
            body["features"]["kobo_sync"] = True
            route.fulfill(response=answer, json=body)
        page.route(re.compile(r"/api/v1/auth/me$"), with_kobo)
        page.goto(live_server + "/book/1")
        page.get_by_role("button", name="Remove…").click()
        page.get_by_text("It is on your Kobo and disappears from it at the next sync.").wait_for()
        assert _holds(home["admin"], 1)
        page.get_by_role("button", name="Remove from my library").click()
        page.get_by_role("button", name="Add to my library").wait_for()
        assert not _holds(home["admin"], 1)
    finally:
        ub.session.delete(row)
        ub.session.commit()


def test_the_popup_offers_what_your_account_may_do(page, live_server, home, sign_in):
    from cps import constants, ub
    emma = live_server + "/book/3"  # in Kids by its rule, and in every adult's library
    page.goto(emma)
    assert _choices(page) == ["Remove from my library", "Remove from Kids", "Delete from CWA"]

    # Nothing is deleted before the second question, which says who else loses it.
    page.get_by_role("button", name="Remove…").click()
    page.get_by_role("dialog").get_by_role("button", name="Delete from CWA").click()
    page.get_by_role("heading", name="Delete “Emma” for good?").wait_for()
    page.get_by_text(re.compile("It also goes from: .*Kids.*sam|It also goes from: .*sam.*Kids")).wait_for()
    page.get_by_role("button", name="Back").click()
    page.get_by_role("button", name="Cancel").click()

    # Somebody who may delete still can't take a book from another person, and reads why.
    ub.session.query(ub.User).filter_by(name="sam").update(
        {"role": ub.User.role + constants.ROLE_DELETE_BOOKS})
    ub.session.commit()
    sam = sign_in("sam", viewport=PHONE)
    sam.goto(emma)
    assert _choices(sam) == ["Remove from my library", "Remove from Kids"]
    sam.get_by_role("button", name="Remove…").click()
    sam.get_by_text(re.compile("Only an administrator can delete it from CWA, because .*admin.* it too")).wait_for()
    assert _fits(sam)


def test_a_child_hides_a_shared_book_for_itself_only(live_server, home, people, sign_in):
    from cps import ub
    child = sign_in("kid")
    child.goto(live_server + "/book/3")
    assert _choices(child) == ["Hide for me"]
    _remove(child, "Hide for me").wait_for()
    child.get_by_role("button", name="Unhide").wait_for()
    assert child.get_by_role("button", name="Remove…").count() == 0
    child.goto(live_server + "/")
    child.get_by_role("heading").first.wait_for()
    child.wait_for_load_state("networkidle")
    assert _book(child, "Emma").count() == 0
    assert _holds(home["Kids"], 3)
    ub.session.expire_all()
    assert [row.user_id for row in ub.session.query(ub.ArchivedBook).filter_by(book_id=3, is_archived=True)] == [people["kid"]]
    ub.session.query(ub.ArchivedBook).filter_by(user_id=people["kid"]).delete()
    ub.session.commit()


def test_a_child_takes_a_book_out_of_its_own_library(live_server, home, sign_in):
    _put("admin", [1], home["kid"])
    child = sign_in("kid")
    child.goto(live_server + "/book/1")
    child.get_by_role("button", name="Remove…").click()
    child.get_by_role("dialog").get_by_role("button", name="Remove from my library").click()
    child.wait_for_url(re.compile(r"//[^/]+/$"))  # it can't see the book any more
    assert not _holds(home["kid"], 1) and _holds(home["admin"], 1)


def test_the_edit_page_uses_the_same_popup(page, live_server, home):
    page.goto(live_server + "/book/3/edit")
    title = page.get_by_label("Title", exact=True)
    title.fill("Emma, unsaved")
    page.get_by_role("button", name="Remove…").click()
    page.get_by_role("dialog").get_by_role("button", name="Remove from Kids").click()
    page.get_by_text("Removed from Kids.").wait_for()
    assert title.input_value() == "Emma, unsaved"
    assert not _holds(home["Kids"], 3)


def test_many_books_at_once(page, live_server, home):
    page.goto(live_server + "/")
    _book(page, "Dune").first.wait_for()
    page.get_by_role("button", name="Select", exact=True).click()
    page.get_by_role("button", name="Select Dune by").first.click()
    bar = page.get_by_role("region", name="Selected books")
    bar.get_by_role("button", name="Remove…").click()
    page.get_by_role("dialog").get_by_role("button", name="Remove from my library").click()
    bar.get_by_text("1 book removed from your library.").wait_for()
    assert not _holds(home["admin"], 1)
    page.get_by_role("button", name="Select Emma by").click()
    bar.get_by_role("button", name="Library").click()
    bar.get_by_role("button", name=re.compile("^sam")).click()
    bar.get_by_text(re.compile("1 book added to sam|sam will be asked about 1 book")).wait_for()


def test_upload_goes_where_you_say(page, live_server, home, people, monkeypatch, tmp_path):
    from cps import config, editbooks
    folder = tmp_path / "ingest"
    monkeypatch.setattr(editbooks, "get_ingest_dir", lambda: str(folder))
    monkeypatch.setattr(editbooks.ingest_queue, "queue_ready", lambda path: None)
    saved = config.config_uploading, config.config_check_extensions
    config.config_uploading, config.config_check_extensions = 1, 0
    try:
        page.goto(live_server + "/upload")
        picker = page.get_by_role("group", name="Add to")
        assert picker.get_by_role("checkbox", name="My library").is_checked()
        picker.get_by_role("checkbox", name="Kids").check()
        picker.get_by_role("checkbox", name="sam").check()
        page.get_by_text("sam will be asked first.").wait_for()
        page.locator("main input[type=file]").set_input_files(
            {"name": "New.epub", "mimeType": "application/epub+zip", "buffer": b"book"})
        page.get_by_role("button", name=re.compile("^Upload 1")).click()
        page.get_by_text("They’ll appear in your library and Kids once processed.").wait_for()
        manifest = json.loads(next(folder.glob("*.cwa.json")).read_text())
        assert sorted(manifest["libraries"]) == sorted([home["admin"], home["Kids"], home["sam"]])
        # The next time starts from the same choice.
        page.reload()
        assert page.get_by_role("group", name="Add to").get_by_role("checkbox", name="Kids").is_checked()
        page.set_viewport_size(PHONE)
        assert _fits(page)
    finally:
        config.config_uploading, config.config_check_extensions = saved


# --- offers and requests ---------------------------------------------------------------

def test_another_adult_is_asked(page, live_server, home, sign_in):
    from cps import calibre_db, db, libraries, ub
    sam = ub.session.query(ub.User).filter_by(name="sam").one()
    libraries.take_out(sam, calibre_db.session.query(db.Books).filter(db.Books.id.in_([1, 2, 3])).all(),
                       ub.session.get(ub.Library, home["sam"]))
    ub.session.commit()
    page.goto(live_server + "/book/1")
    page.get_by_role("button", name="Add to another library").click()
    page.get_by_role("button", name=re.compile("^sam")).click()
    page.get_by_text("sam will be asked.").wait_for()
    _put("admin", [2, 3], home["sam"])
    assert not _holds(home["sam"], 1)

    theirs = sign_in("sam", viewport=PHONE)
    theirs.get_by_role("button", name="3 waiting for your answer").click()
    theirs.get_by_role("button", name="Add Dune", exact=True).click()
    theirs.get_by_text("“Dune” is in your library.").wait_for()
    assert _fits(theirs)
    theirs.get_by_role("button", name="No thanks to Emma").click()
    theirs.get_by_role("button", name="No thanks to Emma").wait_for(state="detached")
    theirs.get_by_role("button", name="Always accept from admin").click()
    theirs.get_by_text("Books from admin now go straight into your library.").wait_for()
    assert [_holds(home["sam"], i) for i in (1, 2, 3)] == [True, True, False]

    theirs.goto(live_server + "/settings")
    theirs.get_by_role("button", name="Ask me first about books from admin").click()
    theirs.get_by_text("admin asks first from now on.").wait_for()
    theirs.get_by_label("Private").check(force=True)
    theirs.get_by_text("Saved.", exact=True).wait_for()
    ub.session.expire_all()
    assert ub.session.get(ub.Library, home["sam"]).is_private


def test_a_child_sees_little_and_asks(page, live_server, home, sign_in):
    child = sign_in("kid")
    child.goto(live_server + "/")
    _book(child, "Emma").first.wait_for()
    assert _book(child, "Dune").count() == 0
    _menu(child).click()
    assert [r.inner_text().split("\n")[-1] for r in child.get_by_role("radio").all()] == ["My books", "Kids"]
    child.goto(live_server + "/book/3")
    child.get_by_role("button", name="Add to my library").wait_for()
    assert child.get_by_text("sam").count() == 0
    assert child.get_by_role("link", name=re.compile("^Edit")).count() == 0

    child.goto(live_server + "/search/sources")
    child.get_by_label("Title").fill("Dune")
    child.get_by_label("Author").fill("Frank Herbert")
    child.get_by_role("button", name="Ask for this book").click()
    child.get_by_text("Asked. A grown-up will have a look.").wait_for()

    page.goto(live_server + "/")
    page.get_by_role("button", name="1 waiting for your answer").click()
    page.get_by_role("button", name="Add to kid’s library").click()
    said = page.get_by_text("“Dune” is in kid’s library.")
    said.wait_for()
    page.get_by_role("button", name="0 waiting for your answer").wait_for()
    assert said.is_visible()  # it was the last one, and the answer still shows
    assert _holds(home["kid"], 1)


def _uploaded(name, *books):
    """The child uploaded these books, as scripts/library_books.py records it."""
    from cps import calibre_db, db, libraries, ub
    who = ub.session.query(ub.User).filter_by(name=name).one()
    for book_id, uuid in calibre_db.session.query(db.Books.id, db.Books.uuid).filter(db.Books.id.in_(books)):
        ub.session.add(ub.LibraryBook(library_id=libraries.own(who).id, book_id=book_id, book_uuid=uuid,
                                      state="offered", by_user_id=who.id, via="web", at="2026-12-24T10:00:00Z"))
        ub.session.add(ub.BookAdded(book_id=book_id, book_uuid=uuid, user_id=who.id, via="web", at="x"))
    ub.session.commit()


def test_a_grown_up_checks_what_a_child_uploads(page, live_server, home, sign_in, monkeypatch, tmp_path):
    from cps import config, editbooks
    monkeypatch.setattr(editbooks, "get_ingest_dir", lambda: str(tmp_path / "ingest"))
    monkeypatch.setattr(editbooks.ingest_queue, "queue_ready", lambda path: None)
    saved = config.config_uploading, config.config_check_extensions
    config.config_uploading, config.config_check_extensions = 1, 0
    try:
        child = sign_in("kid", viewport=PHONE)
        child.goto(live_server + "/upload")
        child.get_by_text("A grown-up will have a look first.").wait_for()
        child.locator("main input[type=file]").set_input_files(
            {"name": "New.epub", "mimeType": "application/epub+zip", "buffer": b"book"})
        child.get_by_role("button", name=re.compile("^Upload 1")).click()
        child.get_by_text("Sent! A grown-up will have a look first.").wait_for()
        assert child.get_by_role("button", name=re.compile("^Upload 0")).count() == 0
        _uploaded("kid", 1, 2, 3)
        child.reload()
        mine = child.get_by_role("list", name="Books you uploaded")
        mine.get_by_text("Dune", exact=True).wait_for()
        assert mine.get_by_text("Waiting for a grown-up").count() == 3
        assert _fits(child)

        page.goto(live_server + "/admin/review")
        page.get_by_role("link", name=re.compile("^Kids")).click()
        page.wait_for_url(re.compile("/admin/review/kids$"))
        main = page.locator("main")
        main.get_by_role("button", name="Dune is not for kid").click()
        main.get_by_text("“Dune” stays in CWA, but not for kid.").wait_for()
        page.get_by_role("button", name="2 waiting for your answer").click()  # the inbox knows it too
        page.keyboard.press("Escape")
        main.get_by_role("button", name="Add all 2 from kid").click()
        main.get_by_text("2 books are in kid’s library.").wait_for()
        page.get_by_role("button", name=re.compile("waiting for your answer")).wait_for(state="detached")
        assert [_holds(home["kid"], i) for i in (1, 2, 3)] == [False, True, True]

        child.reload()
        mine.get_by_text("Request denied by admin").wait_for()
        assert mine.get_by_role("listitem").count() == 1
    finally:
        config.config_uploading, config.config_check_extensions = saved


# --- settings --------------------------------------------------------------------------

def test_everybody_gets_a_library_once_the_children_are_named(page, live_server, people):
    from cps import libraries, ub
    libraries.settings().personal = None
    ub.session.commit()
    page.goto(live_server + "/admin/libraries")
    page.get_by_role("heading", name="Set up everyone’s libraries").wait_for()
    # One place to decide: the switch comes after the question.
    assert page.get_by_role("switch", name="Everyone has their own library").count() == 0
    assert page.get_by_role("checkbox", name="Everyone has their own library").count() == 0
    page.get_by_role("checkbox", name="kid", exact=True).check()
    page.get_by_role("button", name="Set up libraries").click()
    page.get_by_text("Everyone has their own library now.").wait_for()
    page.get_by_text("0 books in their library, sees nothing else").wait_for()
    _menu(page).wait_for()

    page.get_by_role("link", name="New library").click()
    page.get_by_role("textbox", name="Name").fill("Kids")
    page.get_by_role("checkbox", name="kid", exact=True).check()
    page.get_by_role("button", name="Create library").click()
    page.get_by_text("0 books in their library, also sees Kids").wait_for()

    # Rename it, and let it fill itself.
    page.get_by_role("link", name="Edit Kids").click()
    page.get_by_role("textbox", name="Name").fill("Family")
    page.get_by_text("Its folder is renamed as well.").wait_for()
    page.get_by_role("button", name="Save changes").click()
    page.get_by_text("also sees Family").wait_for()

    # An adult again, and back.
    page.get_by_label("kid is").select_option("adult")
    page.get_by_role("button", name="Change", exact=True).click()
    page.get_by_text("Saved.").wait_for()
    ub.session.expire_all()
    assert not ub.session.get(ub.User, people["kid"]).is_child

    page.get_by_role("button", name="Delete Family").click()
    page.get_by_role("button", name="Delete library").click()
    page.get_by_text("Family is deleted.").wait_for()
    page.set_viewport_size(PHONE)
    assert _fits(page)


def test_with_one_adult_the_switch_says_when_libraries_start(page, live_server, api_app):
    """Nobody has decided and nobody has to: the second adult starts it, unless it is off."""
    def alone(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "personal": None, "needs_decision": False})
    page.route(re.compile(r"/api/v1/admin/libraries$"), alone)
    page.goto(live_server + "/admin/libraries")
    page.get_by_text("Starts by itself when you add a second adult.").wait_for()
    assert page.get_by_label("Everyone has their own library", exact=False).first.is_checked()


def test_in_no_library(page, live_server, home):
    from cps import calibre_db, db, libraries, ub
    dune = calibre_db.session.query(db.Books).filter(db.Books.id == 1).all()
    for library in ub.session.query(ub.Library).all():
        libraries.take_out(ub.session.query(ub.User).filter_by(name="admin").one(), dune, library)
    ub.session.commit()
    page.goto(live_server + "/admin/libraries")
    page.get_by_role("button", name="Show them").click()
    _book(page, "Dune").first.wait_for()


def test_the_account_page_sets_a_child_up(page, live_server, home, people):
    from cps import ub
    page.goto(live_server + f"/admin/users/{people['sam']}")
    page.get_by_text("This is a child’s account").click()
    page.get_by_role("checkbox", name="Kids", exact=True).check()
    page.get_by_text("Check their uploads first").click()
    page.get_by_role("button", name="Save changes").click()
    page.get_by_text("Saved.").wait_for()
    ub.session.expire_all()
    assert not ub.session.get(ub.User, people["sam"]).check_uploads
    assert ub.session.get(ub.User, people["sam"]).is_child
    assert ub.session.query(ub.LibraryAccess).filter_by(user_id=people["sam"], library_id=home["Kids"]).count() == 1


def test_a_child_is_a_child_from_the_start(page, live_server, home):
    from cps import libraries, ub
    page.goto(live_server + "/admin/users")
    page.get_by_role("button", name="Add user").click()
    page.get_by_label("Username").fill("tilly")
    page.get_by_role("textbox", name="E-mail").fill("tilly@example.com")
    page.get_by_label("Password").fill("Tilly-123-books")
    page.get_by_text("This is a child’s account").click()
    page.get_by_role("checkbox", name="Kids").check()
    page.get_by_role("button", name="Create user").click()
    page.wait_for_url(re.compile(r"/admin/users/\d+$"))
    ub.session.expire_all()
    tilly = ub.session.query(ub.User).filter_by(name="tilly").one()
    assert tilly.is_child and libraries.own(tilly).starts_until == 0
    assert ub.session.query(ub.LibraryAccess).filter_by(user_id=tilly.id, library_id=home["Kids"]).count() == 1


def test_tags_to_hide_are_suggested(page, live_server, home, people):
    from cps import ub
    page.goto(live_server + f"/admin/users/{people['sam']}")
    box = page.get_by_role("combobox", name="Hide books tagged")
    box.fill("class")
    page.get_by_role("option", name="Classic").click()
    box.fill("Not yet used, Another")  # tags no book has, two at once
    box.press("Enter")
    page.get_by_role("button", name="Save changes").click()
    page.get_by_text("Saved.").wait_for()
    ub.session.expire_all()
    assert ub.session.get(ub.User, people["sam"]).list_denied_tags() == ["Classic", "Not yet used", "Another"]


def test_new_library_asks_about_its_originals_folder(page, live_server, people, tmp_path):
    ingest, originals = tmp_path / "ingest", tmp_path / "originals"
    for name, wanted in (("Kids", True), ("Comics", False)):
        page.goto(live_server + "/admin/libraries/new")
        page.get_by_role("textbox", name="Name").fill(name)
        page.get_by_text(f"{originals}/{name}/").wait_for()
        toggle = page.get_by_role("checkbox", name="Create this folder too")
        assert toggle.is_checked()
        if not wanted:
            toggle.uncheck(force=True)
        page.get_by_role("button", name="Create library").click()
        page.get_by_role("link", name=f"Edit {name}").wait_for()
    assert sorted(p.name for p in ingest.iterdir()) == ["Comics", "Kids"]
    assert [p.name for p in originals.iterdir()] == ["Kids"]


def test_new_library_with_a_read_only_originals_folder(page, live_server, people):
    def read_only(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "problem": None, "writable": False})
    page.route("**/api/v1/admin/originals", read_only)
    page.goto(live_server + "/admin/libraries/new")
    page.get_by_text("Create this folder yourself and it works the same.").wait_for()
    assert page.get_by_role("checkbox", name="Create this folder too").is_disabled()


def test_a_name_an_account_has_is_refused(page, live_server, people):
    page.goto(live_server + "/admin/libraries/new")
    page.get_by_role("textbox", name="Name").fill("kid")
    page.get_by_role("button", name="Create library").click()
    page.get_by_text("is also the name of an account").wait_for()
