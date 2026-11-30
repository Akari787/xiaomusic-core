"""v2 state projection and SSE: player events plus config changes."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from xiaomusic.api.routers import v2
from xiaomusic.api.routers import v2_events as v1
from xiaomusic.events import DEVICE_CONFIG_CHANGED, PLAYER_STATE_CHANGED, EventBus
from xiaomusic.playback.runtime_state import (
    FailureState,
    PlaybackPhase,
    PlaybackRuntimeState,
)
from xiaomusic.speaker_queue import DispatchedQueue


def _snapshot(revision=5):
    return {
        "device_id": "did-1",
        "revision": revision,
        "play_session_id": "sess_7",
        "transport_state": "playing",
        "track": {
            "id": "item-c",
            "entity_id": "jellyfin:c",
            "title": "C",
            "source": "jellyfin",
        },
        "context": {"name": "L", "current_index": 2},
        "position_ms": 1200,
        "duration_ms": 9000,
        "volume": 30,
        "snapshot_at_ms": 100,
    }


def _environment():
    bus = EventBus()
    names = {2: "C", 3: "D", 4: "E", 0: "A", 1: "B"}
    queue = DispatchedQueue.dispatched(
        sid=7, names=names, sentinel_next=None, loop_type=1, entries=5
    )
    state = PlaybackRuntimeState(phase=PlaybackPhase.PLAYING)
    player = SimpleNamespace(
        device=SimpleNamespace(play_type=1),
        _play_session_id=7,
        _queue_dispatch=queue,
        get_runtime_state=lambda: state,
    )
    # The library's membership order may differ from the legacy playback view.
    items = [
        {
            "entity_id": f"jellyfin:{name.lower()}",
            "item_id": f"item-{name.lower()}",
            "legacy_name": name,
        }
        for name in ["E", "D", "C", "B", "A"]
    ]
    library = SimpleNamespace(get_playlist_items=lambda name: items)
    xm = SimpleNamespace(
        event_bus=bus,
        music_library=library,
        device_manager=SimpleNamespace(devices={"did-1": player}),
        did_exist=lambda did: did == "did-1",
    )
    return xm, player


def test_state_is_one_shape_with_dispatched_order(monkeypatch):
    xm, player = _environment()

    class Facade:
        async def build_player_state_snapshot(self, device_id):
            assert device_id == "did-1"
            return _snapshot()

    monkeypatch.setattr(v2, "_get_xiaomusic", lambda: xm)
    monkeypatch.setattr(v2, "_get_facade", lambda: Facade())
    app = FastAPI()
    app.include_router(v2.router)
    with TestClient(app) as client:
        out = client.get("/api/v2/devices/did-1/state")
    assert out.status_code == 200
    state = out.json()["data"]
    assert set(state) == {
        "device_id",
        "revision",
        "session",
        "state",
        "track",
        "playlist",
        "position_ms",
        "duration_ms",
        "volume",
        "play_mode",
        "up_next",
        "error",
        "snapshot_at_ms",
    }
    assert state["track"] == {"id": "jellyfin:c", "title": "C", "source": "jellyfin"}
    assert state["playlist"] == {"name": "L", "index": 2, "length": 5}
    assert state["up_next"] == [
        {"id": f"jellyfin:{name.lower()}", "title": name}
        for name in ["D", "E", "A", "B"]
    ]
    assert state["session"].endswith("sess_7")
    assert state["play_mode"] == "all"
    player.device.play_type = 2
    assert v2._state_projection(_snapshot(), xm)["play_mode"] == "random"


def test_failed_state_reports_runtime_reason():
    xm, player = _environment()
    player.get_runtime_state = lambda: PlaybackRuntimeState(
        phase=PlaybackPhase.FAILED, failure=FailureState(reason="player_play_failed")
    )
    raw = _snapshot()
    raw["transport_state"] = "error"
    assert v2._state_projection(raw, xm)["error"] == "player_play_failed"


class _Request:
    async def is_disconnected(self):
        return False


@pytest.mark.asyncio
async def test_events_reuse_player_channel_and_push_config_changes(monkeypatch):
    xm, player = _environment()
    revision = 5
    current_volume = 30

    class Facade:
        async def build_player_state_snapshot(self, device_id):
            assert device_id == "did-1"
            snapshot = _snapshot(revision)
            snapshot["volume"] = current_volume
            return snapshot

    facade = Facade()
    monkeypatch.setattr(v1, "_get_facade", lambda: facade)
    monkeypatch.setattr(v2, "_get_facade", lambda: facade)
    monkeypatch.setattr(v2, "_get_xiaomusic", lambda: xm)
    v1._player_stream_channels.clear()
    response = await v2.events(_Request(), "did-1")
    iterator = response.body_iterator
    try:
        first = await asyncio.wait_for(anext(iterator), timeout=2)
        assert b'"play_mode": "all"' in first
        assert len(xm.event_bus._subscribers[PLAYER_STATE_CHANGED]) == 1
        assert len(xm.event_bus._subscribers[DEVICE_CONFIG_CHANGED]) == 1

        # Config change leaves the facade revision unchanged, yet v2 emits.
        player.device.play_type = 2
        xm.event_bus.publish(DEVICE_CONFIG_CHANGED)
        config_event = await asyncio.wait_for(anext(iterator), timeout=2)
        assert json.loads(config_event.split(b"data: ", 1)[1])["play_mode"] == "random"

        revision = 6
        current_volume = 42
        xm.event_bus.publish(PLAYER_STATE_CHANGED, device_id="did-1")
        player_event = await asyncio.wait_for(anext(iterator), timeout=2)
        player_state = json.loads(player_event.split(b"data: ", 1)[1])
        assert player_state["revision"] == 6
        assert player_state["volume"] == 42
    finally:
        await iterator.aclose()
    assert not xm.event_bus._subscribers[DEVICE_CONFIG_CHANGED]
    assert not xm.event_bus._subscribers[PLAYER_STATE_CHANGED]
    assert not v1._player_stream_channels


def test_playlist_index_is_library_position_not_dispatch_position():
    """Random mode shuffles the dispatch order (and stop resets it), so the
    public index is the track's place in the playlist as listed."""
    xm, _player = _environment()
    snapshot = _snapshot()
    snapshot["track"] = {"entity_id": "jellyfin:d", "title": "D", "source": "jellyfin"}
    snapshot["context"] = {"name": "L", "current_index": 3}  # dispatch order
    state = v2._state_projection(snapshot, xm)
    assert state["playlist"] == {"name": "L", "index": 1, "length": 5}
    assert [t["title"] for t in state["up_next"]] == ["E", "A", "B"]


def test_playlist_index_falls_back_to_title():
    xm, _player = _environment()
    snapshot = _snapshot()
    snapshot["track"] = {"title": "B", "source": "local_library"}
    assert v2._state_projection(snapshot, xm)["playlist"]["index"] == 3


def test_one_off_link_reports_no_playlist():
    """A single link leaves the device's fallback playlist ("全部") behind;
    the state must not claim the link plays from it."""
    xm, _player = _environment()
    snapshot = _snapshot()
    snapshot["track"] = {
        "id": "https://youtu.be/x",
        "title": "x",
        "source": "site_media",
    }
    snapshot["context"] = {"name": "全部", "current_index": -1}
    assert v2._state_projection(snapshot, xm)["playlist"] is None
    # With nothing playing the selected playlist is still reported.
    snapshot["track"] = None
    assert v2._state_projection(snapshot, xm)["playlist"]["name"] == "全部"
