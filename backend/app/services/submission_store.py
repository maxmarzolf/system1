"""Persists a graded submission: the one write path for practice records.

The question it answered (stored first when it is new), the submission row, its evaluation
(``submission_evaluation``) and one ``submission_signal`` row per signal are written together (see
``attempts_repository.insert_submission_attempt_row``).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.contracts.evaluation import Evaluation
from app.contracts.submission import SubmissionRecord
from app.models import AttemptCreate
from app.repositories.attempts_repository import insert_submission_attempt_row
from app.services.contracts import AttemptSaveResult


def _contexts(body: AttemptCreate, *, modality: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The flow and modality facts the client sent with the answer (stored beside the evaluation)."""
    raw_signals = body.signals if isinstance(body.signals, dict) else {}
    flow = raw_signals.get("flow")
    modality_signals = raw_signals.get("modality")
    # Migration 0021 reserves these keys for historical values copied from removed columns.
    # A submitted modality context must not impersonate those database-owned facts.
    reserved = {"legacyCard", "legacyCorrectAnswer", "legacyProblemSlug"}
    submitted_modality = modality_signals if isinstance(modality_signals, dict) else {}
    return (
        flow if isinstance(flow, dict) and flow else None,
        {key: value for key, value in submitted_modality.items() if key not in reserved} | {"kind": modality},
    )


async def create_attempt(
    body: AttemptCreate,
    *,
    successful: bool,
    evaluation: Evaluation,
    record: SubmissionRecord | None,
) -> AttemptSaveResult:
    if record is None:
        raise ValueError("A graded submission needs its record (the question it answered).")
    now = datetime.now(tz=timezone.utc)
    modality = body.resolved_modality().value
    flow_context, modality_context = _contexts(body, modality=modality)
    row = await insert_submission_attempt_row(
        session_id=body.resolved_session_id(),
        card_id=body.generatedCardId,
        record=record,
        successful=successful,
        elapsed_ms=body.elapsedMs,
        evaluation=evaluation.to_stored(),
        flow_context=flow_context,
        modality_context=modality_context,
        interaction_id=body.interactionId,
        live_coach_used=body.liveCoachUsed,
        modality=modality,
        created_at=now,
    )

    return {"saved": True, "attemptId": row["id"] if row else None}
