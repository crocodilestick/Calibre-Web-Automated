# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""calibre plugins: found, registered, reported, and run on every way a book comes in.

calibre itself is replaced by a small calibre-debug that answers plugin_helper.py's requests
from the zips in the plugins folder.
"""

import bz2
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]

FAKE = r'''#!%s
import json, os, sys, shutil, zipfile
conf = os.environ["CALIBRE_CONFIG_DIRECTORY"]
pdir, listing = os.path.join(conf, "plugins"), os.path.join(conf, "customize.py.json")
ask, answer = sys.argv[-2:]
request = json.load(open(ask))
with open(os.path.join(conf, "calls"), "a") as f:
    f.write(request["op"] + "\n")
try:
    conf_data = json.load(open(listing))
except FileNotFoundError:
    conf_data = {}
plugins = conf_data.setdefault("plugins", {})
off = conf_data.setdefault("off", [])
custom = conf_data.setdefault("plugin_customization", {})
def spec(path):
    with zipfile.ZipFile(path) as zf:
        return json.loads(zf.read("__init__.py"))
problems, added = [], []
def add(path):
    try:
        name = spec(path)["name"]
    except Exception as ex:
        problems.append({"file": os.path.basename(path), "error": str(ex)}); return
    own = os.path.join(pdir, name + ".zip")
    if os.path.abspath(path) != own:
        shutil.copyfile(path, own)
        if os.path.dirname(path) == pdir: os.remove(path)
    plugins[name] = own; added.append(name)
if request["op"] == "import":
    books = []
    for book in request["books"]:
        path = out = book["path"]
        stem, ext = os.path.splitext(os.path.basename(path))
        if ext == ".kfx" or stem.startswith("notes"):
            os.makedirs(book["out"], exist_ok=True)
            out = os.path.join(book["out"], stem + ".epub"); shutil.copyfile(path, out)
            if ext == ".epub":
                with zipfile.ZipFile(out, "a") as zf: zf.writestr("plugin.txt", "was here")
        books.append({"error": "it broke"} if stem == "bad" else {"path": out, "plugins": ["Fake"]})
    json.dump({"books": books}, open(answer, "w")); sys.exit()
if request["op"] == "fetch":
    source = os.path.join(os.environ["FAKE_SERVER"], request["url"].rsplit("/", 1)[1])
    if os.path.exists(source): shutil.copyfile(source, request["path"])
    json.dump({} if os.path.exists(source) else {"error": "no route to host"}, open(answer, "w")); sys.exit()
if request["op"] == "add":
    for p in request["paths"]: add(p)
if request["op"] in ("remove", "update") and request["name"] not in plugins:
    json.dump({"error": "not_installed"}, open(answer, "w")); sys.exit()
if request["op"] == "remove":
    os.remove(plugins.pop(request["name"]))
if request["op"] == "update":
    if request.get("customization") is not None: custom[request["name"]] = request["customization"]
    if request.get("enabled") is False: off.append(request["name"])
for n in sorted(os.listdir(pdir)):
    if n.endswith(".zip") and os.path.join(pdir, n) not in plugins.values(): add(os.path.join(pdir, n))
json.dump(conf_data, open(listing, "w"))
base = dict(version="1", author="", description="", kind="File type", error=None, file_types=[], runs=[], import_types=[],
            after_every_import=False, after_import_types=[], customization_help=None, desktop_settings=False)
json.dump({"plugins": [dict(base, enabled=n not in off, customization=custom.get(n, ""), **spec(p)) for n, p in plugins.items()],
           "problems": problems, "added": added}, open(answer, "w"))
''' % sys.executable


def plugin_zip(name="Fake", **spec):
    spec.setdefault("file_types", ["epub", "kfx"])
    spec.setdefault("import_types", spec["file_types"])
    spec.setdefault("runs", ["import", "convert"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("__init__.py", json.dumps({"name": name, **spec}))
    return buf.getvalue()


@pytest.fixture
def store(tmp_path, monkeypatch):
    from cps.library import plugin_store
    config, bins, run = tmp_path / "config", tmp_path / "bin", tmp_path / "run"
    for d in (config / ".config" / "calibre" / "plugins", bins, run):
        d.mkdir(parents=True)
    for tool in ("calibre-debug", "calibredb"):
        (bins / tool).write_text(FAKE)
        (bins / tool).chmod(0o755)
    monkeypatch.setenv("CWA_CONFIG_DIR", str(config))
    monkeypatch.setenv("CWA_RUNTIME_DIR", str(run))
    monkeypatch.setenv("CWA_CALIBRE_DIR", str(bins))
    monkeypatch.delenv("CALIBRE_CONFIG_DIRECTORY", raising=False)
    monkeypatch.setattr(plugin_store, "_memory", {})
    return plugin_store


def folder(store):
    return Path(store.plugins_folder())


def calls(store):
    f = Path(store.config_folder()) / "calls"
    return f.read_text().split() if f.exists() else []


def names(data):
    return [p["name"] for p in data["plugins"]]


def upload(tmp_path, *files):
    out = []
    for n, (name, body) in enumerate(files):
        path = tmp_path / f"upload{n}"
        path.write_bytes(body)
        out.append((name, str(path)))
    return out


# ── one settings folder for every calibre ─────────────────────────────────
def test_every_calibre_gets_the_plugins_folder(store, monkeypatch, tmp_path):
    from cps import paths
    from cps.library import writer
    want = str(tmp_path / "config" / ".config" / "calibre")
    assert paths.calibre_env({"HOME": "/root"})["CALIBRE_CONFIG_DIRECTORY"] == want
    # the library writer: also when HOME is writable, as /root is in a root container
    assert writer._calibre_env({"HOME": str(tmp_path)})["CALIBRE_CONFIG_DIRECTORY"] == want
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", "/mine")
    assert paths.calibre_env()["CALIBRE_CONFIG_DIRECTORY"] == "/mine"


def test_the_web_process_passes_it_on(tmp_path):
    """Convert on the book page inherits the web process's environment; it had HOME=/root
    and so no plugins (#623)."""
    env = {k: v for k, v in os.environ.items() if k != "CALIBRE_CONFIG_DIRECTORY"}
    env.update(CWA_CONFIG_DIR=str(tmp_path), CALIBRE_DBPATH=str(tmp_path), HOME="/nonexistent")
    code = "import os, cps; print('GOT', os.environ['CALIBRE_CONFIG_DIRECTORY'])"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert f"GOT {tmp_path}/.config/calibre" in out.stdout, out.stderr[-2000:]


def test_nothing_shadows_calibres_plugin_package():
    """calibre-debug -e puts cps/library first on sys.path, and calibre loads every plugin
    as calibre_plugins.<name>."""
    assert not list((ROOT / "cps" / "library").glob("calibre_plugins*"))


# ── the list ──────────────────────────────────────────────────────────────
def test_no_plugins_never_starts_calibre(store):
    assert store.inventory() == {"plugins": [], "problems": [], "notice": None, "error": None}
    assert not store.runs_on_import("epub") and not store.wants_calibredb("epub") and not store.can_read("acsm")
    assert calls(store) == []


def test_a_copied_zip_is_registered_and_the_answer_cached(store):
    (folder(store) / "download (1).zip").write_bytes(plugin_zip())
    assert names(store.inventory()) == ["Fake"]
    assert [p.name for p in folder(store).iterdir()] == ["Fake.zip"]
    store._memory.clear()              # another process reads the cache file
    assert names(store.inventory()) == ["Fake"]
    assert calls(store) == ["sync"]
    (folder(store) / "Second.zip").write_bytes(plugin_zip("Second"))
    assert names(store.inventory()) == ["Fake", "Second"]
    assert calls(store) == ["sync", "sync"]


def test_a_zip_that_does_not_load_is_named(store):
    (folder(store) / "broken.zip").write_bytes(b"junk")
    data = store.inventory()
    assert data["plugins"] == [] and data["problems"][0]["file"] == "broken.zip"


def test_damaged_list_is_set_aside(store):
    """A hand-edited path with a stray backslash made calibre ignore every plugin (#623, #1372)."""
    (folder(store) / "Fake.zip").write_bytes(plugin_zip())
    Path(store.customize_file()).write_text('{"plugins": {"Fake": "/x/\\D.zip"}}')
    data = store.inventory()
    assert names(data) == ["Fake"] and "not valid JSON" in data["notice"]
    assert len(list(Path(store.config_folder()).glob("customize.py.json.damaged-*"))) == 1


def test_no_calibre_is_an_error_not_a_crash(store, monkeypatch, tmp_path):
    (folder(store) / "Fake.zip").write_bytes(plugin_zip())
    monkeypatch.setenv("CWA_CALIBRE_DIR", str(tmp_path / "gone"))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(store._paths(), "CALIBRE_DIRS", ())
    data = store.inventory()
    assert data["plugins"] == [] and data["error"]
    assert not store.wants_calibredb("epub")


def test_which_plugins_count(store):
    folder(store).joinpath("a.zip").write_bytes(plugin_zip("Desktop", file_types=[], runs=[]))
    assert not store.wants_calibredb("epub")
    folder(store).joinpath("b.zip").write_bytes(plugin_zip("Kfx", file_types=["kfx"], runs=["input"], import_types=[]))
    assert store.can_read("kfx") and store.converts_from("KFX") and not store.runs_on_import("kfx")
    assert not store.converts_from("EPUB")      # plain formats don't ask
    folder(store).joinpath("c.zip").write_bytes(plugin_zip("After", file_types=[], runs=["added"], after_every_import=True))
    assert store.wants_calibredb("epub") and not store.runs_on_import("epub")
    store.update("After", enabled=False)
    assert not store.wants_calibredb("epub")


# ── installing ────────────────────────────────────────────────────────────
def test_install_update_remove(store, tmp_path):
    data = store.install(upload(tmp_path, ("Fake v2.zip", plugin_zip()), ("fake.json", b'{"a": 1}')))
    assert data["added"] == ["Fake"] and data["settings_files"] == 1
    assert json.loads((folder(store) / "fake.json").read_text()) == {"a": 1}
    assert store.update("Fake", customization="x, y")["plugins"][0]["customization"] == "x, y"
    assert store.remove("Fake")["plugins"] == []
    with pytest.raises(store.PluginError) as err:
        store.remove("Fake")
    assert err.value.status == 404


@pytest.mark.parametrize("name,body", [("x.zip", b"nope"), ("x.json", b"{"), ("book.zip", None)])
def test_install_refuses_other_files(store, tmp_path, name, body):
    if body is None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("book.txt", "hello")
        body = buf.getvalue()
    with pytest.raises(store.PluginError):
        store.install(upload(tmp_path, (name, body)))
    assert list(folder(store).iterdir()) == []


def test_a_desktop_settings_folder(store, tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("calibre/plugins/Fake.zip", plugin_zip())
        zf.writestr("calibre/plugins/Fake/account.xml", "<a/>")
        zf.writestr("calibre/plugins/../../../evil.txt", "x")
        zf.writestr("/evil.txt", "x")
        zf.writestr("__MACOSX/calibre/plugins/._Fake.zip", "x")
        zf.writestr("calibre/gui.json", "{}")
        link = zipfile.ZipInfo("calibre/plugins/link")
        link.external_attr = 0o120777 << 16
        zf.writestr(link, "/etc/passwd")
        zf.writestr("calibre/customize.py.json", json.dumps({
            "plugins": {"Fake": "/Users/me/Fake.zip"}, "plugin_customization": {"Fake": "from the mac"},
            "disabled_plugins": {"__class__": "set", "__value__": ["Fake", "Not a plugin of mine"]}}))
    data = store.install(upload(tmp_path, ("calibre.zip", buf.getvalue())))
    assert data["added"] == ["Fake"] and data["plugins"][0]["customization"] == "from the mac"
    found = sorted(str(p.relative_to(folder(store))) for p in folder(store).rglob("*") if p.is_file() or p.is_symlink())
    assert found == ["Fake.zip", "Fake/account.xml"]
    assert not list(tmp_path.rglob("evil.txt"))
    listing = json.loads(Path(store.customize_file()).read_text())
    assert listing["disabled_plugins"]["__value__"] == ["Fake"]
    assert "/Users/" not in json.dumps(listing)


def test_a_zip_bomb_is_refused(store, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "MAX_TOTAL_BYTES", 10)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("plugins/Fake.zip", plugin_zip())
    with pytest.raises(store.PluginError) as err:
        store.install(upload(tmp_path, ("p.zip", buf.getvalue())))
    assert err.value.status == 413


# ── ingest ────────────────────────────────────────────────────────────────
@pytest.fixture
def scripts(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))


def test_epubs_leave_the_fast_path_for_a_plugin(store, scripts, tmp_path):
    """CWA writes EPUB imports to metadata.db itself, so a plugin that wants calibre's open
    library after an import never ran (#243). One that only changes the file runs first."""
    import cwa_ingest_batch as ib
    settings = {"ignored_formats": [], "target_format": "epub", "auto_convert": True}
    book = tmp_path / "a.epub"
    book.write_bytes(b"x")
    assert ib.eligible(str(book), settings)
    (folder(store) / "Fake.zip").write_bytes(plugin_zip())
    assert ib.eligible(str(book), settings)
    (folder(store) / "After.zip").write_bytes(plugin_zip("After", file_types=[], runs=["added"], after_every_import=True))
    assert not ib.eligible(str(book), settings)


def epub(path):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                    '<rootfiles><rootfile full-path="c.opf"/></rootfiles></container>')
        zf.writestr("c.opf", '<package xmlns="http://www.idpf.org/2007/opf"><metadata '
                    'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title></metadata></package>')
    return str(path)


