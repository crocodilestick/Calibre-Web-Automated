# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The static web app at /: files, the pages' addresses, caching."""

import re
from pathlib import Path

import pytest

from cps import spa

ROUTES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "routes"


@pytest.fixture
def build_dir(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html><title>shell</title>")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    immutable = tmp_path / "_app" / "immutable" / "entry"
    immutable.mkdir(parents=True)
    (immutable / "start.abc123.js").write_text("export {}")
    monkeypatch.setattr(spa, "FRONTEND_DIR", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("path", ["/", "/book/1", "/book/1/edit", "/browse/authors/3", "/login",
                                  "/admin/users/2", "/admin/users/", "/wiki/start/upgrading"])
def test_client_routes_get_the_shell_without_login(client, build_dir, path):
    resp = client.get(path)
    assert resp.status_code == 200
    assert b"<title>shell</title>" in resp.data
    assert resp.headers["Cache-Control"] == "no-cache"


def test_static_file_is_served(client, build_dir):
    resp = client.get("/favicon.svg")
    assert resp.status_code == 200
    assert resp.data == b"<svg/>"


def test_fingerprinted_assets_are_cached_forever(client, build_dir):
    resp = client.get("/_app/immutable/entry/start.abc123.js")
    assert resp.status_code == 200
    assert "immutable" in resp.headers["Cache-Control"]


def test_files_of_the_app_carry_no_session(admin_client, build_dir):
    """A cookie on them (or "Vary: Cookie") makes the browser fetch every script again on
    each page load. The API and the pages keep renewing the session."""
    for path in ("/_app/immutable/entry/start.abc123.js", "/favicon.svg"):
        resp = admin_client.get(path)
        assert resp.status_code == 200
        assert "Set-Cookie" not in resp.headers and "Cookie" not in resp.headers.get("Vary", "")
    resp = admin_client.get("/api/v1/auth/me")
    assert resp.status_code == 200 and "Set-Cookie" in resp.headers


def test_missing_asset_is_404_not_the_shell(client, build_dir):
    assert client.get("/_app/immutable/entry/gone.js").status_code == 404


@pytest.mark.parametrize("path", ["/_app/../../../etc/passwd", "/icons/../../../etc/passwd",
                                  "/_app/%2e%2e/%2e%2e/%2e%2e/etc/passwd"])
def test_no_file_outside_the_build(client, build_dir, path):
    assert b"root:" not in client.get(path).data


def test_every_page_of_the_app_has_its_address():
    """A page missing from spa.PAGES works by clicking, and is a 404 when it is reloaded."""
    def address(folder):
        parts = [p for p in folder.relative_to(ROUTES).parts if not p.startswith("(")]
        return "/" + "/".join(re.sub(r"^\[(?:\.\.\.)?\w+\]$", "<>", p) for p in parts)
    routes = {address(f.parent) for f in ROUTES.rglob("+page.*")}
    assert {re.sub(r"<[^>]+>", "<>", page) for page in spa.PAGES} == routes


def test_every_page_answers_as_the_app(api_app, client, build_dir):
    """The classic book lists were at /<data>/<sort>/<id>, which fits most of these."""
    for page in spa.PAGES:
        for value in ("5", "authors"):
            path = re.sub(r"<[^>]+>", value, page)
            resp = client.get(path)
            assert resp.status_code == 200 and b"<title>shell</title>" in resp.data, path


@pytest.mark.parametrize("path", [
    "/nothing", "/app", "/wp-login.php", "/admin/nothing", "/book", "/book/1/nothing", "/syncs/progress", "/v1/library/sync",
    "/api/v1/nothing", "/opds/nothing", "/kobo/nothing/v1/x", "/static/nothing.js", "/apple", "/favicon.svg/x"])
def test_an_unknown_address_is_not_the_app(client, build_dir, path):
    """E-readers and reading apps ask for addresses CWA doesn't have, and need to be told so."""
    resp = client.get(path, follow_redirects=True)
    assert resp.status_code in (401, 404), (path, resp.status_code)
    assert b"<title>shell</title>" not in resp.data


def test_a_path_prefix_reaches_everything_the_page_loads(client, build_dir):
    (build_dir / "index.html").write_text(
        '<link href="/_app/immutable/a.js"><link href="/favicon.svg"><link href="/manifest.webmanifest">'
        '<link href="/icons/apple-touch-icon.png"><script src="/i18n.js"></script>'
        '<script>{ __sveltekit_1 = { base: "" }; import("/_app/immutable/b.js") }</script>')
    page = client.get("/cwa/book/1", headers={"X-Script-Name": "/cwa"}).get_data(as_text=True)
    assert re.findall(r'"([^"]*)"', page) == [
        "/cwa/_app/immutable/a.js", "/cwa/favicon.svg", "/cwa/manifest.webmanifest", "/cwa/icons/apple-touch-icon.png",
        "/cwa/i18n.js", "/cwa", "/cwa/_app/immutable/b.js"]


def test_unbuilt_frontend_says_so(client, tmp_path, monkeypatch):
    monkeypatch.setattr(spa, "FRONTEND_DIR", str(tmp_path / "missing"))
    resp = client.get("/")
    assert resp.status_code == 404
    assert b"not built" in resp.data


def test_web_app_may_show_covers_from_other_hosts(client, build_dir):
    # Metadata search results and Hardcover matches link covers on other hosts.
    csp = client.get("/admin/hardcover").headers.get("Content-Security-Policy", "")
    img_src = next(part for part in csp.split(";") if part.strip().startswith("img-src"))
    assert "https:" in img_src.split()


def test_shell_scripts_run_by_hash_and_book_frames_get_no_inline_script(client, tmp_path, monkeypatch):
    """The EPUB reader renders books in same-origin blob iframes that inherit the shell's
    policy: only the shell's own inline scripts (by hash) and same-origin files may run."""
    import base64
    import hashlib
    boot = "\n\t__sveltekit_x = {base: ""};\n"
    (tmp_path / "index.html").write_text(
        f'<!doctype html><script type="module" src="/_app/x.js"></script><script>{boot}</script>')
    monkeypatch.setattr(spa, "FRONTEND_DIR", str(tmp_path))
    csp = client.get("/read/1").headers["Content-Security-Policy"]
    script_src = next(d for d in csp.split(";") if d.strip().startswith("script-src")).split()
    digest = base64.b64encode(hashlib.sha256(boot.encode()).digest()).decode()
    assert f"'sha256-{digest}'" in script_src
    assert "'self'" in script_src
    assert "'unsafe-inline'" not in script_src and "'unsafe-eval'" not in script_src
    assert "frame-src 'self' blob:" in csp


FRONTEND_STATIC = ROUTES.parents[1] / "static"


def test_install_manifest_is_served_as_a_manifest(client, build_dir):
    (build_dir / "manifest.webmanifest").write_text("{}")
    resp = client.get("/manifest.webmanifest")
    assert resp.status_code == 200
    assert resp.mimetype == "application/manifest+json"


def test_install_manifest_meets_the_install_rules():
    """Phones offer "Install app" / "Add to Home Screen" only with these fields."""
    import json
    from PIL import Image
    manifest = json.loads((FRONTEND_STATIC / "manifest.webmanifest").read_text())
    assert manifest["name"] and manifest["short_name"]
    assert manifest["display"] == "standalone"
    # Relative to the manifest (/manifest.webmanifest), so a proxy prefix still works.
    assert manifest["start_url"] == "./" and manifest["scope"] == "./"
    assert not any(icon["src"].startswith("/") for icon in manifest["icons"])
    sizes = {}
    for icon in manifest["icons"]:
        path = FRONTEND_STATIC / icon["src"]
        assert path.is_file(), icon["src"]
        if icon["type"] == "image/png":
            with Image.open(path) as img:
                assert f"{img.width}x{img.height}" == icon["sizes"]
            sizes.setdefault(icon["purpose"], set()).add(icon["sizes"])
    assert {"192x192", "512x512"} <= sizes["any"]
    assert "512x512" in sizes["maskable"]


def test_shell_links_the_manifest_and_tints_the_bar():
    shell = (FRONTEND_STATIC.parent / "src" / "app.html").read_text()
    assert 'rel="manifest" href="%sveltekit.assets%/manifest.webmanifest"' in shell
    assert '<meta name="theme-color" content="#0e1a17" />' in shell
    assert 'rel="apple-touch-icon"' in shell
