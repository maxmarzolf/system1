"""Sliding Window Ladder: generate a rung (:mod:`app.core.generator.ladder`), store it, and serve it."""

from __future__ import annotations

from app.core.generator.ladder import LadderGenerator, ladder_input
from app.models import SlidingWindowLadderRequest, SlidingWindowLadderResponse
from app.repositories import exercise_repository
from app.services import practice_availability
from app.services.question_generation import available_providers


async def generate_ladder_question(body: SlidingWindowLadderRequest) -> SlidingWindowLadderResponse:
    """Generate one rung and store it, so the answer is graded against the stored copy."""
    await practice_availability.require("ladder", "sliding-window")
    generated = await LadderGenerator().generate(ladder_input(body), available_providers(body.llmProvider))
    rung = generated.question
    item = await exercise_repository.insert_exercise(
        modality="ladder", prompt=rung.question, reference=rung.solution, algorithm_slug="sliding-window",
        metadata={"starterCode": rung.starter_code, "technique": body.technique, "rungIndex": body.rungIndex, "rungTitle": rung.rung_title,
                  "rep": body.rep, "cardTitle": body.cardTitle, "language": "python"},
        generation_trace=generated.trace,
    )
    return SlidingWindowLadderResponse(
        id=item["id"], rungTitle=rung.rung_title, question=rung.question, starterCode=rung.starter_code, solution=rung.solution
    )
