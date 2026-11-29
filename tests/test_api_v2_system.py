"""API v2 slice 1b: library, sources, system, auth and diagnostics.

The routes reuse the legacy handlers; these tests pin the v2 contract on
top of them (one envelope, path parameters, merged endpoints).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.testclient import TestClient

from xiaomusic.api.routers import v2_system
from xiaomusic.api.routers.v1_shared import _api_ok


class Config:
    __dataclass_fields__ = {
        "mi_did": None,
        "volume": None,
        "port": None,
        "httpauth_password": None,
    }

    @staticmethod
    def is_http_server_config(key):
        return key in {"port", "httpauth_password"}


@pytest.fixture
def env(monkeypatch):
    calls: list[tuple] = []
    library = SimpleNamespace(
        all_music={"A": "/m/a.mp3", "Lemon": "/m/lemon.mp3"},
        get_legacy_name_for_entity=lambda eid: {"jellyfin:lemon": "Lemon"}.get(eid, ""),
        play_list_add_music=lambda name, items: calls.append(("fav+", name, items)),
        play_list_del_music=lambda name, items: calls.append(("fav-", name, items)),
    )

    async def saveconfig(settings):
        calls.append(("save", settings))

    async def gen_music_list():
        calls.append(("refresh",))

    xm = SimpleNamespace(
        music_library=library,
        getconfig=lambda: Config(),
        saveconfig=saveconfig,
        gen_music_list=gen_music_list,
        did_exist=lambda did: did == "did-1",
        config=SimpleNamespace(),
    )
    monkeypatch.setattr(v2_system, "_get_xiaomusic", lambda: xm)

    async def playlists(request_id=None):
        return _api_ok(
            {
                "playlists": {
                    "L": [
                        {"id": "i1", "entity_id": "jellyfin:lemon", "title": "Lemon"},
                        {"id": "i2", "entity_id": "", "title": "A"},
                    ]
                }
            },
            request_id="r",
        )

    monkeypatch.setattr(v2_system.v1, "api_v1_library_playlists", playlists)
    app = FastAPI()
    app.include_router(v2_system.router)
    with TestClient(app) as client:
        yield client, calls, xm


def test_normalize_maps_every_legacy_shape():
    norm = v2_system._normalize
    envelope = _api_ok({"x": 1}, request_id="r")
    assert norm(envelope, "rid", "op") is envelope
    assert norm(
        {"success": True, "qrcode_url": "u", "message": None}, "rid", "op"
    ) == _api_ok({"qrcode_url": "u"}, request_id="rid")
    failed = norm({"success": False, "error": "boom"}, "rid", "auth")
    assert isinstance(failed, JSONResponse) and failed.status_code == 200
    assert b'"boom"' in failed.body and b"E_AUTH_FAILED" in failed.body
    http = norm(JSONResponse(status_code=503, content={"detail": "x"}), "rid", "op")
    assert http.status_code == 503 and b"50001" in http.body
    file = FileResponse(__file__)
    assert norm(file, "rid", "op") is file


def test_playlist_detail_and_missing_playlist(env):
    client, _, _ = env
    out = client.get("/api/v2/library/playlists/L").json()
    assert out["data"] == {
        "name": "L",
        "tracks": [
            {"id": "jellyfin:lemon", "title": "Lemon"},
            {"id": "i2", "title": "A"},
        ],
    }
    missing = client.get("/api/v2/library/playlists/nope")
    assert missing.status_code == 404
    assert missing.json()["code"] == 40401


def test_track_info_accepts_entity_ids_with_slashes(env, monkeypatch):
    client, _, _ = env
    seen = []

    async def info(name="", entity_id="", request_id=None):
        seen.append((name, entity_id))
        return _api_ok({"name": name or "x"}, request_id="r")

    monkeypatch.setattr(v2_system.v1, "api_v1_library_music_info", info)
    client.get("/api/v2/library/tracks/local:/app/music/a b.mp3")
    client.get("/api/v2/library/tracks/Lemon")
    assert seen == [("", "local:/app/music/a b.mp3"), ("Lemon", "")]


def test_favorites_by_track_id_without_a_device(env):
    client, calls, _ = env
    assert (
        client.put("/api/v2/library/favorites/jellyfin:lemon").json()["data"][
            "favorite"
        ]
        is True
    )
    assert (
        client.delete("/api/v2/library/favorites/A").json()["data"]["favorite"] is False
    )
    assert calls == [("fav+", "收藏", ["Lemon"]), ("fav-", "收藏", ["A"])]
    missing = client.put("/api/v2/library/favorites/jellyfin:absent")
    assert missing.status_code == 404
    assert len(calls) == 2  # nothing added for an unknown id


def test_library_refresh(env):
    client, calls, _ = env
    assert client.post("/api/v2/library/refresh").json()["data"] == {"refreshed": True}
    assert calls == [("refresh",)]


def test_search_ids_are_play_targets(env, monkeypatch):
    client, _, _ = env

    async def online(keyword, plugin, page, limit, request_id=None):
        assert (keyword, plugin, page, limit) == ("lemon", "all", 1, 20)
        return _api_ok(
            {
                "items": [
                    {
                        "title": "Lemon",
                        "artist": "米津",
                        "play_reference": {"query": "tok1"},
                    },
                    {"title": "No ref", "artist": ""},
                ],
                "total": 2,
            },
            request_id="r",
        )

    monkeypatch.setattr(v2_system.v1, "api_v1_search_online", online)
    data = client.get("/api/v2/search", params={"q": "lemon"}).json()["data"]
    assert data["items"][0] == {
        "id": "online:tok1",
        "title": "Lemon",
        "artist": "米津",
        "source": "online",
    }
    assert data["items"][1]["id"] is None
    assert data["total"] == 2


def test_search_lists_library_tracks_first(env, monkeypatch):
    client, _, xm = env
    xm.music_library.music_entities = {
        "jellyfin:lemon": {
            "canonical_name": "米津玄師 - Lemon",
            "source": "jellyfin",
            "media_type": "music",
            "extra": {"artist": "米津玄師"},
        },
        "local:/m/a.mp3": {
            "canonical_name": "A",
            "source": "local",
            "media_type": "music",
        },
        "radio:x": {"canonical_name": "Lemon FM", "media_type": "radio"},
    }

    async def no_plugins(keyword, plugin, page, limit, request_id=None):
        return {"code": 10000, "message": "no plugin", "data": {}, "request_id": "r"}

    monkeypatch.setattr(v2_system.v1, "api_v1_search_online", no_plugins)
    body = client.get("/api/v2/search", params={"q": "LEMON 米津"}).json()
    assert body["code"] == 0
    assert body["data"]["items"] == [
        {
            "id": "jellyfin:lemon",
            "title": "米津玄師 - Lemon",
            "artist": "米津玄師",
            "source": "jellyfin",
        }
    ]
    # Without library hits the online failure is reported as before.
    assert client.get("/api/v2/search", params={"q": "zzz"}).json()["code"] == 10000
    assert client.get("/api/v2/search", params={"q": " "}).status_code == 400


def test_sources_toggle_and_validation(env, monkeypatch):
    client, _, _ = env
    monkeypatch.setattr(
        v2_system, "sources_enable_svc", lambda name: {"name": name, "enabled": True}
    )
    monkeypatch.setattr(
        v2_system, "sources_disable_svc", lambda name: {"name": name, "enabled": False}
    )
    assert (
        client.put("/api/v2/sources/js1", json={"enabled": True}).json()["data"][
            "enabled"
        ]
        is True
    )
    assert (
        client.put("/api/v2/sources/js1", json={"enabled": False}).json()["data"][
            "enabled"
        ]
        is False
    )
    bad = client.put("/api/v2/sources/js1", json={"on": 1})
    assert bad.status_code == 422


def test_settings_patch_changes_only_sent_keys(env, monkeypatch):
    client, calls, _ = env
    resets = []
    import xiaomusic.api.dependencies as deps

    monkeypatch.setattr(
        deps, "reset_http_server", lambda app: resets.append(app), raising=False
    )
    out = client.patch(
        "/api/v2/system/settings",
        json={
            "volume": 30,
            "device_ids": ["d1", " d2 "],
            "httpauth_password": "******",
            "jellyfin_password": "x",
        },
    )
    assert out.json()["data"] == {"updated": ["mi_did", "volume"], "ignored": []}
    assert calls == [("save", {"volume": 30, "mi_did": "d1,d2"})]
    assert resets == []  # no HTTP server key changed
    client.patch("/api/v2/system/settings", json={"port": 58091})
    assert len(resets) == 1


@pytest.mark.parametrize("body", [{}, {"nope": 1}, {"device_ids": "d1"}, [1]])
def test_settings_patch_rejects_bad_bodies(env, body):
    client, calls, _ = env
    out = client.patch("/api/v2/system/settings", json=body)
    assert out.status_code == 400
    assert calls == []


def test_diagnostics_merges_auth_debug_and_probes_only_on_request(env, monkeypatch):
    client, _, _ = env
    probes = []

    async def diagnostics():
        return {"overall": "ok"}

    class Facade:
        async def probe(self, did):
            probes.append(did)
            return {"status": "ok", "reachable": True, "request_id": "x"}

    monkeypatch.setattr(v2_system.system, "diagnostics", diagnostics)
    monkeypatch.setattr(v2_system, "diag_query_svc", lambda key: {"key": key})
    monkeypatch.setattr(v2_system, "_get_facade", lambda: Facade())
    data = client.get("/api/v2/diagnostics").json()["data"]
    assert data["overall"] == "ok"
    assert set(data["auth_debug"]) == set(v2_system._DIAG_METHOD_MAP)
    assert "probe" not in data and probes == []
    data = client.get("/api/v2/diagnostics", params={"device_id": "did-1"}).json()[
        "data"
    ]
    assert data["probe"] == {"status": "ok", "reachable": True}
    assert (
        client.get("/api/v2/diagnostics", params={"device_id": "zz"}).status_code == 404
    )


def test_diagnostics_log_missing_file_is_404(env, monkeypatch):
    client, _, _ = env
    monkeypatch.setattr(
        v2_system.system, "downloadlog", lambda: {"message": "File not found."}
    )
    assert client.get("/api/v2/diagnostics/log").status_code == 404


def test_auth_merges_both_status_payloads(env, monkeypatch):
    client, _, _ = env

    async def v1_status():
        return {"status": "ok", "auth_mode": "short_session"}

    async def webui_status():
        return {"runtime_auth_ready": True, "status": "logged_in"}

    monkeypatch.setattr(v2_system, "auth_status_v1_svc", v1_status)
    monkeypatch.setattr(v2_system.system, "_build_auth_status_payload", webui_status)
    data = client.get("/api/v2/auth").json()["data"]
    assert data == {
        "status": "logged_in",
        "auth_mode": "short_session",
        "runtime_auth_ready": True,
    }


def test_legacy_http_errors_keep_their_status(env, monkeypatch):
    client, _, _ = env

    async def sync():
        raise HTTPException(status_code=400, detail="sync failed")

    monkeypatch.setattr(v2_system.system, "jellyfin_sync", sync)
    out = client.post("/api/v2/jellyfin/sync")
    assert out.status_code == 400
    assert out.json()["message"] == "sync failed"
    assert out.json()["code"] == 40001


def test_settings_patch_ignores_read_only_form_fields(env):
    client, calls, _ = env
    out = client.patch(
        "/api/v2/system/settings", json={"volume": 5, "token_available": True}
    )
    assert out.json()["data"] == {"updated": ["volume"], "ignored": ["token_available"]}
    assert calls == [("save", {"volume": 5})]


def test_playlist_rows_use_track_ids(env):
    client, _, _ = env
    rows = client.get("/api/v2/library/playlists").json()["data"]["playlists"]["L"]
    assert rows == [
        {"id": "jellyfin:lemon", "title": "Lemon"},
        {"id": "i2", "title": "A"},
    ]
