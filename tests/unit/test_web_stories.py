# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Followed web stories: scripts/cwa_story_jobs.py and cps/library/story_helper.py.

The real helper runs, on a small stand-in for the program inside the FanFicFare plugin: a story
site whose chapters are listed in site.json, writing "EPUBs" that are zips of those chapters.
"""

import json
import sqlite3
import sys
import time
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import cwa_external_downloads  # noqa: E402
import cwa_jobs  # noqa: E402
import cwa_story_jobs as jobs  # noqa: E402
import cwa_web_stories as stories  # noqa: E402
import cwa_worker  # noqa: E402

pytestmark = pytest.mark.unit

PROGRAM = {
    "defaults.ini": "[defaults]\ninclude_subject_tags: characters\n[site.test]\nadd_to_include_subject_tags: ,more\n",
    "__init__.py": "",
    "exceptions.py": '''
class FailedToDownload(Exception): pass
class AccessDenied(Exception): pass
class FailedToLogin(Exception): pass
class NeedTimedOneTimePassword(Exception): pass
class AdultCheckRequired(Exception): pass
class StoryDoesNotExist(Exception): pass
class UnknownSite(Exception): pass
class InvalidStoryURL(Exception):
    example = "https://site.test/1 https://site.test/2"
class HTTPErrorFFF(Exception):
    status_code = 403
''',
    "configurable.py": '''
import configparser
class Configuration(configparser.ConfigParser):
    def __init__(self, sections, kind): configparser.ConfigParser.__init__(self)
''',
    "adapters.py": '''
import json, os
from . import exceptions
def getConfigSectionsFor(url):
    if "site.test" not in url: raise exceptions.UnknownSite(url)
    return ["site.test"]
class Story:
    def __init__(self, site, url): self.site, self.url = site, url
    def getChapterCount(self): return len(self.site["chapters"])
    def getList(self, name, **k): return ["Ann", "Bob"]
    def getMetadata(self, name, **k):
        return {"storyUrl": self.url.split("?")[0], "title": "A Tale", "site": "site.test",
                "status": self.site.get("status", "In-Progress")}[name]
class Adapter:
    oldchapters = None
    def __init__(self, config, url):
        self.config, self.url = config, url
        self.site = json.load(open(os.environ["FAKE_SITE"]))
    def getStoryMetadataOnly(self):
        error = self.site.get("error")
        if error == "AdultCheckRequired" and self.config.get("overrides", "is_adult", fallback="") == "true": error = None
        if error: raise getattr(exceptions, error)("no")
        return Story(self.site, self.url)
    def getStory(self, notification):
        print("FanFicFare prints things")
        have = self.oldchapters or []
        self.chapters = have + self.site["chapters"][len(have):]
        for i in range(len(self.chapters)): notification((i + 1) / len(self.chapters), self.url)
def getAdapter(config, url): return Adapter(config, url)
''',
    "epubutils.py": '''
import zipfile
def get_update_data(path):
    with zipfile.ZipFile(path) as zf: chapters = [zf.read(n).decode() for n in sorted(zf.namelist()) if n.startswith("c")]
    return ("url", len(chapters), chapters, {}, None, None, None, {}, {})
''',
    "writers.py": '''
import zipfile
class Writer:
    def __init__(self, config, adapter): self.config, self.adapter = config, adapter
    def writeStory(self, outstream):
        with zipfile.ZipFile(outstream, "w") as zf:
            zf.writestr("tags", self.config.get("overrides", "include_subject_tags") +
                        str(self.config.has_option("site.test", "add_to_include_subject_tags")))
            for i, text in enumerate(self.adapter.chapters): zf.writestr("c%03d" % i, text)
def getWriter(kind, config, adapter): return Writer(config, adapter)
''',
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    bins, library, ingest = tmp_path / "bin", tmp_path / "library", tmp_path / "ingest"
    for folder in (bins, library, ingest):
        folder.mkdir()
    # calibre-debug -e <script> -- <request>
    (bins / "calibre-debug").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$2" "$4"\n')
    (bins / "calibredb").write_text("#!/bin/sh\n")
    for tool in bins.iterdir():
        tool.chmod(0o755)
    plugin = tmp_path / "FanFicFare.zip"
    with zipfile.ZipFile(plugin, "w") as zf:
        for name, text in PROGRAM.items():
            zf.writestr("fanficfare/" + name, text)
    monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CWA_LIBRARY_DIR", str(library))
    monkeypatch.setenv("CWA_INGEST_DIR", str(ingest))
    monkeypatch.setenv("CWA_CALIBRE_DIR", str(bins))
    monkeypatch.setenv("FAKE_SITE", str(tmp_path / "site.json"))
    monkeypatch.delenv("CWA_DB_PATH", raising=False)
    monkeypatch.delenv("CALIBRE_OVERRIDE_DATABASE_PATH", raising=False)
    monkeypatch.setattr(jobs.plugin_store, "is_on", lambda name: env.on)
    monkeypatch.setattr(jobs.plugin_store, "plugin_file", lambda name: str(plugin))
    con = sqlite3.connect(library / "metadata.db")
    con.executescript("CREATE TABLE books(id INTEGER PRIMARY KEY, path TEXT, uuid TEXT);"
                      "CREATE TABLE data(book INTEGER, format TEXT, name TEXT);")
    db = str(tmp_path / "cwa.db")
    store = cwa_jobs.JobStore(db)

    class Env:
        on = True

        def site(self, *chapters, **more):
            (tmp_path / "site.json").write_text(json.dumps({"chapters": chapters, **more}))

        def follow(self, url="https://site.test/1?page=2", **more):
            return stories.add(url, user_id=7, user_name="ann", **more)["id"]

        def run(self, story_id=None):
            if story_id:
                stories.queue(store, story_id)
            assert cwa_worker.Worker(db_path=db, lanes=["story"]).run(once=True) == 0
            return stories.get(story_id) if story_id else None

        def ingested(self):
            """What was handed to the ingest folder: (manifest, chapters), and take it away."""
            files = sorted(ingest.glob("*.epub"))
            assert len(files) <= 1 and not list(ingest.glob("*.uploading"))
            if not files:
                return None
            manifest = files[0].with_name(files[0].name + ".cwa.json")
            with zipfile.ZipFile(files[0]) as zf:
                found = json.loads(manifest.read_text()), {n: zf.read(n).decode() for n in zf.namelist()}
            self.last = files[0].read_bytes()
            queued = [j.payload["path"] for j in store.list(kind="ingest_file", limit=1)]
            assert queued == [str(files[0])]
            files[0].unlink()
            manifest.unlink()
            return found

        def into_library(self, story_id, book_id=5, fmt="EPUB"):
            """Ingest's part."""
            manifest, _ = self.ingested()
            (library / "Tale (5)").mkdir(exist_ok=True)
            (library / "Tale (5)" / ("tale." + fmt.lower())).write_bytes(self.last)
            con.execute("INSERT INTO books VALUES (?, 'Tale (5)', 'u-5')", (book_id,))
            con.execute("INSERT INTO data VALUES (?, ?, 'tale')", (book_id, fmt))
            con.commit()
            assert cwa_external_downloads.record_import(manifest["client_ref"], book_id)
            return stories.get(story_id)

        def delete_book(self):
            con.execute("DELETE FROM books")
            con.commit()
    env = Env()
    env.store = store
    yield env
    store.close()
    con.close()