def test_a_batch_runs_the_plugins_in_one_calibre(store, scripts, tmp_path, monkeypatch):
    import cwa_ingest_batch as ib
    kept = []
    monkeypatch.setattr(ib, "backup", lambda path, kind: kept.append((os.path.basename(path), kind)))
    monkeypatch.setattr(ib, "read_settings", lambda: {"backup_conversions": True})
    books = [epub(tmp_path / n) for n in ("a.epub", "notes.epub", "bad.epub")]
    items = ib.prepare_all(books, str(tmp_path / "none"), False)
    assert calls(store) == [] and all(i["path"] == i["staged"] for i in items)      # no plugin, no calibre
    (folder(store) / "Fake.zip").write_bytes(plugin_zip())
    plain, changed, failed = ib.prepare_all(books, str(tmp_path / "work"), False)
    assert calls(store) == ["sync", "import"]
    assert plain["path"] == plain["staged"] and failed["path"] == failed["staged"]
    assert "plugin.txt" in zipfile.ZipFile(changed["path"]).namelist()
    assert "plugin.txt" not in zipfile.ZipFile(changed["staged"]).namelist()        # the backup keeps the original
    assert os.path.basename(changed["path"]) == "notes.epub" and kept == [("notes.epub", "converted")]


def test_a_batch_survives_calibre_failing(store, scripts, tmp_path, monkeypatch):
    import cwa_ingest_batch as ib
    (folder(store) / "Fake.zip").write_bytes(plugin_zip())
    assert ib.plugin_store.runs_on_import("epub")

    def boom(_books):
        raise ib.plugin_store.PluginError("timeout", "too slow")
    monkeypatch.setattr(ib.plugin_store, "run_imports", boom)
    item, = ib.prepare_all([epub(tmp_path / "notes.epub")], str(tmp_path / "work"), False)
    assert item["path"] == item["staged"]


