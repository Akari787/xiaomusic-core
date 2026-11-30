"""The internally generated plugin delivery URL keeps its original auth boundary."""

import base64
import importlib
import json
from types import SimpleNamespace

import bcrypt
from fastapi import FastAPI
from fastapi.testclient import TestClient

from xiaomusic.api.routers import register_routers


def test_plugin_delivery_address_registered_with_original_basic_auth(monkeypatch):
    dependencies = importlib.import_module("xiaomusic.api.dependencies")
    delivery = importlib.import_module("xiaomusic.api.routers.delivery")
    password = "delivery-test-password"
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    monkeypatch.setattr(dependencies, "config", SimpleNamespace(disable_httpauth=False, httpauth_username="admin"))
    monkeypatch.setattr(dependencies, "get_auth_settings", lambda: SimpleNamespace(HTTP_AUTH_HASH=hashed))

    async def resolve(item):
        assert item == {"id": "song"}
        return {"url": "https://media.example.test/song.mp3"}

    monkeypatch.setattr(delivery, "log", SimpleNamespace(info=lambda *args: None, error=lambda *args: None))
    monkeypatch.setattr(delivery, "xiaomusic", SimpleNamespace(
        online_music_service=SimpleNamespace(get_media_source_url=resolve),
        default_url=lambda: "https://media.example.test/default.mp3",
    ))
    app = FastAPI()
    register_routers(app)
    client = TestClient(app)
    url = "/api/proxy/plugin-url"
    data = base64.b64encode(json.dumps({"id": "song"}).encode()).decode()
    assert client.get(url, params={"data": data}, follow_redirects=False).status_code == 401
    credentials = base64.b64encode(f"admin:{password}".encode()).decode()
    response = client.get(url, params={"data": data}, headers={"Authorization": f"Basic {credentials}"}, follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "https://media.example.test/song.mp3"
    assert client.get(url).status_code == 401
    assert client.get("/api/proxy/real-url", params={"url": "https://example.test"}).status_code == 404