def followed(env, *chapters, **more):
    env.site(*chapters, **more)
    story_id = env.follow()
    env.run(story_id)
    env.into_library(story_id)
    return story_id


def test_a_new_story_becomes_a_book(env):
    env.site("one", "two")
    story_id = env.follow(libraries=[3])
    story = env.run(story_id)
    assert (story["state"], story["title"], story["authors"], story["chapters"]) == ("importing", "A Tale", "Ann, Bob", 2)
    assert story["url"] == "https://site.test/1"               # as the site writes it
    manifest, files = env.ingested()
    assert manifest == {"action": "import", "uploaded_by": 7, "client_ref": story["client_ref"], "libraries": [3]}
    assert files == {"tags": "genre, categoryFalse", "c000": "one", "c001": "two"}
    assert stories.record_import(story["client_ref"], 5)
    story = stories.get(story_id)
    assert (story["state"], story["book_id"]) == ("following", 5)
    assert story["next_check"] > time.time() + 23 * 3600


def test_a_file_ingest_refuses_fails_the_story(env):
    env.site("one")
    story_id = env.follow()
    story = env.run(story_id)
    assert cwa_external_downloads.record_import(story["client_ref"], None, "It was refused")
    story = stories.get(story_id)
    assert (story["state"], story["error"]) == ("failed", "It was refused")


def test_new_chapters_go_into_the_same_book(env):
    story_id = followed(env, "one", "two")
    env.site("ONE changed on the site", "two", "three")
    story = env.run(story_id)
    manifest, files = env.ingested()
    assert (manifest["action"], manifest["book_id"]) == ("add_format", 5)
    assert [files[n] for n in sorted(files) if n != "tags"] == ["one", "two", "three"]      # only the new one was read
    assert (story["state"], story["chapters"], story["error"]) == ("following", 3, None)


def test_nothing_new_leaves_the_book_alone(env):
    story_id = followed(env, "one", "two")
    before = stories.get(story_id)
    env.site("one")                                             # the author took one back
    story = env.run(story_id)
    assert env.ingested() is None
    assert story["updated_at"] == before["updated_at"] and story["checked_at"] > before["checked_at"]


def test_a_book_kept_in_another_format_gets_the_whole_story(env):
    env.site("one")
    story_id = env.follow()
    env.run(story_id)
    env.into_library(story_id, fmt="AZW3")
    env.site("one", "two")
    env.run(story_id)
    manifest, files = env.ingested()
    assert manifest["action"] == "add_format" and set(files) == {"tags", "c000", "c001"}


def test_a_finished_story_is_checked_weekly(env):
    story_id = followed(env, "one", status="Completed")
    story = env.run(story_id)
    assert story["finished"] and story["next_check"] > time.time() + 6 * 24 * 3600


