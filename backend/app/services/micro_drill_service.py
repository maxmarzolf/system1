"""Microdrills: generate one (:mod:`app.core.generator.microdrill`), store it, and serve it.

The drill is stored so the answer is graded against the stored copy.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from app.core.generator import microdrill
from app.core.generator.types import GenerationError
from app.core.llm import call_llm_json_with, capture_llm_exchanges, llm_provider_available, resolve_available_llm_provider
from app.core.taxonomy import algorithm_slug_for_tags
from app.models import FlowMicroDrillRequest, FlowMicroDrillResponse
from app.repositories import exercise_repository
from app.services import practice_availability

PersistItem = Callable[..., Awaitable[exercise_repository.StoredExercise]]


class MicroDrillGenerationError(RuntimeError):
    pass


async def generate_flow_micro_drill(
    body: FlowMicroDrillRequest,
    persist: PersistItem | None = None,
) -> FlowMicroDrillResponse:
    """Generate a fill-in-the-blank drill and store it, so the answer is graded against the stored copy."""
    await practice_availability.require("microdrill", algorithm_slug_for_tags(body.tags))
    provider = resolve_available_llm_provider(body.llmProvider)
    if not llm_provider_available(provider):
        raise MicroDrillGenerationError("Configure a model provider to generate microdrills.")
    try:
        with capture_llm_exchanges() as exchanges:
            draft = await microdrill.generate(body, [provider], call_json=call_llm_json_with)
    except GenerationError as error:
        raise MicroDrillGenerationError(str(error)) from error
    except Exception as error:
        raise MicroDrillGenerationError("Microdrill generation failed. Try again.") from error
    metadata: dict[str, Any] = {"template": draft.template, "answers": draft.answers, "language": draft.language,
                                "cardTitle": body.cardTitle, "focus": body.focus, "rep": body.rep}
    item = await (persist or exercise_repository.insert_exercise)(
        modality="microdrill", prompt=draft.prompt, reference=draft.solution, metadata=metadata,
        generation_trace=list(exchanges), algorithm_slug=algorithm_slug_for_tags(body.tags),
    )
    return FlowMicroDrillResponse(id=item["id"], prompt=draft.prompt, template=draft.template, solution=draft.solution, language=draft.language)
