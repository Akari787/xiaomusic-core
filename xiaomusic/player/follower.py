"""Follow the speaker through its own queue via StreamGateway fetches (ADR-0007 PlaybackFollower) and confirm starts by fetch.

Mixin of :class:`xiaomusic.device_player.XiaoMusicDevice`; relies on the
attributes it sets up in ``__init__``.
"""

import asyncio
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass
from xiaomusic.events import DEVICE_CONFIG_CHANGED
from xiaomusic.playback.runtime_state import (
    PlaybackPhase,
    TrackReference,
    follow_track,
)
from xiaomusic.playback.task_registry import (
    TaskKind,
)
from xiaomusic.player.constants import (
    START_FETCH_TIMEOUT_SEC,
    TRACK_END_LEAD_SEC,
)
from xiaomusic.speaker_queue import (
    FETCH_ADVANCE,
    FETCH_FOLLOW,
    FETCH_RESTART,
    FETCH_STOP,
    TIMER_NONE,
    DispatchedQueue,
    decide_fetch,
)
from xiaomusic.stream_gateway import SOURCE_SILENCE


class PlaybackFollowerMixin:
    def _expect_start_fetch(self, sid: int, queue_id: str, index: int) -> None:
        """The next dispatch is gateway-served: its start is confirmed by the
        speaker fetching (queue_id, index)."""
        self._start_fetch = {"sid": sid, "queue": str(queue_id), "index": int(index), "fetched": False}

    async def _confirm_when_fetched(self, *, name: str, sid: int, token, on_started) -> None:
        """Run ``on_started`` once the speaker has fetched the dispatched start
        item; report a failed start when it does not within
        START_FETCH_TIMEOUT_SEC. Dispatches the gateway does not serve (radio,
        site relay) have no such signal and count as started at once.
        """
        expected = getattr(self, "_start_fetch", None)
        if not expected or expected["sid"] != sid or expected["fetched"]:
            await on_started()
            return

        def _current() -> bool:
            return sid == self._play_session_id and not self._is_lifecycle_token_stale(token)

        async def _watch() -> None:
            waited = 0.0
            step = 0.25
            while not expected["fetched"]:
                if not _current():
                    return
                if waited >= START_FETCH_TIMEOUT_SEC:
                    self.log.warning(
                        "start_not_fetched did=%s session_id=%s name=%s", self.did, sid, name
                    )
                    await self._handle_play_failure(
                        name=name, sid=sid, reason="start_not_fetched", token=token
                    )
                    return
                await asyncio.sleep(step)
                waited += step
            if _current():
                self.log.info(
                    "start_fetched did=%s session_id=%s name=%s waited_s=%.2f",
                    self.did,
                    sid,
                    name,
                    waited,
                )
                await on_started()

        self._ensure_playback_tasks().start(
            TaskKind.PLAYBACK_CONFIRMATION,
            self._task_generation(token, sid=sid),
            _watch(),
            metadata={"name": name, "sid": sid},
        )

    def on_track_fetched(self, ref) -> None:
        """StreamGateway listener: the speaker fetched a dispatched item."""
        expected = getattr(self, "_start_fetch", None)
        if (
            expected
            and ref.source != SOURCE_SILENCE
            and str(ref.queue) == expected["queue"]
            and int(ref.index) == expected["index"]
        ):
            expected["fetched"] = True
        queue = self._active_queue()
        if queue is not None and queue.superseded:
            self.log.info(
                "queue_fetch_ignored_superseded did=%s queue=%s index=%s source=%s",
                ref.did,
                ref.queue,
                ref.index,
                ref.source,
            )
            return
        if queue is None or str(ref.queue) != str(queue.sid):
            self.log.info(
                "queue_fetch_ignored did=%s queue=%s index=%s cur_sid=%s",
                ref.did,
                ref.queue,
                ref.index,
                self._play_session_id,
            )
            return
        self._ensure_playback_tasks().start(
            TaskKind.QUEUE_FOLLOW,
            self._task_generation(sid=queue.sid),
            self._handle_queue_fetch(ref, queue),
            metadata={"sid": queue.sid, "index": ref.index, "source": ref.source},
        )

    async def _handle_queue_fetch(self, ref, queue: DispatchedQueue) -> None:
        """Act on a fetch of the current window (see ``decide_fetch``)."""
        from xiaomusic.playback.command_arbiter import IntentKind

        sid = queue.sid
        if self._active_queue() is not queue or queue.superseded:
            return
        decision = decide_fetch(
            queue,
            index=int(ref.index),
            silence=ref.source == SOURCE_SILENCE,
            playlist=self._get_playlist_names(),
            current=self.get_cur_music(),
            play_type=self.device.play_type,
            wanted_next=self.get_next_music,
            find_index=lambda name: self._find_playlist_index(display_name=name),
        )
        action = decision.action

        if action == FETCH_RESTART:
            if self.get_runtime_state().phase == PlaybackPhase.PLAYING:
                self._start_time = time.time()
                # Position is not part of the runtime key: push it so the
                # WebUI progress bar restarts now, not at its next poll.
                self._publish_state_changed()
            return
        if action == FETCH_FOLLOW:
            await self._follow_queue_track(decision.index, decision.name, sid)
            return
        if action == FETCH_STOP:
            self.log.info(
                "queue_fetch_stop did=%s queue=%s index=%s name=%s reason=%s",
                self.did, sid, ref.index, decision.name, decision.reason,
            )
            await self.stop(arg1="notts")
            return
        if action == FETCH_ADVANCE:
            self.log.info(
                "queue_fetch_advance did=%s queue=%s index=%s fetched=%s target=%s reason=%s",
                self.did, sid, ref.index, decision.name, decision.target or "<next>", decision.reason,
            )
            self._submit_auto_retry(
                IntentKind.AUTO_NEXT,
                source_token=self._capture_lifecycle_token(),
                sid=sid,
                payload={"target_name": decision.target},
                reason=decision.reason,
            )

    async def _follow_queue_track(self, index: int, name: str, sid: int) -> None:
        """The speaker moved on by itself: make ``name`` the current track.

        Every field the WebUI reads (title, index, start time, duration) is
        set before the runtime state changes, so the one state push it
        triggers already carries the complete new track.
        """
        fetched_at = time.time()
        token = self._capture_lifecycle_token()
        sec = await self.xiaomusic.music_library.get_music_duration(name)
        if sid != self._play_session_id or self._is_lifecycle_token_stale(token):
            return
        state = self.get_runtime_state()
        if state.phase != PlaybackPhase.PLAYING:
            self.log.info(
                "queue_follow_skipped did=%s phase=%s name=%s",
                self.did,
                state.phase.value,
                name,
            )
            return
        item = self._play_list_items[index]
        entity_id = str(item.get("entity_id") or "").strip()
        playlist_item_id = str(item.get("item_id") or "").strip()

        self._set_runtime_track_reference(
            playlist_name=str(self.device.cur_playlist or "").strip(),
            display_name=name,
            entity_id=entity_id,
            playlist_item_id=playlist_item_id,
            current_index=index,
        )
        self._start_time = fetched_at
        # Set directly: _set_duration would push a frame that still carries
        # the previous runtime track.
        self._duration = max(float(sec or 0), 0.0)
        self._set_runtime_state(  # PLAYING -> PLAYING with a new track: pushes
            follow_track(
                state,
                track=TrackReference(
                    entity_id=entity_id,
                    playlist_item_id=playlist_item_id,
                    display_name=name,
                    source="legacy",
                ),
                updated_at=fetched_at,
            )
        )
        self.log.info("queue_follow did=%s queue=%s index=%d name=%s", self.did, sid, index, name)

        if sec <= 0.1:
            self._start_duration_probe(name, sid, token=token)
            return
        elapsed = max(time.time() - self._start_time, 0.0)
        await self.set_next_music_timeout(
            max(sec - TRACK_END_LEAD_SEC - elapsed, 0.1), token=token
        )
        if self.event_bus:
            self.event_bus.publish(DEVICE_CONFIG_CHANGED)

    async def _on_play_type_changed_for_queue(self, play_type: int) -> None:
        """Apply a play mode change to the queue already on the speaker
        without interrupting the current track (ADR-0007 decision 3)."""
        queue = self._active_queue()
        if queue is None:
            return
        loop_type = queue.apply_play_type(play_type)
        for device_id in self.xiaomusic.device_manager.get_group_device_id_list(
            self.group_name
        ):
            await self._ensure_loop_type(device_id, loop_type)
        self.log.info(
            "queue_play_type_changed did=%s play_type=%s loop_type=%d timer=%s",
            self.did,
            play_type,
            loop_type,
            queue.timer,
        )
        if queue.timer == TIMER_NONE:
            await self.cancel_next_timer()
            return
        duration = float(getattr(self, "_duration", 0) or 0)
        if duration <= 0.1 or not self.is_playing:
            return
        elapsed = max(time.time() - self._start_time, 0.0)
        await self.set_next_music_timeout(max(duration - TRACK_END_LEAD_SEC - elapsed, 0.1))
