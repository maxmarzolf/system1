"""Microdrills: generate one (:mod:`app.core.generator.microdrill`), store it, and serve it."""

from __future__ import annotations

from app.core.generator.microdrill import MicrodrillGenerator, microdrill_input
from app.core.taxonomy import algorithm_slug_for_tags
from app.models import FlowMicroDrillRequest, FlowMicroDrillResponse
from app.repositories import exercise_repository
from app.services import practice_availability
from app.services.question_generation import available_providers


async def generate_flow_micro_drill(body: FlowMicroDrillRequest) -> FlowMicroDrillResponse:
    """Generate a fill-in-the-blank drill and store it, so the answer is graded against the stored copy."""
    algorithm_slug = algorithm_slug_for_tags(body.tags)
    await practice_availability.require("microdrill", algorithm_slug)
    generated = await MicrodrillGenerator().generate(microdrill_input(body), available_providers(body.llmProvider))
    drill = generated.question
    item = await exercise_repository.insert_exercise(
        modality="microdrill", prompt=drill.prompt, reference=drill.solution, algorithm_slug=algorithm_slug,
        metadata={"template": drill.template, "answers": drill.answers, "language": drill.language,
                  "cardTitle": body.cardTitle, "focus": body.focus, "rep": body.rep},
        generation_trace=generated.trace,
    )
    return FlowMicroDrillResponse(id=item["id"], prompt=drill.prompt, template=drill.template, solution=drill.solution, language=drill.language)
