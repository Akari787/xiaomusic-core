"""DispatchedQueue and decide_fetch: what a speaker fetch means for the
window on the speaker (pure; acted on by the device player's follower)."""

from __future__ import annotations

from xiaomusic.const import PLAY_TYPE_ALL, PLAY_TYPE_ONE, PLAY_TYPE_SIN
from xiaomusic.speaker_queue import (
    FETCH_ADVANCE,
    FETCH_FOLLOW,
    FETCH_IGNORE,
    FETCH_RESTART,
    FETCH_STOP,
    LOOP_LIST,
    LOOP_ONCE,
    LOOP_SINGLE,
    TIMER_GRACE,
    TIMER_LEAD,
    TIMER_NONE,
    DispatchedQueue,
    decide_fetch,
)

PLAYLIST = ["a", "b", "c", "d"]


def _queue(**kw):
    base = {
        "sid": 3,
        "names": {0: "a", 1: "b", 2: "c"},
        "sentinel_next": 3,
        "loop_type": LOOP_LIST,
        "entries": 4,
    }
    base.update(kw)
    return DispatchedQueue.dispatched(**base)


def _decide(
    queue,
    index,
    *,
    silence=False,
    current="a",
    play_type=PLAY_TYPE_ALL,
    wanted="",
    found=-1,
):
    calls = []

    def wanted_next():
        calls.append("wanted")
        return wanted

    def find_index(name):
        calls.append(("find", name))
        return found

    decision = decide_fetch(
        queue,
        index=index,
        silence=silence,
        playlist=PLAYLIST,
        current=current,
        play_type=play_type,
        wanted_next=wanted_next,
        find_index=find_index,
    )
    return decision, calls


def test_dispatched_queue_timer_modes():
    assert _queue().timer == TIMER_GRACE and _queue().has_successor
    alone = _queue(names={0: "a"}, sentinel_next=None, entries=1)
    assert alone.timer == TIMER_NONE and not alone.has_successor
    once = _queue(names={0: "a"}, sentinel_next=None, loop_type=LOOP_ONCE, entries=1)
    assert once.timer == TIMER_GRACE  # plays once, then the speaker stops


def test_apply_play_type_marks_stale_and_picks_timer():
    q = _queue()
    assert q.apply_play_type(PLAY_TYPE_ONE) == LOOP_SINGLE
    assert q.stale and q.timer == TIMER_NONE
    assert q.apply_play_type(PLAY_TYPE_ALL) == LOOP_LIST
    assert q.timer == TIMER_GRACE  # has a successor
    single = _queue(names={0: "a"}, sentinel_next=None, entries=1)
    single.apply_play_type(PLAY_TYPE_ALL)
    assert single.timer == TIMER_LEAD
    single.apply_play_type(PLAY_TYPE_SIN)
    assert single.timer == TIMER_GRACE


def test_sentinel_continues_from_its_index():
    d, calls = _decide(_queue(), 3, silence=True)
    assert (d.action, d.target) == (FETCH_ADVANCE, "d") and calls == []


def test_sentinel_of_stale_window_advances_by_mode_or_stops_single():
    q = _queue()
    q.stale = True
    d, _ = _decide(q, 3, silence=True)
    assert (d.action, d.target) == (FETCH_ADVANCE, "")  # "" = the mode's next
    assert _decide(q, 3, silence=True, play_type=PLAY_TYPE_SIN)[0].action == FETCH_STOP


def test_unknown_index_is_ignored():
    assert _decide(_queue(), 7)[0].action == FETCH_IGNORE


def test_fetch_of_current_track_is_a_restart():
    d, _ = _decide(_queue(), 0, current="a")
    assert (d.action, d.index, d.name) == (FETCH_RESTART, 0, "a")


def test_fetch_of_next_item_is_followed():
    d, calls = _decide(_queue(), 1, current="a")
    assert (d.action, d.index, d.name) == (FETCH_FOLLOW, 1, "b") and calls == []


def test_stale_window_follows_when_the_mode_wants_the_same_track():
    q = _queue()
    q.stale = True
    d, calls = _decide(q, 1, wanted="b", found=1)
    assert (d.action, d.index) == (FETCH_FOLLOW, 1)
    assert calls == ["wanted", ("find", "b")]


def test_stale_window_resyncs_to_the_wanted_track():
    q = _queue()
    q.stale = True
    d, _ = _decide(q, 1, wanted="d")
    assert (d.action, d.target, d.reason) == (FETCH_ADVANCE, "d", "queue_stale_resync")


def test_stale_window_stops_at_end_of_list_and_in_single_mode():
    q = _queue()
    q.stale = True
    assert _decide(q, 1, wanted="")[0].action == FETCH_STOP
    d, calls = _decide(q, 1, play_type=PLAY_TYPE_SIN, wanted="b")
    assert d.action == FETCH_STOP and calls == []
