"""The one write path for practice answers: grade through the pipeline, then store."""

from __future__ import annotations

from typing import Any

from app.core.llm import capture_llm_exchanges
from app.models import AttemptCreate
from app.repositories import unified_catalog_repository
from app.services import submission_store, target_adaptation_service
from app.services.evaluation import pipeline


async def _canonical_reference(body: AttemptCreate, fallback: str | None) -> str | None:
    try:
        source = await unified_catalog_repository.fetch_recall_question_for_cards([body.generatedCardId, body.cardId])
    except (AssertionError, Exception):
        source = None
    if source and source.get("target"):
        return str(source["target"]).strip()
    return fallback


async def _maybe_persist_learner_variant(body: AttemptCreate, *, successful: bool, fallback_reference: str | None) -> None:
    if not successful:
        return
    modality = body.resolved_modality().value
    card_id = body.generatedCardId or body.cardId
    if modality == "total-recall":
        canonical = await _canonical_reference(body, fallback_reference)
        await target_adaptation_service.persist_verified_variant(
            card_id=card_id,
            canonical_reference=canonical,
            verified_code=body.userAnswer,
            modality=modality,
        )
    elif modality == "ghost-rep":
        # A targeted ghost rep only submits the missed lines, so prefer the full adapted target
        # the learner just completed; fall back to a full-program ghost submission if present.
        verified = body.adaptedTarget or body.userAnswer
        canonical = await _canonical_reference(body, None)
        await target_adaptation_service.persist_verified_variant(
            card_id=card_id,
            canonical_reference=canonical,
            verified_code=verified,
            modality=modality,
        )


async def create_submission(body: AttemptCreate) -> dict[str, Any]:
    # Every LLM call made while grading (the feedback writer) is recorded with the evaluation.
    with capture_llm_exchanges() as exchanges:
        outcome = await pipeline.evaluate(body)
    if exchanges:
        outcome.evaluation.llmTrace = list(exchanges)
    saved = await submission_store.create_attempt(
        body,
        successful=outcome.successful,
        evaluation=outcome.evaluation,
        record=outcome.record,
    )
    fallback_ref = (
        outcome.record.code_question.target
        if outcome.record and outcome.record.code_question
        else None
    )
    await _maybe_persist_learner_variant(body, successful=outcome.successful, fallback_reference=fallback_ref)
    return {
        **saved,
        "successful": outcome.successful,
        "evaluation": outcome.evaluation.to_stored(),
        "feedbackUnavailable": outcome.feedback_unavailable,
    }
