"""API v2 device/playback route contract through FastAPI TestClient."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from xiaomusic.api.models.v2 import SleepTimerRequest
from xiaomusic.api.routers import v2
from xiaomusic.device_player import XiaoMusicDevice
from xiaomusic.playback.task_registry import (
    PlaybackTaskRegistry,
    TaskGeneration,
    TaskKind,
)


@pytest.fixture
def client(monkeypatch):
    calls = []
    player = SimpleNamespace(
        device=SimpleNamespace(play_type=1, playlist2music={"L": "B"})
    )
    library = SimpleNamespace(
        music_entities={
            "jellyfin:a": {
                "entity_id": "jellyfin:a",
                "source": "jellyfin",
                "canonical_name": "A",
                "origin_url": "https://jf.test/Audio/a/stream.mp3",
            },
            "jellyfin:b": {
                "entity_id": "jellyfin:b",
                "source": "jellyfin",
                "canonical_name": "B",
                "origin_url": "https://jf.test/Audio/b/stream.mp3",
            },
        },
        music_list={"L": ["A", "B"]},
        get_playlist_items=lambda name: [
            {"entity_id": "jellyfin:a", "legacy_name": "A", "item_id": "item-a"},
            *(
                [{"entity_id": "jellyfin:b", "legacy_name": "B", "item_id": "item-b"}]
                if name == "L"
                else []
            ),
        ],
        find_real_music_name=lambda name, n: [name] if name in {"A", "B"} else [],
        legacy_name_to_entity={"A": "jellyfin:a", "B": "jellyfin:b"},
    )

    class XM:
        music_library = library
        device_manager = SimpleNamespace(devices={"did-1": player})

        @staticmethod
        def did_exist(did):
            return did == "did-1"

        async def set_play_type_rnd(self, **kwargs):
            calls.append(("mode", kwargs))

        async def stop_after_minute(self, **kwargs):
            calls.append(("timer", kwargs))

        def cancel_stop_timer(self, **kwargs):
            calls.append(("cancel_timer", kwargs))
            return True

    class Facade:
        async def play_target(self, did, route, *, request_id=None):
            calls.append(("play", did, route))
            return {
                "accepted": True,
                "source": "jellyfin",
                "mode": route.mode,
                "track": {"id": route.entity_id, "title": route.title},
                "playlist": {"name": route.playlist} if route.playlist else None,
            }

        async def resolve_target(self, route, *, request_id=None):
            calls.append(("resolve", route))
            return {
                "accepted": False,
                "source": "jellyfin",
                "mode": route.mode,
                "track": {"id": route.entity_id, "title": route.title},
                "playlist": {"name": route.playlist} if route.playlist else None,
            }

        async def stop(self, did, request_id=None):
            calls.append(("stop", did))
            return {"device_id": did, "status": "accepted", "request_id": request_id}

        async def next(self, did, request_id=None):
            calls.append(("next", did))
            return {"device_id": did, "status": "ok", "request_id": request_id}

        async def previous(self, did, request_id=None):
            calls.append(("previous", did))
            return {"device_id": did, "status": "ok", "request_id": request_id}

        async def set_volume(self, did, value, request_id=None):
            calls.append(("volume", did, value))
            return {"device_id": did, "status": "ok", "request_id": request_id}

    xm = XM()
    monkeypatch.setattr(v2, "_get_xiaomusic", lambda: xm)
    monkeypatch.setattr(v2, "_get_facade", lambda: Facade())
    monkeypatch.setattr(
        v2, "configured_device_snapshot", lambda x: [{"device_id": "did-1"}]
    )
    app = FastAPI()
    app.include_router(v2.router)
    with TestClient(app) as test_client:
        yield test_client, calls


def test_play_queue_and_dry_run_are_separate(client):
    api, calls = client
    played = api.post(
        "/api/v2/devices/did-1/play", json={"target": "jellyfin:a", "playlist": "L"}
    )
    assert played.status_code == 200
    assert played.json()["data"]["mode"] == "queue"
    assert calls[0][0] == "play" and calls[0][2].query == "A"
    resolved = api.post(
        "/api/v2/devices/did-1/play", json={"playlist": "L", "dry_run": True}
    )
    assert resolved.json()["data"]["accepted"] is False
    assert calls[1][0] == "resolve" and calls[1][1].query == "B"


@pytest.mark.parametrize(
    "payload,status",
    [
        ({}, 400),
        ({"playlist": "missing"}, 404),
        ({"target": "missing"}, 404),
        ({"target": "jellyfin:a", "playlist": "wrong"}, 404),
        ({"target": "jellyfin:absent"}, 404),
        (
            {
                "target": "jellyfin:a",
                "playlist": "L",
                "dry_run": "not-bool",
                "unexpected": 1,
            },
            422,
        ),
    ],
)
def test_play_rejects_invalid_targets(client, payload, status):
    api, calls = client
    out = api.post("/api/v2/devices/did-1/play", json=payload)
    assert out.status_code == status
    if status != 422:
        assert out.json()["code"] != 0
    assert calls == []


def test_play_rejects_track_outside_playlist(client):
    api, calls = client
    # The target exists but is not in the selected playlist.
    library = v2._get_xiaomusic().music_library
    library.music_list["other"] = ["A"]
    out = api.post(
        "/api/v2/devices/did-1/play", json={"target": "jellyfin:b", "playlist": "other"}
    )
    assert out.status_code == 400
    assert calls == []


@pytest.mark.parametrize(
    "path,method,body,called",
    [
        ("stop", "post", None, "stop"),
        ("next", "post", None, "next"),
        ("previous", "post", None, "previous"),
        ("volume", "put", {"volume": 30}, "volume"),
        ("play-mode", "put", {"mode": "random"}, "mode"),
        ("sleep-timer", "put", {"minutes": 5}, "timer"),
    ],
)
def test_controls_dispatch_existing_methods(client, path, method, body, called):
    api, calls = client
    out = getattr(api, method)(f"/api/v2/devices/did-1/{path}", json=body)
    assert out.status_code == 200 and out.json()["code"] == 0
    assert calls[0][0] == called


@pytest.mark.parametrize(
    "path,method,body",
    [
        ("play", "post", {"target": "jellyfin:a"}),
        ("stop", "post", None),
        ("next", "post", None),
        ("previous", "post", None),
        ("volume", "put", {"volume": 30}),
        ("play-mode", "put", {"mode": "all"}),
        ("sleep-timer", "put", {"minutes": 0}),
        ("state", "get", None),
        ("events", "get", None),
    ],
)
def test_missing_device_is_404(client, path, method, body):
    api, calls = client
    out = getattr(api, method)(
        f"/api/v2/devices/missing/{path}", **({"json": body} if method != "get" else {})
    )
    assert out.status_code == 404
    assert out.json()["data"]["error_code"] == "E_DEVICE_NOT_FOUND"
    assert calls == []


@pytest.mark.parametrize(
    "path,body",
    [
        ("volume", {"volume": -1}),
        ("volume", {"volume": 101}),
        ("play-mode", {"mode": "invalid"}),
        ("sleep-timer", {"minutes": -1}),
    ],
)
def test_controls_validation_failure(client, path, body):
    api, calls = client
    out = api.put(f"/api/v2/devices/did-1/{path}", json=body)
    assert out.status_code == 422
    assert out.json()["data"]["error_code"] == "E_INVALID_REQUEST"
    assert calls == []


def test_zero_sleep_timer_cancels_without_scheduling_stop(client):
    api, calls = client
    out = api.put("/api/v2/devices/did-1/sleep-timer", json={"minutes": 0})
    assert out.status_code == 200
    assert out.json()["data"]["minutes"] == 0
    assert calls == [("cancel_timer", {"did": "did-1"})]  # no stop_after_minute(0)


@pytest.mark.asyncio
async def test_zero_sleep_timer_cancels_owned_task(monkeypatch):
    device = XiaoMusicDevice.__new__(XiaoMusicDevice)
    device._playback_tasks = PlaybackTaskRegistry()
    device._legacy_task_values = {}
    task = device._playback_tasks.start(
        TaskKind.STOP_TIMER, TaskGeneration(), asyncio.Event().wait()
    )
    assert task is not None
    device.log = SimpleNamespace(info=lambda *a, **k: None)
    devices = {"did-1": device}
    xm = SimpleNamespace(
        did_exist=lambda did: did == "did-1",
        device_manager=SimpleNamespace(devices=devices),
        cancel_stop_timer=lambda did: devices[did].cancel_stop_timer(),
    )
    monkeypatch.setattr(v2, "_get_xiaomusic", lambda: xm)
    out = await v2.sleep_timer("did-1", SleepTimerRequest(minutes=0))
    assert out["code"] == 0
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    await device._playback_tasks.close()


def test_devices_v2_uses_configured_snapshot(client):
    api, _ = client
    out = api.get("/api/v2/devices")
    assert out.json()["data"]["devices"] == [{"device_id": "did-1"}]
