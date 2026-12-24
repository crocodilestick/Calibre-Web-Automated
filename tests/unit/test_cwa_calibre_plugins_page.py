# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Admin page for user Calibre plugins: auth, opt-in gate, form handling. Calibre is mocked."""

import io
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask, render_template
from flask_babel import Babel
from jinja2 import ChoiceLoader, DictLoader, FileSystemLoader

import cps.admin
import cps.usermanagement
import cps.cwa_plugins as page
from calibre_plugins import PluginError

REPO = Path(__file__).resolve().parents[2]

PLUGINS = [
    dict(name="DeACSM", version="0.0.16", type="File type", description="Fulfils ACSM loans",
         enabled=True, file_types=["acsm"], plugin_customization="SECRET-KEY-MATERIAL"),
    dict(name="Other", version="1.0.0", type="File type", description="", enabled=False, file_types=[]),
]


@pytest.fixture
def calls(monkeypatch):
    calls = []
    monkeypatch.setattr(page.calibre_plugins, "list_user_plugins", lambda: PLUGINS)

    def set_enabled(name, enabled):
        if name not in ("DeACSM", "Other"):
            raise PluginError("No user plugin with that name is installed.")
        calls.append(("enable" if enabled else "disable", name))

    def remove(name):
        if name not in ("DeACSM", "Other"):
            raise PluginError("No user plugin with that name is installed.")
        calls.append(("remove", name))

    def install(path):
        assert os.path.isfile(path)
        calls.append(("install", path, Path(path).read_bytes()))
        return "DeACSM"

    monkeypatch.setattr(page.calibre_plugins, "set_plugin_enabled", set_enabled)
    monkeypatch.setattr(page.calibre_plugins, "remove_plugin", remove)
    monkeypatch.setattr(page.calibre_plugins, "install_plugin_zip", install)
    return calls


@pytest.fixture
def as_admin(monkeypatch):
    def set_role(admin):
        monkeypatch.setattr(cps.admin, "current_user", SimpleNamespace(role_admin=lambda: admin))
    set_role(True)
    return set_role


@pytest.fixture
def client(monkeypatch, as_admin, calls):
    monkeypatch.setenv("CALIBRE_CONFIG_DIRECTORY", "/config/.config/calibre")
    monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "true")
    # Skip the login check (anonymous browsing on); admin_required still applies.
    monkeypatch.setattr(cps.usermanagement, "config", SimpleNamespace(
        config_allow_reverse_proxy_header_login=False, config_anonbrowse=1))
    monkeypatch.setattr(page, "render_title_template",
                        lambda name, page=None, **kwargs: render_template(name, **kwargs))

    app = Flask(__name__)
    app.secret_key = "test"
    Babel(app)
    # Render the real page template inside a bare layout.
    app.jinja_loader = ChoiceLoader([DictLoader({"layout.html": "{% block body %}{% endblock %}"}),
                                     FileSystemLoader(str(REPO / "cps/templates"))])
    app.jinja_env.globals.update(_=lambda s, **kw: s % kw if kw else s, csrf_token=lambda: "tok")
    app.add_url_rule("/admin", "admin.admin", lambda: "")
    app.register_blueprint(page.cwa_calibre_plugins)
    return app.test_client()


def flashes(client):
    with client.session_transaction() as session:
        return session.get("_flashes", [])


@pytest.mark.unit
class TestAuth:
    @pytest.mark.parametrize("method,url", [
        ("get", "/cwa-calibre-plugins"),
        ("post", "/cwa-calibre-plugins/upload"),
        ("post", "/cwa-calibre-plugins/enable"),
        ("post", "/cwa-calibre-plugins/disable"),
        ("post", "/cwa-calibre-plugins/remove"),
    ])
    def test_non_admin_is_forbidden(self, client, as_admin, calls, method, url):
        as_admin(False)
        assert getattr(client, method)(url, data={"name": "DeACSM"}).status_code == 403
        assert calls == []


@pytest.mark.unit
class TestListing:
    def test_lists_plugins_and_config_dir(self, client):
        html = client.get("/cwa-calibre-plugins").get_data(as_text=True)
        assert "DeACSM" in html and "0.0.16" in html and "Fulfils ACSM loans" in html and "acsm" in html
        assert "/config/.config/calibre" in html
        assert 'name="csrf_token" value="tok"' in html
        assert "/cwa-calibre-plugins/remove" in html and "confirm(" in html

    def test_never_renders_plugin_customization(self, client):
        html = client.get("/cwa-calibre-plugins").get_data(as_text=True)
        assert "SECRET-KEY-MATERIAL" not in html
        assert "plugin_customization" not in html

    def test_disabled_shows_how_to_enable_and_no_forms(self, client, monkeypatch):
        monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "")
        html = client.get("/cwa-calibre-plugins").get_data(as_text=True)
        assert "DeACSM" in html
        assert "CWA_CALIBRE_PLUGINS=true" in html
        assert "/cwa-calibre-plugins/upload" not in html
        assert "/cwa-calibre-plugins/remove" not in html


