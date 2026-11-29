"""v2 HTTP playback against the real coordinator, arbiter and fake speaker."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from xiaomusic.api.routers import v2
from xiaomusic.playback.facade import PlaybackFacade
from xiaomusic.playback.runtime_state import PlaybackPhase
from xiaomusic.xiaomusic import XiaoMusic

from .speaker_harness import build_rig


async def _v2_rig(monkeypatch, tmp_path):
    rig = build_rig(
        monkeypatch,
        tmp_path,
        playlists={"L": ["a", "b", "c", "d", "e"]},
        queue=True,
    )
    xm = rig.player.xiaomusic
    xm.device_manager.devices = {rig.player.did: rig.player}
    xm.did_exist = lambda did: did in xm.device_manager.devices
    xm.online_music_service = SimpleNamespace()
    xm.config.jellyfin_base_url = "http://jf.test"
    xm.get_offset_duration = lambda did: rig.player.get_offset_duration()
    xm.get_cur_play_list = lambda did: rig.player.device.cur_playlist
    xm.play_url = lambda **kwargs: XiaoMusic.play_url(xm, **kwargs)
    xm.stop = lambda **kwargs: XiaoMusic.stop(xm, **kwargs)
    facade = PlaybackFacade(xm, link_preparer=lambda: None)
    monkeypatch.setattr(v2, "_get_xiaomusic", lambda: xm)
    monkeypatch.setattr(v2, "_get_facade", lambda: facade)
    app = FastAPI()
    app.include_router(v2.router)
    return rig, app


@pytest.mark.asyncio
async def test_v2_playlist_track_dispatches_queue_and_follows(monkeypatch, tmp_path):
    rig, app = await _v2_rig(monkeypatch, tmp_path)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as api:
            out = await api.post(
                "/api/v2/devices/did-1/play",
                json={"target": "jellyfin:b", "playlist": "L"},
            )
            assert out.status_code == 200
            assert out.json()["data"]["mode"] == "queue"
            assert out.json()["data"]["source"] == "jellyfin"
            assert await rig.wait_until(
                lambda: rig.speaker.heard()[:2] == ["b", "c"], player_seconds=90
            )
            assert await rig.wait_until(
                lambda: (
                    rig.state().confirmed_track is not None
                    and rig.state().confirmed_track.display_name == "c"
                ),
                player_seconds=5,
            )
            state = (await api.get("/api/v2/devices/did-1/state")).json()["data"]
            assert state["state"] == "playing"
            assert state["track"]["title"] == "c"
            assert state["playlist"] == {"name": "L", "index": 2, "length": 5}
            assert state["up_next"][0]["title"] == "d"
            assert rig.speaker.queues()[0] == ["b", "c", "d", "e", "a"]
    finally:
        await rig.close()


@pytest.mark.asyncio
async def test_v2_standalone_link_does_not_resume_old_playlist(monkeypatch, tmp_path):
    rig, app = await _v2_rig(monkeypatch, tmp_path)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as api:
            await api.post(
                "/api/v2/devices/did-1/play",
                json={"target": "jellyfin:a", "playlist": "L"},
            )
            await rig.settle(5)
            out = await api.post(
                "/api/v2/devices/did-1/play",
                json={"target": "http://jf.test/Audio/d/stream.mp3?api_key=t"},
            )
            assert out.status_code == 200 and out.json()["data"]["mode"] == "single"
            await rig.settle(45)
            state = (await api.get("/api/v2/devices/did-1/state")).json()["data"]
            assert state["playlist"] is None
            assert state["up_next"] == []
            assert rig.speaker.played()[-1] == "d"
            assert rig.speaker.queues() == [["a", "b", "c", "d", "e"]]
    finally:
        await rig.close()


@pytest.mark.asyncio
async def test_v2_dry_run_resolves_without_speaker_command(monkeypatch, tmp_path):
    rig, app = await _v2_rig(monkeypatch, tmp_path)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as api:
            out = await api.post(
                "/api/v2/devices/did-1/play",
                json={"target": "jellyfin:a", "playlist": "L", "dry_run": True},
            )
            assert out.status_code == 200
            assert out.json()["data"]["accepted"] is False
            assert out.json()["data"]["source"] == "jellyfin"
            assert rig.speaker.timeline() == []
    finally:
        await rig.close()


@pytest.mark.asyncio
async def test_v2_stop_wins_over_queue(monkeypatch, tmp_path):
    rig, app = await _v2_rig(monkeypatch, tmp_path)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as api:
            await api.post(
                "/api/v2/devices/did-1/play",
                json={"target": "jellyfin:a", "playlist": "L"},
            )
            await rig.settle(5)
            result = await api.post("/api/v2/devices/did-1/stop")
            assert result.status_code == 200 and result.json()["code"] == 0
            await rig.settle(40)
            assert rig.state().phase == PlaybackPhase.STOPPED
            assert (await api.get("/api/v2/devices/did-1/state")).json()["data"][
                "state"
            ] == "stopped"
            assert rig.speaker.heard() == ["a"]
    finally:
        await rig.close()