@pytest.fixture
def processor(store, scripts, tmp_path):
    import ingest_processor
    book = tmp_path / "Book.kfx"
    book.write_bytes(b"book")
    nbp = object.__new__(ingest_processor.NewBookProcessor)
    nbp.filepath, nbp.filename, nbp.target_format = str(book), "Book.kfx", "epub"
    nbp.tmp_conversion_dir = str(tmp_path / "conversion")
    nbp.cwa_settings = {"auto_backup_conversions": False}
    nbp.supported_book_formats = {"epub", "kfx", "acsm"}
    nbp.can_convert, nbp.input_format = nbp.can_convert_check()
    nbp.is_target_format = False
    return nbp


def test_import_plugins_run_before_conversion(store, processor):
    """What a plugin makes of a file is what gets imported, with no second conversion."""
    processor.run_import_plugins()
    assert processor.book_file == processor.filepath and processor.needs_plugin()
    (folder(store) / "Fake.zip").write_bytes(plugin_zip())
    assert not processor.needs_plugin()
    processor.run_import_plugins()
    assert processor.book_file.endswith("conversion/plugins/Book.epub")
    assert processor.is_target_format and processor.input_format == "epub"
    assert os.path.exists(processor.filepath)


def test_a_failing_plugin_does_not_lose_the_book(store, processor, monkeypatch):
    (folder(store) / "Fake.zip").write_bytes(plugin_zip())

    def boom(*_a, **_k):
        raise processor.run_import_plugins.__globals__["plugin_store"].PluginError("timeout", "too slow")
    monkeypatch.setattr(processor.run_import_plugins.__globals__["plugin_store"], "run_import", boom)
    processor.run_import_plugins()
    assert processor.book_file == processor.filepath


