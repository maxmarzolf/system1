"""The adaptive flow policy is based on the saved submission history."""

from __future__ import annotations

import pytest

from app.models import FlowControlRequest
from app.services import flow_control


def submission(modality: str, *, successful: bool = True, score: float = 95,
               missed: int = 0, weakness: str = "", attempt_id: int = 1) -> dict:
    dimensions = {"correctness": {"status": "pass" if successful else "fail", "score": 100 if successful else 0}}
    if weakness:
        dimensions["decisionOrder"] = {"label": weakness, "status": "partial", "score": 55}
    return {
        "attemptId": attempt_id,
        "cardId": "card-a",
        "modality": modality,
        "successful": successful,
        "question": f"Question {attempt_id}",
        "signals": {
            "evaluation": {
                "score": {"overall": score},
                "dimensions": dimensions,
                "feedback": {"primaryFocus": weakness} if weakness else {},
            },
            # The missedLines signal's value, as coach history reports it.
            "missedLines": missed,
        },
    }


def recommendation(rows: list[dict]) -> tuple[str, dict]:
    attempts = flow_control.attempts_from_history(list(reversed(rows)))
    summary = flow_control.summarize(attempts)
    stage, _reason = flow_control.next_stage(attempts, summary)
    return stage, summary


def test_empty_history_starts_with_full_recall() -> None:
    stage, summary = recommendation([])
    assert stage == "recall"
    assert summary["phase"] == "establish"
    assert summary["proficiency"] == 0


@pytest.mark.parametrize(("modality", "stage"), [
    ("total-recall", "ghost"),
    ("ghost-rep", "microdrill"),
    ("mcq", "microdrill"),
    ("microdrill", "recall"),
])
def test_miss_remediates_in_the_existing_sequence(modality: str, stage: str) -> None:
    result, summary = recommendation([submission(modality, successful=False, score=40, missed=2)])
    assert result == stage
    assert summary["phase"] == "remediate"


def test_low_score_or_missed_lines_remediates_even_when_marked_successful() -> None:
    assert recommendation([submission("total-recall", score=60)])[0] == "ghost"
    assert recommendation([submission("mcq", missed=1)])[0] == "microdrill"
    # A sound recall with missed lines is repaired with a ghost rep; without them it moves on.
    assert recommendation([submission("total-recall", missed=2)])[0] == "ghost"
    assert recommendation([submission("total-recall")])[0] != "ghost"


def test_progresses_across_unproven_modalities_and_challenges() -> None:
    history = [submission("total-recall", attempt_id=1)]
    assert recommendation(history)[0] == "multiple-choice"
    history.append(submission("mcq", attempt_id=2))
    assert recommendation(history)[0] == "microdrill"
    history.append(submission("microdrill", attempt_id=3))
    assert recommendation(history)[0] == "recall"
    history.append(submission("total-recall", score=90, attempt_id=4))
    history.append(submission("microdrill", score=80, attempt_id=5))
    stage, summary = recommendation(history)
    assert summary["phase"] == "challenge"
    assert stage == "multiple-choice"


@pytest.mark.asyncio
async def test_service_reads_saved_history_and_returns_focus(monkeypatch) -> None:
    calls = []

    async def fetch(card_id, tags, limit):
        calls.append((card_id, tags, limit))
        unrelated = submission("mcq", score=100, attempt_id=2)
        unrelated["signals"]["flow"] = {"anchorCardId": "other-card"}
        return [unrelated, submission("total-recall", successful=False, score=40, weakness="Decision order")]

    monkeypatch.setattr(flow_control, "fetch_practice_history_entries", fetch)
    result = await flow_control.recommend(FlowControlRequest(anchorCardId="card-a", step=1, deckCardIds=["card-a", "card-b"]))
    assert result.stage == "ghost"
    assert result.focusSignal == "Decision order"
    assert result.generationContext.weaknessSummary.startswith("Decision order")
    assert result.evidenceCount == 1
    assert calls == [("card-a", [], 20)]


