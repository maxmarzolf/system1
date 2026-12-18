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
from app.repositories import live_coach_session_repository
from app.repositories.attempts_repository import insert_submission_attempt_row
from app.services.contracts import AttemptSaveResult


def _flow_context(body: AttemptCreate) -> dict[str, Any] | None:
    """The flow context the client sent with the answer (anchor card, run, stage…), or None outside a flow.
    Anything else in ``signals`` (older clients' modality facts) is ignored: the server derives it."""
    raw_signals = body.signals if isinstance(body.signals, dict) else {}
    flow = raw_signals.get("flow")
    return flow if isinstance(flow, dict) and flow else None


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
    row = await insert_submission_attempt_row(
        card_id=body.generatedCardId,
        record=record,
        successful=successful,
        evaluation=evaluation.to_stored(),
        flow_context=_flow_context(body),
        live_coach_used=body.liveCoachUsed,
        modality=modality,
        created_at=now,
    )

    attempt_id = int(row["id"]) if row and row.get("id") is not None else None
    if body.liveCoachSessionId and attempt_id is not None:
        await live_coach_session_repository.link_submission(body.liveCoachSessionId, attempt_id)

    return {"saved": True, "attemptId": attempt_id}