# ── books a plugin did not unlock ─────────────────────────────────────────
ADEPT = ('<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container" xmlns:enc="http://www.w3.org/2001/04/xmlenc#">'
         '<enc:EncryptedData><enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>'
         '<enc:CipherData><enc:CipherReference URI="c.html"/></enc:CipherData></enc:EncryptedData></encryption>')
FONTS = ADEPT.replace("http://www.w3.org/2001/04/xmlenc#aes128-cbc", "http://www.idpf.org/2008/embedding")


def locked(path, encryption=ADEPT, rights=True):
    epub(path)
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr("META-INF/encryption.xml", encryption)
        if rights:
            zf.writestr("META-INF/rights.xml", "<adept:rights xmlns:adept=\"http://ns.adobe.com/adept\"/>")
    return str(path)


def test_which_epubs_are_still_locked(store, tmp_path):
    assert store.epub_drm_scheme(locked(tmp_path / "adept.epub")) == "Adobe ADEPT"
    assert store.epub_drm_scheme(locked(tmp_path / "other.epub", rights=False)) == "unknown"
    assert store.epub_drm_scheme(locked(tmp_path / "fonts.epub", FONTS)) is None     # font obfuscation only
    assert store.epub_drm_scheme(epub(tmp_path / "plain.epub")) is None
    (tmp_path / "junk.epub").write_bytes(b"not a zip")
    assert store.epub_drm_scheme(str(tmp_path / "junk.epub")) is None


