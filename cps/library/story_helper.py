# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Downloads one web story as an EPUB, or adds its new chapters to one, with the FanFicFare plugin.

Runs under calibre's Python (``calibre-debug -e story_helper.py -- <request as JSON>``), so it must
not import cps. scripts/cwa_story_jobs.py starts it and reads one JSON object per line from stdout:

    {"op": "ready"}
    {"op": "story", "url", "title", "authors", "site", "chapters", "finished"}
    {"op": "progress", "done": 0..1}
    {"op": "done", "written": bool, "chapters": n}    or    {"op": "error", "code", "message"}

Request: {"zip": the plugin, "url", "out": EPUB to write, "epub": EPUB to update or null, "adult": bool}.

The plugin's window code needs parts of calibre that the image leaves out, but the zip also carries
the program itself (the package ``fanficfare``), which needs nothing but Python. It only talks to
the story sites it knows, so a link to any other address is refused before a request is made.
"""

import html
import io
import ipaddress
import json
import logging
import os
import socket
import sys
import zipfile
from urllib.parse import urlsplit

# The user's tags stay useful: by default it also adds every character, pairing and update date.
SETTINGS = {
    "include_subject_tags": "genre, category",
    "include_images": "coveronly",
    "continue_on_chapter_error": "false",
}


class PrivateAddress(OSError):
    pass


def public_only(resolve, allowed):
    """getaddrinfo() that finds no private addresses: a cover's address is written by whoever wrote
    the story, and must not reach into the home network. ``allowed``: the server's own proxy."""
    def guarded(host, *args, **kwargs):
        found = resolve(host, *args, **kwargs)
        name = host.decode() if isinstance(host, bytes) else host
        if name in allowed:
            return found
        found = [f for f in found if ipaddress.ip_address(f[4][0].split("%")[0]).is_global]
        if not found:
            raise PrivateAddress(f"{name} is not on the internet")
        return found
    return guarded


def _proxies():
    names = ("http_proxy", "https_proxy", "all_proxy")
    urls = [os.environ.get(n) or os.environ.get(n.upper()) for n in names]
    return {urlsplit(u if "//" in u else "//" + u).hostname for u in urls if u}


def explain(exc, exceptions):
    """(code, what to tell the person) for whatever went wrong."""
    name = type(exc).__name__
    status = getattr(exc, "status_code", None)
    if isinstance(exc, exceptions.UnknownSite):
        return "unknown_site", "FanFicFare doesn't know this site"
    if isinstance(exc, exceptions.InvalidStoryURL):
        return "not_a_story", f"This link doesn't lead to a story. One that does looks like {str(exc.example).split()[0]}"
    if isinstance(exc, exceptions.StoryDoesNotExist) or status in (404, 410):
        return "missing", "The site has no story at this address"
    if isinstance(exc, exceptions.AdultCheckRequired):
        return "adult", "The site only shows this story to adults"
    if isinstance(exc, (exceptions.FailedToLogin, exceptions.NeedTimedOneTimePassword)):
        return "login", "The site only shows this story to people who are signed in, which CWA can't do"
    if status in (401, 403, 429, 503) or isinstance(exc, exceptions.AccessDenied) or "cloudflare" in str(exc).lower():
        return "blocked", "The site turned CWA away. Some sites block programs"
    if status or isinstance(exc, OSError) or "Connection" in name or "Timeout" in name:
        return "unreachable", "The site can't be reached"
    if isinstance(exc, exceptions.FailedToDownload):
        return "failed", "A chapter could not be downloaded"
    return "failed", f"FanFicFare stopped: {(str(exc).strip().splitlines() or [name])[0][:300]}"


def _configuration(archive, url, adult, update):
    from fanficfare import adapters
    from fanficfare.configurable import Configuration
    config = Configuration(adapters.getConfigSectionsFor(url), "epub")
    config.read_file(io.StringIO(archive.read("fanficfare/defaults.ini").decode("utf-8")))
    for section in config.sections():   # some sites add more tags to the list
        config.remove_option(section, "add_to_include_subject_tags")
        # Archive of Our Own's free-form tags are often whole sentences, dozens to a story.
        if config.has_option(section, "include_in_genre"):
            kept = [e.strip() for e in config.get(section, "include_in_genre").split(",") if e.strip() != "freeformtags"]
            config.set(section, "include_in_genre", ", ".join(kept))
    if not config.has_section("overrides"):
        config.add_section("overrides")
    for key, value in SETTINGS.items():
        config.set("overrides", key, value)
    if adult:
        config.set("overrides", "is_adult", "true")
    if update:
        config.set("overrides", "never_make_cover", "true")   # keep the one the book has
    return config


def plain_names(new_tag):
    """FanFicFare hands authors and tags to the EPUB with their HTML escapes: "Manga &amp; Anime"."""
    def tag(dom, name, attrs=None, text=None):
        if text is not None and name in ("dc:subject", "dc:creator"):
            text = html.unescape(text)
        return new_tag(dom, name, attrs, text)
    return tag


def run(request, say):
    from fanficfare import adapters, epubutils, writers
    with zipfile.ZipFile(request["zip"]) as archive:
        config = _configuration(archive, request["url"], request.get("adult"), bool(request.get("epub")))
    adapter = adapters.getAdapter(config, request["url"])
    story = adapter.getStoryMetadataOnly()
    chapters = int(story.getChapterCount())
    say({"op": "story", "url": story.getMetadata("storyUrl"), "title": story.getMetadata("title", removeallentities=True),
         "authors": ", ".join(story.getList("author", removeallentities=True)), "site": story.getMetadata("site"),
         "chapters": chapters, "finished": str(story.getMetadata("status")).lower() == "completed"})
    if request.get("epub"):
        old = epubutils.get_update_data(request["epub"])
        have = old[1]
        if have >= chapters:
            return {"op": "done", "written": False, "chapters": have}
        if have:
            (adapter.oldchapters, adapter.oldimgs, adapter.oldcover, adapter.calibrebookmark, adapter.logfile,
             adapter.oldchaptersmap, adapter.oldchaptersdata) = old[2:9]
    adapter.getStory(lambda done, _url: say({"op": "progress", "done": done}))
    try:
        from fanficfare.writers import writer_epub
        writer_epub.newTag = plain_names(writer_epub.newTag)
    except (ImportError, AttributeError):
        pass   # a later version may do it itself
    with open(request["out"], "wb") as out:
        writers.getWriter("epub", config, adapter).writeStory(outstream=out)
    return {"op": "done", "written": True, "chapters": chapters}


def main(argv):
    request = json.loads(argv[-1])
    # FanFicFare prints; keep the pipe for our own lines.
    pipe = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    def say(message):
        pipe.write(json.dumps(message) + "\n")
        pipe.flush()

    logging.disable(logging.WARNING)
    socket.getaddrinfo = public_only(socket.getaddrinfo, _proxies())
    sys.path.insert(0, request["zip"])
    try:
        from fanficfare import exceptions
    except Exception as exc:
        say({"op": "ready"})
        say({"op": "error", "code": "plugin", "message": f"The FanFicFare plugin can't be used: {exc}"})
        return 0
    say({"op": "ready"})
    try:
        say(run(request, say))
    except Exception as exc:
        code, message = explain(exc, exceptions)
        print(f"FanFicFare, {request['url']}: {type(exc).__name__}: {str(exc)[:300]}", file=sys.stderr)
        say({"op": "error", "code": code, "message": message})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
