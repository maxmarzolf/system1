"""Sliding Window Ladder: generate a rung (:mod:`app.core.generator.ladder`), store it, and serve it.

The question is stored so the answer is graded against the stored copy.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from app.core.generator import ladder
from app.core.generator.types import GenerationError
from app.core.llm import call_llm_json_with, capture_llm_exchanges, llm_provider_available, resolve_available_llm_provider
from app.models import SlidingWindowLadderRequest, SlidingWindowLadderResponse
from app.repositories import exercise_repository
from app.services import practice_availability

PersistItem = Callable[..., Awaitable[exercise_repository.StoredExercise]]


class LadderGenerationError(RuntimeError):
    pass


async def generate_ladder_question(
    body: SlidingWindowLadderRequest,
    persist: PersistItem | None = None,
) -> SlidingWindowLadderResponse:
    """Generate one rung and store it, so the answer is graded against the stored copy."""
    await practice_availability.require("ladder", "sliding-window")
    provider = resolve_available_llm_provider(body.llmProvider)
    if not llm_provider_available(provider):
        raise LadderGenerationError("Configure a model provider to generate Ladder questions.")
    try:
        with capture_llm_exchanges() as exchanges:
            draft = await ladder.generate(body, [provider], call_json=call_llm_json_with)
    except GenerationError as error:
        raise LadderGenerationError(str(error)) from error
    except Exception as error:
        raise LadderGenerationError("Ladder question generation failed. Try again.") from error
    item = await (persist or exercise_repository.insert_exercise)(
        modality="ladder", prompt=draft.question, reference=draft.solution, algorithm_slug="sliding-window",
        metadata={"starterCode": draft.starter_code, "technique": body.technique, "rungIndex": body.rungIndex, "rungTitle": draft.rung_title,
                  "rep": body.rep, "cardTitle": body.cardTitle, "language": "python"},
        generation_trace=list(exchanges),
    )
    return SlidingWindowLadderResponse(
        id=item["id"], rungTitle=draft.rung_title, question=draft.question, starterCode=draft.starter_code, solution=draft.solution
    )