def test_a_batch_leaves_a_locked_book_to_the_per_file_path(store, scripts, tmp_path):
    """There it is imported with a warning, or refused, and the fixer never rewrites it."""
    import cwa_ingest_batch as ib
    item = ib.prepare(locked(tmp_path / "a.epub"), str(tmp_path / "work"), True)
    assert item == {"error": "still DRM-protected", "per_file": True}
    assert "error" not in ib.prepare(epub(tmp_path / "b.epub"), str(tmp_path / "work2"), False)


@pytest.fixture
def locked_book(processor, tmp_path, monkeypatch):
    processor.filepath = locked(tmp_path / "Locked.epub")
    processor.filename = "Locked.epub"
    processor.kept = []
    monkeypatch.setattr(processor, "backup", lambda path, backup_type: processor.kept.append(backup_type))
    return processor


def test_a_locked_book_is_imported_with_a_warning(store, locked_book, monkeypatch, capsys):
    monkeypatch.delenv("CWA_INGEST_REJECT_DRM", raising=False)
    assert not locked_book.refuse_drm_locked()
    out = capsys.readouterr().out
    assert "still DRM-protected (Adobe ADEPT)" in out and "CWA_INGEST_REJECT_DRM" in out
    assert locked_book.kept == []
    locked_book.is_kindle_epub_fixer = True
    assert not locked_book.wants_epub_fixer(locked_book.filepath)


def test_a_locked_book_can_be_refused(store, locked_book, monkeypatch, capsys):
    monkeypatch.setenv("CWA_INGEST_REJECT_DRM", "true")
    assert locked_book.refuse_drm_locked()
    assert "not imported" in capsys.readouterr().out and locked_book.kept == ["failed"]
    locked_book.filepath = epub(locked_book.filepath + ".plain.epub")
    assert not locked_book.refuse_drm_locked()


