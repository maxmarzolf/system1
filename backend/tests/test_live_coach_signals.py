"""Unit tests for pure live-coach behavioral signal detection."""

from __future__ import annotations

from app.core.live_coach_signals import LiveCoachTracker, StuckPolicy, analyze_progress

REFERENCE = """def tree_has_path_sum(root, target):
    if not root:
        return False
    if not root.left and not root.right:
        return root.val == target
    rem = target - root.val
    return tree_has_path_sum(root.left, rem) or tree_has_path_sum(root.right, rem)
"""

STUCK_PREFIX = """def tree_has_path_sum(root, target):
    if not root:
        return False
    if not root.left and not root.right:
"""


def test_analyze_progress_pinpoints_exact_frontier_line() -> None:
    snap = analyze_progress(STUCK_PREFIX, REFERENCE)
    assert snap.frontier_line == 5
    assert snap.frontier_text == "return root.val == target"
    assert snap.progress_line == 4
    assert snap.is_complete is False
    assert snap.has_trailing_attempt is False


def test_healthy_self_correction_on_cleanup_is_not_stuck() -> None:
    tracker = LiveCoachTracker(REFERENCE)
    tracker.record_observation(STUCK_PREFIX)
    # Learner starts typing an off-track line, then deletes it cleanly.
    tracker.record_observation(STUCK_PREFIX + "        total = target + root.val\n")
    _progress, correction, stuck = tracker.record_observation(STUCK_PREFIX)
    assert correction is not None
    assert correction.reason == "cleanup"
    assert correction.frontier_line == 5
    assert stuck is None
    summary = tracker.summary()
    assert summary.self_correction_count == 1
    assert summary.stuck_detected is False


def test_self_correction_when_rewriting_and_advancing() -> None:
    tracker = LiveCoachTracker(REFERENCE)
    tracker.record_observation(STUCK_PREFIX + "        return True\n")
    tracker.record_observation(STUCK_PREFIX)
    _progress, correction, stuck = tracker.record_observation(STUCK_PREFIX + "        return root.val == target\n")
    assert stuck is None
    assert tracker.summary().self_correction_count >= 1
    assert tracker.summary().max_progress_line == 5


def test_idle_after_hint_triggers_stuck_once_per_frontier() -> None:
    tracker = LiveCoachTracker(REFERENCE, policy=StuckPolicy(idle_after_hint_ms=20_000))
    tracker.record_observation(STUCK_PREFIX)
    assert tracker.record_coach_reply() is None
    assert tracker.record_idle(10_000) is None
    stuck = tracker.record_idle(20_000)
    assert stuck is not None
    assert stuck.reason == "idle_after_hint"
    assert stuck.frontier_line == 5
    assert stuck.frontier_text == "return root.val == target"
    # Does not spam a second stuck signal for the same frontier.
    assert tracker.record_idle(25_000) is None


def test_repeated_coaching_without_progress_triggers_stuck() -> None:
    tracker = LiveCoachTracker(REFERENCE, policy=StuckPolicy(repeated_coach_turns=2))
    tracker.record_observation(STUCK_PREFIX)
    assert tracker.record_coach_reply() is None
    stuck = tracker.record_coach_reply()
    assert stuck is not None
    assert stuck.reason == "repeated_coaching"
    assert stuck.frontier_line == 5


def test_thrashing_back_and_forth_triggers_stuck() -> None:
    tracker = LiveCoachTracker(REFERENCE, policy=StuckPolicy(thrash_cycles=3, min_deletion_chars=5))
    tracker.record_observation(STUCK_PREFIX)
    tracker.record_observation(STUCK_PREFIX + "        foo = bar + baz\n")
    tracker.record_observation(STUCK_PREFIX)
    tracker.record_observation(STUCK_PREFIX + "        qux = bar + baz\n")
    _progress, _corr, stuck = tracker.record_observation(STUCK_PREFIX)
    assert stuck is not None
    assert stuck.reason == "thrashing"
    assert stuck.frontier_line == 5


def test_abandonment_records_stuck_for_incomplete_code_but_not_empty() -> None:
    empty_tracker = LiveCoachTracker(REFERENCE)
    empty_tracker.record_observation("")
    assert empty_tracker.finalize_abandonment() is None
    assert empty_tracker.summary().stuck_detected is False

    partial_tracker = LiveCoachTracker(REFERENCE)
    partial_tracker.record_observation(STUCK_PREFIX)
    abandoned = partial_tracker.finalize_abandonment()
    assert abandoned is not None
    assert abandoned.reason == "abandoned_incomplete"
    assert abandoned.frontier_line == 5
    assert partial_tracker.summary().stuck_detected is True