@pytest.mark.unit
class TestMutations:
    @pytest.mark.parametrize("url", ["/cwa-calibre-plugins/enable", "/cwa-calibre-plugins/disable",
                                     "/cwa-calibre-plugins/remove"])
    def test_refused_when_opt_in_is_off(self, client, calls, monkeypatch, url):
        monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "false")
        resp = client.post(url, data={"name": "DeACSM"})
        assert resp.status_code == 302 and resp.headers["Location"].endswith("/cwa-calibre-plugins")
        assert calls == []
        assert flashes(client)[0][0] == "warning"

    def test_upload_refused_when_opt_in_is_off(self, client, calls, monkeypatch):
        monkeypatch.setenv("CWA_CALIBRE_PLUGINS", "false")
        client.post("/cwa-calibre-plugins/upload",
                    data={"plugin_file": (io.BytesIO(b"PK"), "p.zip")}, content_type="multipart/form-data")
        assert calls == []

    @pytest.mark.parametrize("action", ["enable", "disable", "remove"])
    def test_form_name_is_passed_through(self, client, calls, action):
        resp = client.post(f"/cwa-calibre-plugins/{action}", data={"name": "Other"})
        assert resp.status_code == 302
        assert calls == [(action, "Other")]
        assert flashes(client) == [("success", {"enable": "Enabled", "disable": "Disabled",
                                                "remove": "Removed"}[action] + " Calibre plugin Other.")]

    def test_unknown_name_flashes_plugin_error(self, client, calls):
        resp = client.post("/cwa-calibre-plugins/remove", data={"name": "../../etc"})
        assert resp.status_code == 302
        assert calls == []
        assert flashes(client) == [("error", "No user plugin with that name is installed.")]


@pytest.mark.unit
class TestUpload:
    def test_rejects_non_zip(self, client, calls):
        client.post("/cwa-calibre-plugins/upload",
                    data={"plugin_file": (io.BytesIO(b"x"), "plugin.py")}, content_type="multipart/form-data")
        assert calls == []
        assert flashes(client)[0][0] == "error"

    def test_rejects_missing_file(self, client, calls):
        client.post("/cwa-calibre-plugins/upload", data={})
        assert calls == []
        assert flashes(client)[0][0] == "error"

    def test_installs_zip_from_temp_path(self, client, calls):
        resp = client.post("/cwa-calibre-plugins/upload",
                           data={"plugin_file": (io.BytesIO(b"PK zip bytes"), "../../DeACSM 0.0.16.zip")},
                           content_type="multipart/form-data")
        assert resp.status_code == 302
        (action, path, data), = calls
        assert action == "install" and data == b"PK zip bytes"
        assert os.path.basename(path) == "plugin.zip"  # client file name never used as a path
        assert not os.path.exists(path)  # temp dir cleaned up
        assert flashes(client) == [("success", "Installed Calibre plugin DeACSM.")]

    def test_install_error_is_flashed(self, client, monkeypatch):
        def fail(path):
            raise PluginError("Plugin file is not a zip.")
        monkeypatch.setattr(page.calibre_plugins, "install_plugin_zip", fail)
        client.post("/cwa-calibre-plugins/upload",
                    data={"plugin_file": (io.BytesIO(b"x"), "p.zip")}, content_type="multipart/form-data")
        assert flashes(client) == [("error", "Plugin file is not a zip.")]

    def test_oversized_upload_is_refused_before_saving(self, client, calls, monkeypatch):
        monkeypatch.setattr(page.calibre_plugins, "MAX_PLUGIN_ZIP_BYTES", 10)
        client.post("/cwa-calibre-plugins/upload",
                    data={"plugin_file": (io.BytesIO(b"x" * (2 * 1024 * 1024)), "big.zip")},
                    content_type="multipart/form-data")
        assert calls == []
        assert flashes(client) == [("error", "Plugin file is too large.")]

    @pytest.mark.parametrize("filename", ["插件.zip", "DeACSM.ZIP"])
    def test_non_ascii_or_upper_case_zip_names_are_accepted(self, client, calls, filename):
        client.post("/cwa-calibre-plugins/upload",
                    data={"plugin_file": (io.BytesIO(b"PK"), filename)}, content_type="multipart/form-data")
        assert [c[0] for c in calls] == ["install"]

    def test_oversized_stream_without_declared_size_is_cut_off(self, client, calls, monkeypatch):
        monkeypatch.setattr(page.calibre_plugins, "MAX_PLUGIN_ZIP_BYTES", 10)
        # Bypass the Content-Length pre-check to exercise the streaming cap.
        import flask
        monkeypatch.setattr(flask.Request, "content_length", property(lambda self: None))
        client.post("/cwa-calibre-plugins/upload",
                    data={"plugin_file": (io.BytesIO(b"x" * 100), "p.zip")}, content_type="multipart/form-data")
        assert calls == []
        assert flashes(client) == [("error", "Plugin file is too large.")]