def test_the_helper_does_not_shadow_a_plugins_own_modules(tmp_path):
    """calibre-debug -e puts cps/library first on sys.path. A plugin whose prefs.py does
    "from __init__ import PLUGIN_NAME" got cps/library/__init__.py and failed on every book."""
    plugin = tmp_path / "SomePlugin"
    plugin.mkdir()
    (plugin / "__init__.py").write_text("PLUGIN_NAME = 'SomePlugin'\n")
    (plugin / "prefs.py").write_text("from __init__ import PLUGIN_NAME\n")
    library, helper = ROOT / "cps" / "library", ROOT / "cps" / "library" / "plugin_helper.py"
    code = (f"import runpy, sys; sys.path[:0] = [{str(library)!r}]; sys.path.append({str(plugin)!r}); "
            f"runpy.run_path({str(helper)!r}); import prefs; print(prefs.PLUGIN_NAME)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "SomePlugin"


# ── calibre's plugin list ─────────────────────────────────────────────────
def entry(name, category="File Type", **more):
    return {"name": name, "index_name": name, "version": [1, 2, 0], "file": "123.zip", "category": category,
            "author": "A", "description": "Does\n things", "deprecated": False, "last_modified": "2026-12-10T13:19:59",
            "size": 10, "supported_platforms": ["windows", "osx", "linux"],
            "thread_url": "https://www.mobileread.com/forums/showthread.php?t=1", **more}


@pytest.fixture
def server(store, tmp_path, monkeypatch):
    from cps.library import plugin_catalogue
    root = tmp_path / "server"
    root.mkdir()
    monkeypatch.setenv("FAKE_SERVER", str(root))
    monkeypatch.setattr(plugin_catalogue.plugin_store, "_memory", {})

    def publish(*entries):
        (root / "plugins.json.bz2").write_bytes(bz2.compress(json.dumps({e["name"]: e for e in entries}).encode()))
    plugin_catalogue.publish, plugin_catalogue.root = publish, root
    yield plugin_catalogue
    del plugin_catalogue.publish, plugin_catalogue.root


def test_the_list_says_what_works_here(server, monkeypatch):
    server.publish(entry("Notes"), entry("KFX Input", "Conversion Input"), entry("Buttons", "GUI"), entry("Odd", None),
                   entry("KePub Input", "Conversion Input"), entry("Language Cleaner", "Conversion Input"),
                   entry("Old", deprecated=True), entry("Evil", file="../x.zip"), entry("Broken", version=None),
                   entry("Win", supported_platforms=["windows"]), entry("Books", "Metadata Source"), entry("Link", thread_url="javascript:alert(1)"))
    monkeypatch.setattr(server.sys, "platform", "linux")
    rows = {r["name"]: r for r in server.catalogue()["plugins"]}
    assert {n for n, r in rows.items() if r["works"]} == {"Notes", "KFX Input", "Link"}
    assert not {"Old", "Evil", "Broken"} & set(rows)
    assert {n: r["group"] for n, r in rows.items() if not r["works"]} == {
        "Buttons": "desktop", "Odd": "desktop", "Language Cleaner": "desktop", "Books": "covered",
        "KePub Input": "other", "Win": "other"}
    assert all(r["why_not"] for r in rows.values() if not r["works"])
    assert rows["Notes"]["description"] == "Does things" and rows["Notes"]["version"] == "1.2.0"
    assert rows["Notes"]["link"] and not rows["Link"]["link"]


def test_the_list_is_kept_a_day_and_survives_an_outage(server, store, monkeypatch):
    with pytest.raises(store.PluginError) as err:
        server.catalogue()
    assert err.value.status == 502 and "no route to host" in str(err.value)
    server.publish(entry("Notes"))
    server.catalogue()
    server.catalogue()
    assert calls(store) == ["fetch", "fetch"]
    (server.root / "plugins.json.bz2").write_bytes(b"not a list")
    old = server.catalogue(refresh=True)
    assert old["error"] and [r["name"] for r in old["plugins"]] == ["Notes"]
    later = server.time.time() + server.MAX_AGE + 1
    monkeypatch.setattr(server.time, "time", lambda: later)
    assert server.catalogue()["error"]                    # asked again after a day


def test_install_and_update_from_the_list(server, store):
    server.publish(entry("Fake"), entry("Buttons", "GUI"), entry("Other", file="456.zip"))
    (server.root / "123.zip").write_bytes(plugin_zip(version="1.0"))
    (server.root / "456.zip").write_bytes(plugin_zip("Surprise"))
    data = server.install("Fake")
    assert data["added"] == ["Fake"] and server.updates(data["plugins"]) == {"Fake": "1.2.0"}
    (server.root / "123.zip").write_bytes(plugin_zip(version="1.2"))
    assert server.updates(server.install("Fake")["plugins"]) == {}       # 1.2 is 1.2.0
    for name, status in (("Nope", 404), ("Buttons", 409)):
        with pytest.raises(store.PluginError) as err:
            server.install(name)
        assert err.value.status == status
    with pytest.raises(store.PluginError):
        server.install("Other")                           # the zip holds another plugin
