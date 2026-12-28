# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""/api/v1/avatars: profile pictures stored in user_profiles.json like the classic CWA pages."""

import base64
import json

import pytest

from conftest import login  # noqa: F401

PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\nfakepng").decode()


@pytest.fixture
def store(api_app, tmp_path, monkeypatch):
    from cps.api import avatars
    path = tmp_path / "config" / "user_profiles.json"
    monkeypatch.setattr(avatars, "_profiles_path", lambda: str(path))
    return path


@pytest.mark.unit
class TestProfilePictures:
    def test_me_empty(self, reader_client, store):
        body = reader_client.get("/api/v1/avatars/me").get_json()
        assert body == {"name": "reader", "image": None, "can_edit": False}

    def test_admin_assigns_and_user_reads(self, api_app, client, store):
        login(client, "admin")
        resp = client.put("/api/v1/avatars/reader", json={"image_data": PNG})
        assert resp.status_code == 200, resp.get_data(as_text=True)
        assert json.loads(store.read_text()) == {"reader": PNG}
        assert client.get("/api/v1/avatars").get_json()["items"] == {"reader": PNG}
        reader = api_app.test_client()
        login(reader, "reader")
        assert reader.get("/api/v1/avatars/me").get_json()["image"] == PNG
        assert reader.get("/api/v1/avatars").get_json()["items"]["reader"] == PNG

    def test_admin_sets_own_and_deletes(self, admin_client, store):
        assert admin_client.get("/api/v1/avatars/me").get_json()["can_edit"] is True
        assert admin_client.put("/api/v1/avatars/me", json={"image_data": PNG}).status_code == 200
        assert admin_client.get("/api/v1/avatars/me").get_json()["image"] == PNG
        assert admin_client.delete("/api/v1/avatars/me").status_code == 204
        assert admin_client.get("/api/v1/avatars/me").get_json()["image"] is None

    def test_non_admin_cannot_set(self, reader_client, store):
        assert reader_client.put("/api/v1/avatars/me", json={"image_data": PNG}).status_code == 403
        assert reader_client.put("/api/v1/avatars/admin", json={"image_data": PNG}).status_code == 403
        assert reader_client.delete("/api/v1/avatars/me").status_code == 403
        assert not store.exists()

    @pytest.mark.parametrize("image", [
        None, "", "https://x/y.png", "data:image/gif;base64,R0lGOD", "data:image/png;base64,***",
        "data:image/png;base64," + base64.b64encode(b"x" * 600000).decode(),
    ])
    def test_rejects_bad_images(self, admin_client, store, image):
        resp = admin_client.put("/api/v1/avatars/me", json={"image_data": image})
        assert resp.status_code == 400
        assert resp.get_json()["error"]["code"] == "invalid_image"

    def test_unknown_user(self, admin_client, store):
        assert admin_client.put("/api/v1/avatars/nobody", json={"image_data": PNG}).status_code == 404

    def test_requires_login(self, client, store):
        assert client.get("/api/v1/avatars").status_code == 401
        assert client.put("/api/v1/avatars/me", json={"image_data": PNG}).status_code == 401

    def test_stored_in_the_config_folder(self, monkeypatch, tmp_path):
        """The same file the classic pages use, also outside Docker."""
        from cps.api import avatars
        monkeypatch.setenv("CWA_CONFIG_DIR", str(tmp_path))
        assert avatars._profiles_path() == str(tmp_path / "user_profiles.json")
