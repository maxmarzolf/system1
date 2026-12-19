"""One place to decide the next adaptive practice step from saved submissions.

The browser owns the current screen. Adaptive mastery, remediation, generation
context, and the next card live here. The policy
is deliberately small so it can be changed without moving data between layers.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.contracts.errors import PracticeDisabledError
from app.contracts.evaluation import Evaluation
from app.models import FlowControlRequest, FlowControlResponse
from app.repositories import live_coach_session_repository
from app.repositories.coach_repository import fetch_practice_history_entries
from app.repositories.types import PracticeHistoryEntry
from app.services import practice_availability

MODALITY_STAGE = {
    "total-recall": "recall",
    "ghost-rep": "ghost",
    "mcq": "multiple-choice",
    "microdrill": "microdrill",
}
REMEDIATE = {
    "total-recall": "ghost",
    "ghost-rep": "microdrill",
    "mcq": "microdrill",
    "microdrill": "recall",
}
PROGRESS = {
    "total-recall": "multiple-choice",
    "ghost-rep": "multiple-choice",
    "mcq": "microdrill",
    "microdrill": "recall",
}
MODALITIES = tuple(MODALITY_STAGE)
STAGE_MODALITY = {stage: modality for modality, stage in MODALITY_STAGE.items()}
HISTORY_LIMIT = 20


@dataclass(frozen=True)
class FlowAttempt:
    modality: str
    successful: bool
    score: float
    missed_lines: int
    weaknesses: tuple[str, ...]
    question: str
    evaluation: Evaluation | None
    created_at: str = ""


@dataclass(frozen=True)
class CoachSessionSignal:
    outcome: str
    stuck_detected: bool
    stuck_line_number: int | None
    stuck_line_text: str
    stuck_reason: str
    self_correction_count: int
    coach_turn_count: int
    submission_id: int | None
    started_at: str = ""


def _score(value: Any) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(100.0, score)) if math.isfinite(score) else 0.0


def _missed_lines(value: Any) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    return max(0, int(number)) if math.isfinite(number) else 0


def _compact(items: list[Any], limit: int = 4) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        value = str(item or "").strip()
        if value and value.lower() not in seen:
            result.append(value)
            seen.add(value.lower())
        if len(result) == limit:
            break
    return tuple(result)


def _attempt(row: PracticeHistoryEntry) -> FlowAttempt | None:
    modality = str(row.get("modality") or "")
    if modality not in MODALITY_STAGE:
        return None
    signals = row.get("signals") or {}
    evaluation = Evaluation.from_stored(signals.get("evaluation"))
    missed = _missed_lines(signals.get("missedLines"))
    feedback = evaluation.feedback if evaluation else {}
    tags = feedback.get("errorTags")
    primary = evaluation.primaryFailure if evaluation else None
    weaknesses = _compact([
        (primary.label or primary.key) if primary else "",
        feedback.get("primaryFocus"),
        *(tags if isinstance(tags, list) else []),
        f"{missed} missed code line{'s' if missed != 1 else ''}" if missed else "",
        {
            "total-recall": "full recall remained unsound",
            "ghost-rep": "targeted recall remained unsound",
            "mcq": "incorrect conceptual choice",
            "microdrill": "code reconstruction remained unsound",
        }[modality] if not row["successful"] else "",
    ])
    return FlowAttempt(
        modality=modality,
        successful=bool(row["successful"]),
        score=_score(evaluation.score.get("overall")) if evaluation else 0.0,
        missed_lines=missed,
        weaknesses=weaknesses,
        question=str(row.get("question") or ""),
        evaluation=evaluation,
        created_at=str(row.get("createdAt") or ""),
    )


def session_signals_from_rows(rows: list[dict[str, Any]]) -> list[CoachSessionSignal]:
    """Newest-first DB rows → oldest-first :class:`CoachSessionSignal` list."""
    signals: list[CoachSessionSignal] = []
    for row in reversed(rows):
        started = row.get("started_at")
        started_iso = started.isoformat() if hasattr(started, "isoformat") else str(started or "")
        line_no = row.get("stuck_line_number")
        signals.append(CoachSessionSignal(
            outcome=str(row.get("outcome") or ""),
            stuck_detected=bool(row.get("stuck_detected")),
            stuck_line_number=int(line_no) if line_no is not None else None,
            stuck_line_text=str(row.get("stuck_line_text") or "").strip(),
            stuck_reason=str(row.get("stuck_reason") or "").strip(),
            self_correction_count=max(0, int(row.get("self_correction_count") or 0)),
            coach_turn_count=max(0, int(row.get("coach_turn_count") or 0)),
            submission_id=int(row["submission_id"]) if row.get("submission_id") is not None else None,
            started_at=started_iso,
        ))
    return signals


def _stuck_label(session: CoachSessionSignal) -> str:
    if not session.stuck_detected:
        return ""
    reason = session.stuck_reason.replace("_", " ") if session.stuck_reason else "stalled"
    snippet = session.stuck_line_text[:48]
    if session.stuck_line_number and snippet:
        return f"stalled at line {session.stuck_line_number} ({snippet}) — {reason}"
    if session.stuck_line_number:
        return f"stalled at line {session.stuck_line_number} — {reason}"
    return f"stalled during recall — {reason}"


def _has_unresolved_stuck_session(attempts: list[FlowAttempt], sessions: list[CoachSessionSignal]) -> CoachSessionSignal | None:
    """Return the latest abandoned/pivoted stuck session when it happened after the last submission."""
    if not sessions:
        return None
    latest = sessions[-1]
    if not latest.stuck_detected or latest.submission_id is not None or latest.outcome not in {"abandoned", "pivoted"}:
        return None
    last_attempt_at = attempts[-1].created_at if attempts else ""
    if last_attempt_at and latest.started_at and latest.started_at < last_attempt_at:
        return None
    return latest


def attempts_from_history(rows: list[PracticeHistoryEntry]) -> list[FlowAttempt]:
    """The history reader returns newest first; policy calculations use oldest first."""
    attempts = (_attempt(row) for row in reversed(rows))
    return [attempt for attempt in attempts if attempt is not None]


def summarize(attempts: list[FlowAttempt], sessions: list[CoachSessionSignal] | None = None) -> dict[str, Any]:
    recent = attempts[-8:]
    recent_sessions = list(sessions or [])[-6:]
    modality = {name: {"attempts": 0, "successes": 0, "latestScore": 0.0, "bestScore": 0.0} for name in MODALITIES}
    for attempt in recent:
        bucket = modality[attempt.modality]
        bucket["attempts"] += 1
        bucket["successes"] += int(attempt.successful)
        bucket["latestScore"] = attempt.score
        bucket["bestScore"] = max(bucket["bestScore"], attempt.score)

    last_four = recent[-4:]
    average = sum(attempt.score for attempt in last_four) / len(last_four) if last_four else 0.0
    streak = 0
    for attempt in reversed(recent):
        if not attempt.successful:
            break
        streak += 1
    successful_modalities = sum(bucket["successes"] > 0 for bucket in modality.values())
    latest_recall = next((attempt for attempt in reversed(recent) if attempt.modality == "total-recall"), None)
    weakness_counts: Counter[str] = Counter()
    for session in reversed(recent_sessions):
        label = _stuck_label(session)
        if label:
            weakness_counts[label] += 2
    for attempt in reversed(recent):
        weakness_counts.update(weakness.strip() for weakness in attempt.weaknesses if weakness.strip())
    weaknesses = [name for name, _count in weakness_counts.most_common(4)]
    self_corrections = sum(session.self_correction_count for session in recent_sessions)
    unresolved_stuck = _has_unresolved_stuck_session(recent, recent_sessions)

    proficiency = min(100, average * 0.55 + successful_modalities / len(MODALITIES) * 25 + min(streak, 3) / 3 * 20)
    proficient = (len(recent) >= 4 and average >= 80 and streak >= 2
                  and successful_modalities >= 3 and bool(latest_recall and latest_recall.successful)
                  and unresolved_stuck is None)
    mastered = (len(recent) >= 6 and average >= 88 and streak >= 3
                and all(modality[name]["successes"] > 0 for name in ("total-recall", "mcq", "microdrill"))
                and bool(latest_recall and latest_recall.successful and latest_recall.score >= 85)
                and unresolved_stuck is None)
    latest = recent[-1] if recent else None
    phase = ("mastered" if mastered else
             "remediate" if unresolved_stuck is not None or (latest and _needs_remediation(latest)) else
             "challenge" if proficient else
             "establish" if len(recent) < 2 else "consolidate")
    return {
        "phase": phase,
        "proficiency": math.floor(proficiency + 0.5),
        "mastered": mastered,
        "recentAverage": round(average, 1),
        "consecutiveSuccesses": streak,
        "successfulModalities": successful_modalities,
        "weaknesses": weaknesses,
        "modality": modality,
        "selfCorrections": self_corrections,
    }


def generation_context(attempts: list[FlowAttempt], mastery: dict[str, Any]) -> dict[str, Any]:
    return {
        "phase": mastery["phase"],
        "proficiency": mastery["proficiency"],
        "weaknessSummary": "; ".join(mastery["weaknesses"]),
        "recentAttempts": [
            {"modality": attempt.modality, "successful": attempt.successful, "score": attempt.score,
             "weakness": attempt.weaknesses[0] if attempt.weaknesses else "", "question": attempt.question[:240]}
            for attempt in reversed(attempts[-6:])
        ],
    }


def _needs_remediation(attempt: FlowAttempt) -> bool:
    return not attempt.successful or attempt.score < 65 or attempt.missed_lines > 0


def _preferred_stage(
    attempts: list[FlowAttempt],
    mastery: dict[str, Any],
    enabled: frozenset[str],
    unresolved_stuck: CoachSessionSignal | None = None,
) -> tuple[str, str]:
    if unresolved_stuck is not None:
        return "ghost", "Repair the latest stalled recall."
    if not attempts:
        return "recall", "Start with full recall."
    latest = attempts[-1]
    if _needs_remediation(latest):
        return REMEDIATE[latest.modality], "Repair the latest weak attempt."
    for modality in ("mcq", "microdrill", "total-recall"):
        if modality in enabled and mastery["modality"][modality]["successes"] == 0:
            return MODALITY_STAGE[modality], "Prove an untested modality."
    if latest.modality == "microdrill" and mastery["phase"] == "challenge":
        return "multiple-choice", "Continue the challenge."
    return PROGRESS[latest.modality], "Continue across modalities."


def next_stage(
    attempts: list[FlowAttempt],
    mastery: dict[str, Any],
    enabled: frozenset[str] = frozenset(MODALITIES),
    unresolved_stuck: CoachSessionSignal | None = None,
) -> tuple[str, str]:
    """The next stage; a switched-off modality (``enabled`` lacks it) passes to the one after it."""
    stage, reason = _preferred_stage(attempts, mastery, enabled, unresolved_stuck=unresolved_stuck)
    for _ in MODALITIES:
        if STAGE_MODALITY[stage] in enabled:
            return stage, reason
        stage = PROGRESS[STAGE_MODALITY[stage]]
    raise PracticeDisabledError("modality_disabled", "flow", "Every Flow modality is switched off in /admin.")


def next_anchor(deck: list[str], current: str, completed: list[str]) -> str | None:
    if len(deck) < 2:
        return None
    index = deck.index(current) if current in deck else 0
    done = set(completed) | {current}
    for offset in range(1, len(deck)):
        candidate = deck[(index + offset) % len(deck)]
        if candidate not in done:
            return candidate
    return deck[(index + 1) % len(deck)]


def _focus(attempts: list[FlowAttempt], sessions: list[CoachSessionSignal] | None = None) -> str | None:
    unresolved = _has_unresolved_stuck_session(attempts, list(sessions or []))
    if unresolved is not None:
        return _stuck_label(unresolved)
    if not attempts or attempts[-1].evaluation is None:
        return None
    scored = [(entry.score, entry.label or key) for key, entry in attempts[-1].evaluation.scored_entries()
              if key != "correctness" and entry.score < 80]
    return min(scored)[1] if scored else None


async def recommend(body: FlowControlRequest) -> FlowControlResponse:
    """Read saved evidence, then return the next adaptive stage and generation context."""
    async def read(card_id: str) -> tuple[list[FlowAttempt], list[CoachSessionSignal]]:
        rows = await fetch_practice_history_entries(card_id, [], HISTORY_LIMIT)
        anchored = [row for row in rows if str(((row.get("signals") or {}).get("flow") or {}).get("anchorCardId")
                        or row.get("cardId") or "") == card_id]
        try:
            session_rows = await live_coach_session_repository.fetch_recent_sessions_for_card(card_id, limit=8)
        except Exception:
            session_rows = []
        return attempts_from_history(anchored), session_signals_from_rows(session_rows)

    available = await practice_availability.availability()
    enabled = frozenset(modality for modality in MODALITIES if available.modality_enabled(modality))
    attempts, sessions = await read(body.anchorCardId)
    mastery = summarize(attempts, sessions)
    target = next_anchor(body.deckCardIds, body.anchorCardId, body.completedAnchorIds) if body.step > 0 and mastery["mastered"] else None
    if target:
        attempts, sessions = await read(target)
        target_mastery = summarize(attempts, sessions)
        unresolved = _has_unresolved_stuck_session(attempts, sessions)
        stage, reason = next_stage([], target_mastery, enabled, unresolved_stuck=unresolved)
        reason = "Anchor mastered; start the next card."
        cycle = body.cycle + 1
    else:
        target_mastery = mastery
        unresolved = _has_unresolved_stuck_session(attempts, sessions)
        stage, reason = next_stage(attempts, mastery, enabled, unresolved_stuck=unresolved)
        cycle = body.step // len(MODALITIES) + 1
    return FlowControlResponse(
        stage=stage,
        cycle=cycle,
        nextCardId=target,
        reason=reason,
        focusSignal=_focus(attempts, sessions),
        evidenceCount=len(attempts) + len([s for s in sessions if s.submission_id is None and s.stuck_detected]),
        mastery=target_mastery,
        generationContext=generation_context(attempts, target_mastery),
    )
