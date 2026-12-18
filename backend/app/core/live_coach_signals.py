"""Pure behavioral signal detection for live recall coaching sessions.

Tracks learner progress against a reference answer to distinguish healthy
self-correction from getting stuck (idle after a hint, thrashing on the same
line, repeated coaching without progress, or abandoning incomplete work).

Policy thresholds live in :class:`StuckPolicy` so they can become dynamic or
per-learner later without changing callers or persistence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9]+|==|!=|<=|>=|[+\-*/%<>]=?")
_KEYWORDS = frozenset({
    "def", "if", "elif", "else", "for", "while", "return", "in", "not", "and", "or", "is", "None", "True", "False",
})


@dataclass(frozen=True)
class StuckPolicy:
    """Thresholds for declaring a learner stuck at a frontier line."""

    idle_after_hint_ms: int = 20_000
    thrash_cycles: int = 3
    repeated_coach_turns: int = 2
    min_deletion_chars: int = 6


@dataclass(frozen=True)
class ProgressSnapshot:
    frontier_line: int
    frontier_text: str
    progress_line: int
    total_lines: int
    is_complete: bool
    has_trailing_attempt: bool


@dataclass(frozen=True)
class SelfCorrectionSignal:
    frontier_line: int
    reason: str  # "cleanup" | "revised_and_advanced"
    chars_deleted: int


@dataclass(frozen=True)
class StuckSignal:
    frontier_line: int
    frontier_text: str
    reason: str  # "idle_after_hint" | "thrashing" | "repeated_coaching" | "abandoned_incomplete"
    message: str


@dataclass(frozen=True)
class SessionSummary:
    stuck_detected: bool
    stuck_line_number: int | None
    stuck_line_text: str | None
    stuck_reason: str | None
    self_correction_count: int
    coach_turn_count: int
    max_progress_line: int


def _strip_comment(line: str) -> str:
    return line.split("#", 1)[0].strip()


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text)


def _line_matches(actual: str, expected: str) -> bool:
    a = _strip_comment(actual)
    e = _strip_comment(expected)
    if not a or not e:
        return False
    if a == e:
        return True
    a_tokens = _tokens(a)
    e_tokens = _tokens(e)
    if not a_tokens or not e_tokens:
        return False
    if a_tokens[0] != e_tokens[0]:
        return False
    head = a_tokens[0]
    if head == "def":
        return "(" in a and a.endswith(":")
    if head == "else":
        return a.endswith(":")
    a_sig = {tok for tok in a_tokens[1:] if tok not in _KEYWORDS}
    e_sig = {tok for tok in e_tokens[1:] if tok not in _KEYWORDS}
    if head in {"if", "elif", "for", "while"}:
        if not a.endswith(":"):
            return False
        if not e_sig:
            return len(a_tokens) >= len(e_tokens) - 1
        return len(a_sig & e_sig) >= max(1, (len(e_sig) + 1) // 2)
    if head == "return":
        if len(a_tokens) < 2:
            return False
        if not e_sig:
            return a_tokens[1:] == e_tokens[1:]
        return len(a_sig & e_sig) >= max(1, (len(e_sig) + 1) // 2)
    return bool(e_sig) and len(a_sig & e_sig) >= max(1, (len(e_sig) + 1) // 2)


def analyze_progress(code: str, reference_answer: str) -> ProgressSnapshot:
    """Locate the first unmatched non-empty line of ``reference_answer``."""
    ref_lines = reference_answer.replace("\r\n", "\n").split("\n")
    non_empty_ref = [(idx + 1, line.strip()) for idx, line in enumerate(ref_lines) if _strip_comment(line)]
    if not non_empty_ref:
        return ProgressSnapshot(1, "", 0, 0, True, False)

    actual_non_empty = [line for line in code.replace("\r\n", "\n").split("\n") if _strip_comment(line)]
    matched = 0
    actual_cursor = 0
    for ref_line_no, ref_text in non_empty_ref:
        found_at = None
        for idx in range(actual_cursor, len(actual_non_empty)):
            if _line_matches(actual_non_empty[idx], ref_text):
                found_at = idx
                break
        if found_at is None:
            has_trailing = actual_cursor < len(actual_non_empty)
            return ProgressSnapshot(
                frontier_line=ref_line_no,
                frontier_text=ref_text,
                progress_line=matched,
                total_lines=len(non_empty_ref),
                is_complete=False,
                has_trailing_attempt=has_trailing,
            )
        matched += 1
        actual_cursor = found_at + 1

    last_line_no, last_text = non_empty_ref[-1]
    return ProgressSnapshot(
        frontier_line=last_line_no,
        frontier_text=last_text,
        progress_line=len(non_empty_ref),
        total_lines=len(non_empty_ref),
        is_complete=True,
        has_trailing_attempt=False,
    )


def _stuck_message(frontier_line: int, reason: str) -> str:
    if reason == "idle_after_hint":
        return f"Paused at line {frontier_line} — want a targeted drill to unlock this step?"
    if reason == "thrashing":
        return f"Going back and forth around line {frontier_line} — want to isolate this step?"
    if reason == "repeated_coaching":
        return f"Still stuck at line {frontier_line} — try a targeted rep on just this part?"
    return f"Stuck around line {frontier_line}."


class LiveCoachTracker:
    """Stateful per-session detector for self-correction and stuck moments."""

    def __init__(self, reference_answer: str, *, policy: StuckPolicy | None = None) -> None:
        self.reference_answer = reference_answer
        self.policy = policy or StuckPolicy()
        self._last_code = ""
        self._last_progress: ProgressSnapshot | None = None
        self._max_progress_line = 0
        self._coach_turn_count = 0
        self._coach_turns_at_frontier = 0
        self._self_correction_count = 0
        self._saw_observation = False

        # Thrashing / self-correction state for the current frontier.
        self._tracked_frontier: int | None = None
        self._last_direction: str = ""  # "grow" | "shrink"
        self._direction_flips_at_frontier = 0
        self._pending_delete_chars = 0
        self._had_trailing_before_delete = False

        # Stuck tracking (fire at most once per frontier line).
        self._stuck_fired_frontiers: set[int] = set()
        self._stuck_detected = False
        self._stuck_line_number: int | None = None
        self._stuck_line_text: str | None = None
        self._stuck_reason: str | None = None

    @property
    def last_progress(self) -> ProgressSnapshot | None:
        return self._last_progress

    def _reset_frontier_state(self, frontier_line: int) -> None:
        self._tracked_frontier = frontier_line
        self._coach_turns_at_frontier = 0
        self._last_direction = ""
        self._direction_flips_at_frontier = 0
        self._pending_delete_chars = 0
        self._had_trailing_before_delete = False

    def _record_stuck(self, progress: ProgressSnapshot, reason: str) -> StuckSignal | None:
        if progress.is_complete or progress.frontier_line in self._stuck_fired_frontiers:
            return None
        self._stuck_fired_frontiers.add(progress.frontier_line)
        self._stuck_detected = True
        self._stuck_line_number = progress.frontier_line
        self._stuck_line_text = progress.frontier_text
        self._stuck_reason = reason
        return StuckSignal(
            frontier_line=progress.frontier_line,
            frontier_text=progress.frontier_text,
            reason=reason,
            message=_stuck_message(progress.frontier_line, reason),
        )

    def record_observation(self, code: str) -> tuple[ProgressSnapshot, SelfCorrectionSignal | None, StuckSignal | None]:
        """Process a learner code snapshot and return progress plus any detected signal."""
        progress = analyze_progress(code, self.reference_answer)
        prev_code = self._last_code
        prev_progress = self._last_progress
        self._saw_observation = True

        self_correction: SelfCorrectionSignal | None = None
        stuck: StuckSignal | None = None

        advanced = prev_progress is not None and progress.progress_line > prev_progress.progress_line
        if progress.progress_line > self._max_progress_line:
            self._max_progress_line = progress.progress_line

        if advanced:
            if self._pending_delete_chars >= self.policy.min_deletion_chars:
                self._self_correction_count += 1
                self_correction = SelfCorrectionSignal(
                    frontier_line=prev_progress.frontier_line,
                    reason="revised_and_advanced",
                    chars_deleted=self._pending_delete_chars,
                )
            self._reset_frontier_state(progress.frontier_line)
        else:
            if self._tracked_frontier != progress.frontier_line:
                self._reset_frontier_state(progress.frontier_line)

            delta = len(code) - len(prev_code)
            if delta <= -self.policy.min_deletion_chars:
                deleted = -delta
                had_trailing = bool(prev_progress and prev_progress.has_trailing_attempt)
                if self._last_direction == "grow":
                    self._direction_flips_at_frontier += 1
                self._last_direction = "shrink"
                self._pending_delete_chars += deleted
                self._had_trailing_before_delete = self._had_trailing_before_delete or had_trailing

                # Cleanly clearing an off-track trailing line back to a sound prefix is healthy self-correction,
                # unless the learner is already thrashing back and forth repeatedly.
                if had_trailing and not progress.has_trailing_attempt and self._direction_flips_at_frontier < self.policy.thrash_cycles:
                    self._self_correction_count += 1
                    self_correction = SelfCorrectionSignal(
                        frontier_line=progress.frontier_line,
                        reason="cleanup",
                        chars_deleted=deleted,
                    )
                    self._pending_delete_chars = 0
            elif delta >= self.policy.min_deletion_chars:
                if self._last_direction == "shrink":
                    self._direction_flips_at_frontier += 1
                self._last_direction = "grow"

            if not progress.is_complete and self._direction_flips_at_frontier >= self.policy.thrash_cycles:
                stuck = self._record_stuck(progress, "thrashing")

        self._last_code = code
        self._last_progress = progress
        return progress, self_correction, stuck

    def record_coach_reply(self) -> StuckSignal | None:
        """Record that a coach hint was delivered; emit stuck if repeated without progress."""
        self._coach_turn_count += 1
        progress = self._last_progress
        if progress is None or progress.is_complete:
            return None
        self._coach_turns_at_frontier += 1
        if self._coach_turns_at_frontier >= self.policy.repeated_coach_turns:
            return self._record_stuck(progress, "repeated_coaching")
        return None

    def record_idle(self, idle_ms: int) -> StuckSignal | None:
        """Record a browser idle heartbeat; emit stuck if stalled after coaching on incomplete code."""
        progress = self._last_progress
        if progress is None or progress.is_complete:
            return None
        if idle_ms < self.policy.idle_after_hint_ms:
            return None
        if self._coach_turns_at_frontier < 1 and not self._last_code.strip():
            return None
        return self._record_stuck(progress, "idle_after_hint")

    def finalize_abandonment(self) -> StuckSignal | None:
        """If the learner closed with non-empty incomplete code, record abandonment as a stuck signal."""
        progress = self._last_progress
        if not self._saw_observation or progress is None or progress.is_complete:
            return None
        if not self._last_code.strip():
            return None
        if self._stuck_detected:
            return None
        return self._record_stuck(progress, "abandoned_incomplete")

    def summary(self) -> SessionSummary:
        return SessionSummary(
            stuck_detected=self._stuck_detected,
            stuck_line_number=self._stuck_line_number,
            stuck_line_text=self._stuck_line_text,
            stuck_reason=self._stuck_reason,
            self_correction_count=self._self_correction_count,
            coach_turn_count=self._coach_turn_count,
            max_progress_line=self._max_progress_line,
        )