@pytest.mark.asyncio
async def test_service_merges_modalities_by_flow_anchor(monkeypatch) -> None:
    mcq = submission("mcq", successful=False, score=35, attempt_id=2)
    mcq["cardId"] = "generated-question-id"
    mcq["signals"]["flow"] = {"anchorCardId": "card-a"}

    async def fetch(_card_id, _tags, _limit):
        return [mcq, submission("total-recall", attempt_id=1)]

    monkeypatch.setattr(flow_control, "fetch_practice_history_entries", fetch)
    result = await flow_control.recommend(FlowControlRequest(anchorCardId="card-a", step=2))
    assert result.evidenceCount == 2
    assert result.mastery.modality["mcq"].attempts == 1
    assert result.stage == "microdrill"


@pytest.mark.asyncio
async def test_mastery_moves_to_next_uncompleted_card_and_loads_its_history(monkeypatch) -> None:
    mastered = [submission(modality, score=score, attempt_id=index + 1) for index, (modality, score) in enumerate(zip(
        ["total-recall", "mcq", "microdrill", "total-recall", "mcq", "total-recall"],
        [90, 91, 92, 94, 95, 96],
    ))]
    calls = []

    async def fetch(card_id, _tags, _limit):
        calls.append(card_id)
        return list(reversed(mastered)) if card_id == "card-a" else []

    monkeypatch.setattr(flow_control, "fetch_practice_history_entries", fetch)
    result = await flow_control.recommend(FlowControlRequest(
        anchorCardId="card-a", step=6, cycle=2,
        deckCardIds=["card-a", "card-b", "card-c"], completedAnchorIds=["card-b"],
    ))
    assert result.nextCardId == "card-c"
    assert result.stage == "recall"
    assert result.cycle == 3
    assert result.mastery.phase == "establish"
    assert result.generationContext.recentAttempts == []
    assert calls == ["card-a", "card-c"]


@pytest.mark.asyncio
async def test_abandoned_stuck_session_steers_flow_to_remediation(monkeypatch) -> None:
    prior_ghost = submission("ghost-rep", successful=True, score=95, attempt_id=1)
    prior_ghost["createdAt"] = "2026-12-18T02:49:00+00:00"

    async def fetch_history(_card_id, _tags, _limit):
        return [prior_ghost]

    async def fetch_sessions(_card_id, limit=8):
        return [{
            "id": 9,
            "card_id": "card-a",
            "outcome": "abandoned",
            "stuck_detected": True,
            "stuck_line_number": 5,
            "stuck_line_text": "return root.val == target",
            "stuck_reason": "abandoned_incomplete",
            "self_correction_count": 1,
            "coach_turn_count": 2,
            "submission_id": None,
            "started_at": "2026-12-18T02:51:00+00:00",
        }]

    monkeypatch.setattr(flow_control, "fetch_practice_history_entries", fetch_history)
    monkeypatch.setattr(flow_control.live_coach_session_repository, "fetch_recent_sessions_for_card", fetch_sessions)

    result = await flow_control.recommend(FlowControlRequest(anchorCardId="card-a", step=1))
    assert result.stage == "ghost"
    assert result.mastery.phase == "remediate"
    assert result.mastery.selfCorrections == 1
    assert any("line 5" in w and "return root.val == target" in w for w in result.mastery.weaknesses)
    assert "line 5" in result.generationContext.weaknessSummary
    assert result.focusSignal is not None and "line 5" in result.focusSignal


@pytest.mark.asyncio
async def test_self_correction_without_stuck_does_not_penalize_mastery(monkeypatch) -> None:
    recall = submission("total-recall", successful=True, score=92, attempt_id=1)
    recall["createdAt"] = "2026-12-18T02:55:00+00:00"

    async def fetch_history(_card_id, _tags, _limit):
        return [recall]

    async def fetch_sessions(_card_id, limit=8):
        return [{
            "id": 10,
            "card_id": "card-a",
            "outcome": "submitted",
            "stuck_detected": False,
            "stuck_line_number": None,
            "stuck_line_text": None,
            "stuck_reason": None,
            "self_correction_count": 2,
            "coach_turn_count": 1,
            "submission_id": 1,
            "started_at": "2026-12-18T02:54:00+00:00",
        }]

    monkeypatch.setattr(flow_control, "fetch_practice_history_entries", fetch_history)
    monkeypatch.setattr(flow_control.live_coach_session_repository, "fetch_recent_sessions_for_card", fetch_sessions)

    result = await flow_control.recommend(FlowControlRequest(anchorCardId="card-a", step=1))
    assert result.mastery.phase != "remediate"
    assert result.mastery.selfCorrections == 2
    assert result.stage != "ghost"
