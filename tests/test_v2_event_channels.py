"""v2 SSE channel concurrency and teardown, independent of the removed v1 endpoint."""

import asyncio

import pytest

from xiaomusic.api.routers import v2_events


class Bus:
    def __init__(self):
        self.listeners = []

    def subscribe(self, kind, callback):
        self.listeners.append((kind, callback))

    def unsubscribe(self, kind, callback):
        self.listeners.remove((kind, callback))

    def publish(self, did):
        for _, callback in tuple(self.listeners):
            callback(device_id=did)


@pytest.mark.asyncio
async def test_v2_sse_shares_one_build_and_listener_and_cleans_up(monkeypatch):
    bus = Bus()
    calls = 0

    class Facade:
        async def build_player_state_snapshot(self, did):
            nonlocal calls
            calls += 1
            return {"device_id": did, "revision": calls}

    monkeypatch.setattr(v2_events, "_get_facade", lambda: Facade())
    channel, one = await v2_events._register_player_stream_subscriber("d", bus)
    two_channel, two = await v2_events._register_player_stream_subscriber("d", bus)
    assert channel is two_channel
    initial = await asyncio.wait_for(channel.initial_for(one), 1)
    assert initial["revision"] >= 1
    await asyncio.wait_for(channel.initial_for(two), 1)
    assert len(bus.listeners) == 1
    bus.publish("d")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert calls >= 2
    await v2_events._release_player_stream_subscriber("d", channel, one)
    assert "d" in v2_events._player_stream_channels
    await v2_events._release_player_stream_subscriber("d", channel, two)
    assert not bus.listeners
    assert "d" not in v2_events._player_stream_channels


@pytest.mark.asyncio
async def test_v2_sse_latest_wins_and_new_epoch_resets_revision():
    queue = asyncio.Queue(maxsize=1)
    v2_events._queue_latest(queue, {"revision": 1})
    v2_events._queue_latest(queue, {"revision": 2})
    assert (await queue.get())["revision"] == 2
    assert v2_events._snapshot_is_newer(
        {"server_instance_id": "new", "revision": 1},
        {"server_instance_id": "old", "revision": 99},
    )
