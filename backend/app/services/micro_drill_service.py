from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.llm import call_llm_json, capture_llm_exchanges, llm_provider_available, resolve_available_llm_provider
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
    prompt = (
        "Create one self-contained coding reinforcement microdrill based on the supplied card and focus. "
        "The card prompt and target are the immutable anchor. Use recentAttempts and weaknessSummary to repair the learner's unresolved weakness without repeating a recent task. "
        "When phase is challenge or mastered, increase difficulty with an edge case, transfer case, alternative constraint, or subtle bug inside the same card space. "
        "Otherwise keep the drill narrow and corrective. Vary the scenario while preserving the core skill. Return strict JSON with "
        "prompt (a short task, no answers), language, template (raw code, no fences), and answers "
        "(an ordered array of strings, one per blank). Use exactly three underscores for each blank, "
        "and 1-4 blanks total. Each answer must fit on one line. Keep the template under 30 lines. "
        "Replacing blanks in order with answers must produce the correct complete solution. "
        "Do not use triple underscores anywhere else. No explanation field."
    )
    try:
        with capture_llm_exchanges() as exchanges:
            result = await asyncio.to_thread(call_llm_json, prompt, body.model_dump(exclude={"tags"}), provider, 1800, 45, 0.7)
    except Exception as error:
        raise MicroDrillGenerationError("Microdrill generation failed. Try again.") from error
    if not isinstance(result, dict):
        raise MicroDrillGenerationError("Microdrill generation returned no result. Try again.")
    template = result.get("template", "")
    answers = result.get("answers", [])
    task = result.get("prompt", "")
    if (
        not isinstance(template, str) or not isinstance(task, str) or not task.strip()
        or not isinstance(answers, list) or not 1 <= len(answers) <= 4
        or len(re.findall(r"_{3,}", template)) != len(answers)
        or "```" in template or len(template.splitlines()) > 40
        or any(not isinstance(answer, str) or not answer.strip() or "\n" in answer or "\r" in answer for answer in answers)
    ):
        raise MicroDrillGenerationError("The generated microdrill was incomplete. Try again.")
    template = template.rstrip("\r\n")
    replacements = iter(answers)
    solution = re.sub(r"_{3,}", lambda _: next(replacements), template)
    language = str(result.get("language") or "python")
    metadata: dict[str, Any] = {"template": template, "answers": [str(answer) for answer in answers], "language": language,
                                "cardTitle": body.cardTitle, "focus": body.focus, "rep": body.rep}
    item = await (persist or exercise_repository.insert_exercise)(
        modality="microdrill", prompt=task.strip(), reference=solution, metadata=metadata,
        generation_trace=list(exchanges), algorithm_slug=algorithm_slug_for_tags(body.tags),
    )
    return FlowMicroDrillResponse(id=item["id"], prompt=task.strip(), template=template, solution=solution, language=language)
