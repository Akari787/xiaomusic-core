"""FailureTracker: the consecutive-failure state the failure policy is
decided from (pure; the device player records failures in it)."""

from __future__ import annotations

from xiaomusic.playback.completion_policy import FailureAction, FailureTracker


def test_decide_does_not_count_until_commit():
    t = FailureTracker()
    d = t.decide(now=100.0, single_play=False, reason="player_play_failed")
    assert (d.action, d.failure_count) == (FailureAction.RETRY_SAME, 1)
    assert t.count == 0 and t.first_failed_at == 100.0  # streak start is kept
    t.commit(d)
    assert (t.count, t.last_reason) == (1, "player_play_failed")


def test_refused_failure_is_not_counted():
    """The caller skips commit when the runtime refuses the failure."""
    t = FailureTracker()
    t.decide(now=100.0, single_play=False, reason="x")
    d = t.decide(now=101.0, single_play=False, reason="x")
    assert d.failure_count == 1


def test_streak_escalates_then_degrades():
    t = FailureTracker()
    actions = []
    for k in range(5):
        d = t.decide(now=100.0 + k, single_play=False, reason="x")
        t.commit(d)
        actions.append(d.action)
    assert actions == [
        FailureAction.RETRY_SAME,
        FailureAction.RETRY_SAME,
        FailureAction.RETRY_NEXT,
        FailureAction.RETRY_NEXT,
        FailureAction.DEGRADED,
    ]
    assert t.degraded and t.in_error


def test_elapsed_since_first_failure_degrades():
    t = FailureTracker()
    t.commit(t.decide(now=100.0, single_play=False, reason="x"))
    d = t.decide(now=160.0, single_play=False, reason="x")
    assert d.action == FailureAction.DEGRADED


def test_single_play_stops():
    t = FailureTracker()
    assert t.decide(now=1.0, single_play=True, reason="x").action == FailureAction.STOP


def test_in_error_from_three_failures_and_clear_resets():
    t = FailureTracker()
    for k in range(3):
        t.commit(t.decide(now=1.0 + k, single_play=False, reason="x"))
    assert t.in_error and not t.degraded
    t.degraded_notified = True
    t.clear()
    assert t == FailureTracker()
