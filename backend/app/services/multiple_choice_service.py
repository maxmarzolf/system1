"""MCQ sets: generate one (:mod:`app.core.generator.mcq`), store it, and serve the stored questions."""

from __future__ import annotations

import logging
from contextlib import aclosing
from dataclasses import replace
from datetime import datetime, timezone

from app.config import settings
from app.contracts.errors import GenerationError, LlmUnavailableError, provider_label
from app.core.generator.base import Generated
from app.core.generator.mcq import McqGenerator, mcq_inputs
from app.core.llm import LlmCall, resolve_llm_provider
from app.core.taxonomy import algorithm_slug_for_tags
from app.models import MultipleChoiceCard, MultipleChoiceDrillsRequest, MultipleChoiceDrillsResponse
from app.repositories.coach_repository import insert_generated_multiple_choice_question_rows
from app.services import app_settings_service, practice_availability
from app.services.question_generation import available_providers

logger = logging.getLogger(__name__)


def _unavailable(code: str, message: str, provider: str, api_error_code: str) -> LlmUnavailableError:
    return LlmUnavailableError(code=code, message=message, provider=provider, api_error_code=api_error_code)


def mcq_call(generation: app_settings_service.GenerationSettingsModel) -> LlmCall:
    """The generator's call settings with the timeout and the MCQ models set on /admin
    (defaulting to the ``COACH_MCQ_*_MODEL`` environment settings)."""
    return replace(McqGenerator.call, timeout_seconds=settings.coach_generator_timeout_seconds, models=generation.mcqModels.model_dump())


async def generate_multiple_choice_drills(body: MultipleChoiceDrillsRequest) -> MultipleChoiceDrillsResponse:
    """Generate a set and store it; the set fails if any question does."""
    await practice_availability.require("mcq", algorithm_slug_for_tags(body.specimen.tags))
    requested = resolve_llm_provider(body.llmProvider)
    try:
        providers = available_providers(body.llmProvider)
    except GenerationError as error:
        raise _unavailable(
            "mcq_generation_missing_api_key",
            f"Multiple choice questions cannot be generated at this time. No API key is configured for {provider_label(requested)}.",
            requested, "provider_auth_error",
        ) from error
    call = mcq_call(await app_settings_service.generation())
    generated: list[Generated[MultipleChoiceCard]] = []
    async with aclosing(McqGenerator().generate_many(mcq_inputs(body), providers, call=call)) as results:
        async for result in results:
            if isinstance(result, GenerationError):
                raise _unavailable(
                    "mcq_generation_no_response",
                    f"Multiple choice questions cannot be generated at this time. No valid response from {provider_label(providers[0])}.",
                    providers[0], "provider_empty_response",
                ) from result
            generated.append(result)
    try:
        cards = await _store(generated)
    except Exception as error:
        # An unsaved question could not be graded, so the set isn't served.
        logger.warning("Saving generated multiple-choice questions failed: %s", error)
        raise _unavailable(
            "mcq_generation_persist_failed", "Multiple choice questions cannot be saved at this time.", providers[0], "persist_failed"
        ) from error
    return MultipleChoiceDrillsResponse(drills=cards, llmUsed=True)


async def _store(generated: list[Generated[MultipleChoiceCard]]) -> list[MultipleChoiceCard]:
    """Store the questions and return them as stored: a question that matches an earlier one takes
    that row's id and choice order, which is what its answer is graded against."""
    cards = [result.question for result in generated]
    rows = await insert_generated_multiple_choice_question_rows(
        questions=[card.model_dump() for card in cards],
        algorithm_slugs=[algorithm_slug_for_tags(card.tags) or None for card in cards],
        created_at=datetime.now(tz=timezone.utc),
        generation_traces=[result.trace for result in generated],
    )
    return [
        MultipleChoiceCard.model_validate({**card.model_dump(), **{key: row[key] for key in ("id", "choices", "correctChoiceId")}}) if row else card
        for card, row in zip(cards, rows, strict=True)
    ]
