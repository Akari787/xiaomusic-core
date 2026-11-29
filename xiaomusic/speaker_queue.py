"""SpeakerQueue: which tracks to hand the speaker in one dispatch (ADR-0007 step 3).

The speaker plays a dispatched list on its own and moves to the next item at
the end of each track, so the server no longer has to switch tracks on a
timer. It cannot append to its list (every dispatch replaces it), so the
server sends a *window* of up to ``size`` tracks. A window that needs a
follow-up ends with a silent *sentinel*: when the speaker fetches the
sentinel, the window has been played out and the server dispatches the next
one, replacing only silence.

This module is pure: it maps (play mode, playlist length, start index) to a
window, holds what was dispatched (:class:`DispatchedQueue`) and decides
what a speaker fetch means for it (:func:`decide_fetch`). Building URLs,
sending them and acting on the decisions is the device player's job.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from xiaomusic.const import (
    PLAY_TYPE_ONE,
    PLAY_TYPE_SEQ,
    PLAY_TYPE_SIN,
)

# Speaker loop types (player_set_loop). Verified on the OH2P 2026-11-22/23:
# the value persists across queue replacements.
LOOP_SINGLE = 0  # repeat the current item
LOOP_LIST = 1  # repeat the whole list
LOOP_ONCE = 2  # play the list once, then stop

DEFAULT_WINDOW_SIZE = 20


@dataclass(frozen=True)
class Window:
    """One dispatch: playlist indices in play order, the loop type, and where
    to continue when the sentinel is reached (None = no sentinel)."""

    indices: tuple[int, ...]
    loop_type: int
    sentinel_next: int | None = None


def loop_type_for(play_type: int) -> int:
    if play_type == PLAY_TYPE_ONE:
        return LOOP_SINGLE
    if play_type in (PLAY_TYPE_SEQ, PLAY_TYPE_SIN):
        return LOOP_ONCE
    # PLAY_TYPE_ALL / PLAY_TYPE_RND: random order is decided by the server
    # (the list is already shuffled), so the speaker just loops the list.
    return LOOP_LIST


def plan_window(
    play_type: int, length: int, start: int, size: int = DEFAULT_WINDOW_SIZE
) -> Window:
    """Window starting at ``start`` for a playlist of ``length`` items."""
    if length <= 0:
        raise ValueError("empty playlist")
    if not 0 <= start < length:
        raise ValueError(f"start {start} out of range for {length} items")
    size = max(int(size), 1)
    loop_type = loop_type_for(play_type)

    if play_type in (PLAY_TYPE_ONE, PLAY_TYPE_SIN):
        return Window((start,), loop_type)

    if play_type == PLAY_TYPE_SEQ:
        end = min(start + size, length)
        sentinel_next = end if end < length else None
        return Window(tuple(range(start, end)), loop_type, sentinel_next)

    # PLAY_TYPE_ALL / PLAY_TYPE_RND (and unknown modes): wrap around.
    if length <= size:
        # The whole list fits: the speaker loops it by itself, no sentinel.
        order = tuple((start + k) % length for k in range(length))
        return Window(order, loop_type)
    order = tuple((start + k) % length for k in range(size))
    return Window(order, loop_type, (start + size) % length)


# Fallback timer modes for a dispatched window.
TIMER_GRACE = "grace"  # the speaker moves on by itself; the timer is a late fallback
TIMER_NONE = "none"  # it repeats from its buffer without a fetch; no timer
TIMER_LEAD = "lead"  # the server must switch (one-item list after a mode change)


@dataclass
class DispatchedQueue:
    """The window currently on the speaker.

    ``sid`` is the play session it was dispatched in (also the queue number
    in its gateway URLs); ``names`` maps playlist index to track name for the
    items sent. ``stale``: the play mode changed after dispatch, so the
    speaker's next item may not be what the mode wants. ``superseded``: a
    user command was accepted, so the window no longer decides what plays
    next (ADR-0008).
    """

    sid: int
    names: dict[int, str] = field(default_factory=dict)
    sentinel_next: int | None = None
    loop_type: int = LOOP_LIST
    has_successor: bool = False
    stale: bool = False
    superseded: bool = False
    timer: str = TIMER_GRACE

    @classmethod
    def dispatched(
        cls,
        *,
        sid: int,
        names: dict[int, str],
        sentinel_next: int | None,
        loop_type: int,
        entries: int,
    ) -> DispatchedQueue:
        """``entries`` counts every dispatched item, sentinel included."""
        # A one-item list under repeat replays from the speaker's buffer
        # without a new fetch, so a fallback timer would only cut it short.
        loops_alone = entries == 1 and loop_type in (LOOP_SINGLE, LOOP_LIST)
        return cls(
            sid=sid,
            names=dict(names),
            sentinel_next=sentinel_next,
            loop_type=loop_type,
            has_successor=entries > 1,
            timer=TIMER_NONE if loops_alone else TIMER_GRACE,
        )

    def apply_play_type(self, play_type: int) -> int:
        """The play mode changed while this window plays: mark it stale,
        pick the timer mode and return the loop type to set on the speaker."""
        self.stale = True
        if play_type == PLAY_TYPE_ONE:
            self.timer = TIMER_NONE  # the speaker now repeats this track
        elif self.has_successor or play_type == PLAY_TYPE_SIN:
            self.timer = TIMER_GRACE  # it moves on or stops by itself
        else:
            self.timer = TIMER_LEAD  # one-item list: the server must switch
        return loop_type_for(play_type)


# What a fetch of the current window means.
FETCH_IGNORE = "ignore"
FETCH_RESTART = "restart"  # the current track (re)started on the speaker
FETCH_FOLLOW = "follow"  # the speaker moved to another track by itself
FETCH_ADVANCE = "advance"  # dispatch from ``target`` ("" = the mode's next)
FETCH_STOP = "stop"


@dataclass(frozen=True)
class FetchDecision:
    action: str
    index: int = -1
    name: str = ""
    target: str = ""
    reason: str = ""


def decide_fetch(
    queue: DispatchedQueue,
    *,
    index: int,
    silence: bool,
    playlist: list[str],
    current: str,
    play_type: int,
    wanted_next: Callable[[], str],
    find_index: Callable[[str], int],
) -> FetchDecision:
    """Decide what the speaker fetching item ``index`` of ``queue`` means.

    ``silence``: the fetch was the sentinel (the window has played out).
    ``playlist``: the current playlist names; ``current``: the current track.
    ``wanted_next`` / ``find_index`` are only consulted when the window is
    stale (they read the play order and the playlist).
    """
    if silence:
        if not queue.stale and 0 <= index < len(playlist):
            return FetchDecision(
                FETCH_ADVANCE, target=playlist[index], reason="queue_window_exhausted"
            )
        if play_type == PLAY_TYPE_SIN:
            return FetchDecision(FETCH_STOP, reason="queue_window_exhausted_single")
        return FetchDecision(FETCH_ADVANCE, reason="queue_window_exhausted")

    name = queue.names.get(index)
    if name is None:
        return FetchDecision(FETCH_IGNORE, reason="unknown_index")
    if name == current:
        # The dispatched start item, or the speaker starting the current
        # track again (single loop re-fetches on every repeat).
        return FetchDecision(FETCH_RESTART, index=index, name=name)
    if not queue.stale and 0 <= index < len(playlist) and playlist[index] == name:
        return FetchDecision(FETCH_FOLLOW, index=index, name=name)

    # Play mode or list changed after the window was sent: the speaker's
    # next item may not be what the current mode wants next.
    if play_type == PLAY_TYPE_SIN:
        return FetchDecision(FETCH_STOP, name=name, reason="queue_follow_stale_stop")
    wanted = wanted_next()
    if wanted == name:
        found = find_index(name)
        if found >= 0:
            return FetchDecision(FETCH_FOLLOW, index=found, name=name)
    if not wanted:
        # Sequential play has reached the end of the list.
        return FetchDecision(FETCH_STOP, name=name, reason="queue_stale_end_of_list")
    return FetchDecision(
        FETCH_ADVANCE, name=name, target=wanted, reason="queue_stale_resync"
    )


__all__ = [
    "DEFAULT_WINDOW_SIZE",
    "DispatchedQueue",
    "FETCH_ADVANCE",
    "FETCH_FOLLOW",
    "FETCH_IGNORE",
    "FETCH_RESTART",
    "FETCH_STOP",
    "FetchDecision",
    "TIMER_GRACE",
    "TIMER_LEAD",
    "TIMER_NONE",
    "decide_fetch",
    "LOOP_LIST",
    "LOOP_ONCE",
    "LOOP_SINGLE",
    "Window",
    "loop_type_for",
    "plan_window",
]
