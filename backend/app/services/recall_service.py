"""Generated recall decks: generate each card (:mod:`app.core.generator.recall`), store it, and serve it.

A card no model could write becomes a template card, so a deck is never short.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass, replace
from typing import Any

from app.config import settings
from app.contracts.errors import GenerationError
from app.core.generator.base import Generated
from app.core.generator.inputs import GenerationInput, UserContext
from app.core.generator.recall import RecallGenerator, recall_inputs, template_card
from app.core.llm import LlmCall
from app.core.taxonomy import slugify
from app.models import SkillMapDrillsRequest, SkillMapNode
from app.repositories.unified_catalog_repository import upsert_generated_recall_question
from app.services import app_settings_service, history_service, practice_availability, target_adaptation_service
from app.services.contracts import PatternProgressSummary, SkillMapCardGenerationContext, SkillMapDrillPayload, SkillMapProgressSummary
from app.services.question_generation import available_providers

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Deck:
    question_type: str
    sources: list[GenerationInput[SkillMapNode]]
    providers: list[str]
    progress: SkillMapProgressSummary


def recall_call() -> LlmCall:
    """The generator's call settings with the timeout and temperature from the environment."""
    return replace(RecallGenerator.call, timeout_seconds=settings.coach_generator_timeout_seconds, temperature=settings.coach_generator_temperature)


async def _enabled_skill_map(body: SkillMapDrillsRequest) -> SkillMapDrillsRequest:
    """The request without switched-off algorithms; refused when every node it asked for is off."""
    available = await practice_availability.availability()
    if not available.disabled_algorithms:
        return body
    slug_of = await practice_availability.algorithm_slugs_by_name()

    def slug(node: SkillMapNode) -> str:
        return slug_of.get(node.algorithm.strip().lower(), "")

    nodes = [node for node in body.skillMap if available.algorithm_enabled(slug(node))]
    if body.skillMap and not nodes:
        practice_availability.ensure_enabled(available, algorithm_slug=slug(body.skillMap[0]))
    return body.model_copy(update={"skillMap": nodes})


def _learner(progress: PatternProgressSummary) -> UserContext:
    """What past answers say about one pattern. A pattern never practised is unknown, not zero."""
    if not progress.get("attemptCount"):
        return UserContext()
    weaknesses = [progress.get("latestPrimaryFocus", ""), *progress.get("repeatedErrorTags", [])]
    return UserContext(proficiency=round(progress.get("readiness", 0)), weaknessSummary="; ".join(filter(None, weaknesses)))


async def _prepare(body: SkillMapDrillsRequest) -> _Deck:
    body = await _enabled_skill_map(body)
    progress = await history_service.load_skill_map_generation_summary(body)
    specimen = (await app_settings_service.generation()).specimen.model_dump()
    learner = {slug: _learner(summary) for slug, summary in progress["patterns"].items()}
    try:
        providers = available_providers(body.llmProvider)
    except GenerationError:
        providers = []
    return _Deck(body.questionType, recall_inputs(body, specimen, learner), providers, progress)


async def _stored_cards(deck: _Deck) -> AsyncIterator[tuple[SkillMapDrillPayload, bool]]:
    """Each card once it is stored, in deck order, and whether a model wrote it."""

    async def stored(source: GenerationInput[SkillMapNode], result: Generated | GenerationError | None) -> tuple[SkillMapDrillPayload, bool]:
        by_model = isinstance(result, Generated)
        card = result.question if by_model else template_card(source)
        drill: SkillMapDrillPayload = {**card.model_dump(), "questionType": deck.question_type}
        await _store(drill, by_model, slugify(source.subject.algorithm), deck.progress)
        return drill, by_model

    if not deck.providers:
        for source in deck.sources:
            yield await stored(source, None)
        return
    async with aclosing(RecallGenerator().generate_many(deck.sources, deck.providers, call=recall_call())) as results:
        index = 0
        async for result in results:
            yield await stored(deck.sources[index], result)
            index += 1


async def _store(drill: SkillMapDrillPayload, by_model: bool, pattern_slug: str, progress: SkillMapProgressSummary) -> None:
    context: SkillMapCardGenerationContext = {
        "llmUsed": by_model,
        "historySummary": progress["overall"],
        "patternProgress": progress["patterns"].get(pattern_slug, {}),
        "templateTargets": drill["templateTargets"],
    }
    await upsert_generated_recall_question(
        card_id=drill["id"],
        question_type=drill["questionType"],
        title=drill["title"],
        difficulty=drill["difficulty"],
        prompt=drill["prompt"],
        solution=drill["templateTargets"]["algorithm"],
        missing=drill["missing"],
        hint=drill["hint"],
        tags=drill["tags"],
        generation_context_json=json.dumps(context),
    )


async def generate_recall_deck(body: SkillMapDrillsRequest) -> dict[str, Any]:
    """The whole deck at once. ``llmUsed`` says whether a model wrote any of it."""
    cards = [card async for card in _stored_cards(await _prepare(body))]
    drills = await target_adaptation_service.apply_learner_variants([drill for drill, _ in cards])
    return {"drills": drills, "llmUsed": any(by_model for _, by_model in cards)}


async def stream_recall_deck(body: SkillMapDrillsRequest) -> AsyncIterator[str]:
    """The deck as server-sent events, a ``drill`` each as it is ready, then ``done``. Refusals are raised before the stream starts."""
    return _events(await _prepare(body))


async def _events(deck: _Deck) -> AsyncIterator[str]:
    count, llm_used = 0, False
    try:
        async with aclosing(_stored_cards(deck)) as cards:
            async for drill, by_model in cards:
                yield _event("drill", {"index": count, "drill": drill, "total": len(deck.sources), "llmUsed": by_model})
                count, llm_used = count + 1, llm_used or by_model
    except Exception:
        logger.exception("Streaming a recall deck failed after %s cards.", count)
        yield _event("error", {"message": "The deck could not be finished. Try again."})
        return
    yield _event("done", {"count": count, "llmUsed": llm_used})


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"