def test_deleting_the_book_ends_it(env):
    story_id = followed(env, "one")
    stories.update(story_id, book_uuid="u-5")
    env.delete_book()
    env.site("one", "two")
    assert env.run(story_id) is None and env.ingested() is None


@pytest.mark.parametrize("error, code", [("StoryDoesNotExist", "missing"), ("FailedToLogin", "login"),
                                         ("HTTPErrorFFF", "blocked"), ("InvalidStoryURL", "not_a_story"),
                                         ("AdultCheckRequired", "adult"), ("FailedToDownload", "failed")])
def test_what_went_wrong_is_said(env, error, code):
    env.site("one", error=error)
    story = env.run(env.follow())
    assert (story["state"], story["error_code"]) == ("failed", code) and story["error"]
    assert env.ingested() is None


def test_an_unknown_site_and_an_adult_who_confirms(env):
    env.site("one", error="AdultCheckRequired")
    assert env.run(env.follow("https://example.com/1"))["error_code"] == "unknown_site"
    assert env.run(env.follow(adult=True))["state"] == "importing"


def test_a_failed_check_tries_again_tomorrow_unless_the_story_is_gone(env):
    story_id = followed(env, "one")
    env.site("one", "two", error="HTTPErrorFFF")
    story = env.run(story_id)
    assert (story["state"], story["error_code"]) == ("following", "blocked") and story["next_check"] > time.time() + 3600
    env.site("one", error="StoryDoesNotExist")
    assert env.run(story_id)["state"] == "paused"


def test_the_same_story_twice(env):
    story_id = followed(env, "one")
    again = env.run(env.follow("https://site.test/1?utm=x"))
    assert again["error_code"] == "already_followed" and env.ingested() is None
    assert stories.get(story_id)["state"] == "following"


def test_only_what_is_due_and_nothing_without_the_plugin(env):
    env.site("one")
    waiting = env.follow()
    env.on = False
    assert jobs.queue_due(env.store) == 0
    assert env.run(waiting)["state"] == "waiting"
    env.on = True
    assert jobs.queue_due(env.store) == 1
    jobs.queue_due(env.store)
    assert len(env.store.list(kind=stories.JOB_KIND, states=[cwa_jobs.QUEUED])) == 1
    env.run()
    env.into_library(waiting)
    assert jobs.queue_due(env.store) == 0                       # checked a moment ago
    stories.update(waiting, state="paused", next_check=0)
    assert jobs.queue_due(env.store) == 0


def test_a_story_lost_in_the_ingest_folder_is_given_up(env):
    env.site("one")
    story_id = env.follow()
    env.run(story_id)
    stories.update(story_id, checked_at=time.time() - 2 * 24 * 3600)
    jobs.queue_due(env.store)
    assert stories.get(story_id)["state"] == "failed"


# ── the helper alone ──────────────────────────────────────────────────────
def test_covers_cannot_reach_into_the_home_network():
    from cps.library import story_helper

    def resolve(host, *args):
        return [(2, 1, 6, "", ({"home": "192.168.0.5", "site": "93.184.216.34", "both": "10.0.0.1"}[host], 443))]
    guarded = story_helper.public_only(resolve, allowed={"home"})
    assert guarded("site", 443)[0][4][0] == "93.184.216.34"
    assert guarded("home", 443)                                 # the server's own proxy
    with pytest.raises(OSError):
        guarded("both", 443)


def test_tags_and_authors_lose_their_html_escapes():
    from cps.library import story_helper
    tag = story_helper.plain_names(lambda dom, name, attrs=None, text=None: (name, text))
    assert tag(None, "dc:subject", text="Anime &amp; Manga") == ("dc:subject", "Anime & Manga")
    assert tag(None, "dc:title", text="AT&amp;T") == ("dc:title", "AT&amp;T")
    assert tag(None, "metadata") == ("metadata", None)


def test_a_long_download_postpones_recycling(env, tmp_path):
    """The old worker finishes its jobs before a new one starts, so imports would wait for the story."""
    worker = cwa_worker.Worker(db_path=str(tmp_path / "cwa.db"), max_jobs=1)
    worker.jobs_done = 5
    worker._current["story"] = 1
    worker._check_recycle()
    assert not worker.stop_event.is_set()
    worker._current.clear()
    worker._check_recycle()
    assert worker.stop_event.is_set()


def test_the_plugin_is_offered_though_it_is_a_window_plugin():
    from cps.library import plugin_catalogue
    assert plugin_catalogue._why_not(stories.PLUGIN, "GUI", ["linux"]) == ""
    assert plugin_catalogue._why_not("Another", "GUI", ["linux"])
    assert stories.PLUGIN in plugin_catalogue.FEATURES


def test_a_full_disk_leaves_nothing_in_the_ingest_folder(tmp_path, monkeypatch):
    def full(src, dst):
        Path(dst).write_bytes(b"half")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(jobs.shutil, "copyfile", full)
    monkeypatch.setattr(jobs.paths, "ingest_dir", lambda: str(tmp_path))
    with pytest.raises(OSError):
        jobs._hand_to_ingest(None, "x.epub", {"id": 1, "title": "T"}, {})
    assert not list(tmp_path.iterdir())
