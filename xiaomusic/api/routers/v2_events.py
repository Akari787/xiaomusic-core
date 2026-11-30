"""Per-device player event channel shared by v2 SSE subscribers."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from xiaomusic.api.routers.v1_shared import _get_facade

SERVER_INSTANCE_ID = uuid4().hex
SSE_HEARTBEAT = b": heartbeat\n\n"
_PLAY_MODE_HANDLERS = {
    "one": "set_play_type_one", "all": "set_play_type_all",
    "random": "set_play_type_rnd", "single": "set_play_type_sin",
    "sequence": "set_play_type_seq",
}


def _public_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {**snapshot, "server_instance_id": SERVER_INSTANCE_ID}


@dataclass(eq=False)
class _PlayerStreamSubscriber:
    queue: asyncio.Queue[dict[str, Any]] = field(default_factory=lambda: asyncio.Queue(maxsize=1))
    initializing: bool = True
    initial_ready: asyncio.Event = field(default_factory=asyncio.Event)
    initial_snapshot: dict[str, Any] | None = None
    initial_error: Exception | None = None


@dataclass
class _PlayerStreamChannel:
    device_id: str
    event_bus: Any
    subscribers: set[_PlayerStreamSubscriber] = field(default_factory=set)
    initial_ready: asyncio.Event = field(default_factory=asyncio.Event)
    initial_snapshot: dict[str, Any] | None = None
    initial_error: Exception | None = None
    latest_snapshot: dict[str, Any] | None = None
    build_task: asyncio.Task | None = None
    dirty: bool = False
    refresh_waiters: set[_PlayerStreamSubscriber] = field(default_factory=set)
    closed: bool = False
    cleanup_started: bool = False
    listener: Any = None

    def start(self) -> None:
        if self.closed or self.build_task is not None:
            return
        self.build_task = asyncio.create_task(self._build_loop())
        self.build_task.add_done_callback(self._consume_build_task)

    @staticmethod
    def _consume_build_task(task: asyncio.Task) -> None:
        try:
            task.exception()
        except (asyncio.CancelledError, Exception):
            pass

    def mark_dirty(self) -> None:
        if self.closed:
            return
        self.dirty = True
        self.start()

    def _set_initial_error(self, error: Exception) -> None:
        self.initial_error = error
        self.initial_ready.set()
        for subscriber in tuple(self.subscribers):
            if subscriber.initializing:
                subscriber.initial_error = error
                subscriber.initial_ready.set()

    def _set_initial_snapshot(self, snapshot: dict[str, Any]) -> None:
        self.initial_snapshot = snapshot
        self.latest_snapshot = snapshot
        self.initial_ready.set()
        for subscriber in tuple(self.subscribers):
            if subscriber.initializing:
                subscriber.initial_snapshot = snapshot
                subscriber.initial_ready.set()

    async def _build_loop(self) -> None:
        try:
            while self.subscribers and not self.closed:
                self.dirty = False
                refresh_waiters = set(self.refresh_waiters)
                try:
                    snapshot = _public_snapshot(await _get_facade().build_player_state_snapshot(self.device_id))
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if self.dirty:
                        continue
                    if self.initial_snapshot is None:
                        self._set_initial_error(exc)
                    else:
                        for subscriber in refresh_waiters:
                            if subscriber in self.subscribers and subscriber.initializing:
                                subscriber.initial_error = exc
                                subscriber.initial_ready.set()
                        self.refresh_waiters.difference_update(refresh_waiters)
                    break
                if self.initial_snapshot is None:
                    self._set_initial_snapshot(snapshot)
                    self.refresh_waiters.difference_update(refresh_waiters)
                    if self.dirty:
                        continue
                    break
                snapshot_is_newer = _snapshot_is_newer(snapshot, self.latest_snapshot)
                if snapshot_is_newer:
                    self.latest_snapshot = snapshot
                for subscriber in refresh_waiters:
                    if subscriber in self.subscribers and subscriber.initializing:
                        subscriber.initial_snapshot = snapshot
                        subscriber.initial_ready.set()
                self.refresh_waiters.difference_update(refresh_waiters)
                if snapshot_is_newer:
                    self._fanout(snapshot)
                if self.dirty:
                    continue
                break
            await self._before_task_exit()
        finally:
            if self.build_task is asyncio.current_task():
                self.build_task = None
            if self.dirty and self.subscribers and not self.closed:
                self.start()
            if self.initial_snapshot is not None:
                self.initial_ready.set()

    def _fanout(self, snapshot: dict[str, Any]) -> None:
        for subscriber in tuple(self.subscribers):
            _queue_latest(subscriber.queue, snapshot)

    async def _before_task_exit(self) -> None:
        """Test seam for the final dirty/task-clear handoff."""

    async def initial_for(self, subscriber: _PlayerStreamSubscriber) -> dict[str, Any]:
        await subscriber.initial_ready.wait()
        if subscriber.initial_error is not None:
            raise subscriber.initial_error
        selected = subscriber.initial_snapshot or self.initial_snapshot
        if self.latest_snapshot is not None and (selected is None or _snapshot_is_newer(self.latest_snapshot, selected)):
            selected = self.latest_snapshot
        while True:
            try:
                queued = subscriber.queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if _snapshot_is_newer(queued, selected):
                selected = queued
        subscriber.initializing = False
        return selected or _public_snapshot({"device_id": self.device_id, "revision": 0})

    def add(self, subscriber: _PlayerStreamSubscriber) -> None:
        self.subscribers.add(subscriber)
        if self.initial_snapshot is None:
            self.start()
            return
        self.refresh_waiters.add(subscriber)
        self.dirty = True
        self.start()

    def remove(self, subscriber: _PlayerStreamSubscriber) -> None:
        self.subscribers.discard(subscriber)
        self.refresh_waiters.discard(subscriber)

    async def close(self) -> None:
        if self.cleanup_started:
            return
        self.cleanup_started = True
        self.closed = True
        if self.listener is not None:
            try:
                self.event_bus.unsubscribe("player_state_changed", self.listener)
            except Exception:
                pass
            self.listener = None
        if self.build_task is not None:
            self.build_task.cancel()
            try:
                await self.build_task
            except asyncio.CancelledError:
                pass
            self.build_task = None


_player_stream_channels: dict[str, _PlayerStreamChannel] = {}
_player_stream_sub_lock = asyncio.Lock()


def _snapshot_revision(snapshot: dict[str, Any] | None) -> tuple[str, int]:
    if not snapshot:
        return "", -1
    return str(snapshot.get("server_instance_id", "")), int(snapshot.get("revision", 0))


def _snapshot_is_newer(snapshot: dict[str, Any], previous: dict[str, Any] | None) -> bool:
    current_epoch, current_revision = _snapshot_revision(snapshot)
    previous_epoch, previous_revision = _snapshot_revision(previous)
    return current_epoch != previous_epoch or current_revision > previous_revision


def _queue_latest(queue: asyncio.Queue[dict[str, Any]], snapshot: dict[str, Any]) -> None:
    try:
        queue.put_nowait(snapshot)
    except asyncio.QueueFull:
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
        try:
            queue.put_nowait(snapshot)
        except asyncio.QueueFull:
            pass


def _create_player_stream_channel(device_id: str, event_bus: Any) -> _PlayerStreamChannel:
    channel = _PlayerStreamChannel(device_id=device_id, event_bus=event_bus)
    _player_stream_channels[device_id] = channel
    if event_bus is not None:
        from xiaomusic.events import PLAYER_STATE_CHANGED

        def listener(**kwargs: Any) -> None:
            if kwargs.get("device_id") == device_id:
                channel.mark_dirty()

        channel.listener = listener
        try:
            event_bus.subscribe(PLAYER_STATE_CHANGED, listener)
        except Exception:
            channel.listener = None
    return channel


async def _register_player_stream_subscriber(device_id: str, event_bus: Any) -> tuple[_PlayerStreamChannel, _PlayerStreamSubscriber]:
    async with _player_stream_sub_lock:
        channel = _player_stream_channels.get(device_id)
        if channel is None or channel.closed:
            channel = _create_player_stream_channel(device_id, event_bus)
        subscriber = _PlayerStreamSubscriber()
        channel.add(subscriber)
        return channel, subscriber


async def _release_player_stream_subscriber(device_id: str, channel: _PlayerStreamChannel, subscriber: _PlayerStreamSubscriber) -> None:
    should_close = False
    async with _player_stream_sub_lock:
        channel.remove(subscriber)
        if not channel.subscribers:
            channel.closed = True
            if _player_stream_channels.get(device_id) is channel:
                _player_stream_channels.pop(device_id, None)
            should_close = True
    if should_close:
        await channel.close()
