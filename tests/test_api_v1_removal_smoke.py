"""Production router assembly keeps pages and speaker delivery while removing v1."""

import importlib
from types import SimpleNamespace

from fastapi.testclient import TestClient

from xiaomusic.api.app import app
from xiaomusic.api.dependencies import verification
from xiaomusic.api.routers import register_routers


def test_full_app_routes_and_v1_removed(monkeypatch, tmp_path):
    file = importlib.import_module("xiaomusic.api.routers.file")
    monkeypatch.setattr(file, "config", SimpleNamespace(
        music_path=str(tmp_path), remove_id3tag=False, convert_to_mp3=False,
    ))
    app.dependency_overrides[verification] = lambda: True
    register_routers(app)
    with TestClient(app) as client:
        assert client.get("/", follow_redirects=False).status_code in {302, 401}
        assert client.get("/api/v2/devices").status_code != 404
        assert client.get("/music/missing.mp3").status_code in {404, 503}
        assert client.get("/stream/v1/unknown/0/0/local/eA?sig=bad").status_code in {404, 503}
        assert client.post("/api/v1/play", json={}).status_code == 404
    paths = set(app.openapi()["paths"])
    assert "/api/v2/devices" in paths
    assert "/api/v1/play" not in paths
    app.dependency_overrides.pop(verification, None)
