"""Microdrill generation: one fill-in-the-blank coding drill for a card.

Everything about asking the model for a microdrill lives here: the prompt text (:data:`PIECES`),
the payload, the call settings and the check on the reply (:func:`parse`). Storing the drill
and the API response stay in :mod:`app.services.micro_drill_service`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.contracts.coaching import FlowMicroDrillRequest
from app.core.generator import common
from app.core.generator.prompt_pieces import Pieces, render
from app.core.generator.types import GenerationError
from app.core.llm import CallJson, LlmCall, call_llm_json_with, complete_json_with_fallback

PIECES: Pieces = {
    **common.PIECES,
    "role": "Create one self-contained coding reinforcement microdrill based on the supplied card and focus.",
    "anchor": "The card prompt and target are the immutable anchor.",
    "learner": "Use recentAttempts and weaknessSummary to repair the learner's unresolved weakness without repeating a recent task.",
    "difficulty": (
        "When phase is challenge or mastered, increase difficulty with an edge case, transfer case, alternative constraint, "
        "or subtle bug inside the same card space. Otherwise keep the drill narrow and corrective."
    ),
    "variety": "Vary the scenario while preserving the core skill.",
    "shape": (
        "Return strict JSON with prompt (a short task, no answers), language, template (raw code, no fences), and answers "
        "(an ordered array of strings, one per blank)."
    ),
    "blanks": (
        "Use exactly three underscores for each blank, and 1-4 blanks total. Each answer must fit on one line. "
        "Keep the template under 30 lines. Replacing blanks in order with answers must produce the correct complete solution. "
        "Do not use triple underscores anywhere else."
    ),
    "no-explanation": "No explanation field.",
}
PROMPT_KEYS = (
    "role", "common.data-guard", "anchor", "learner", "difficulty", "variety", "shape", "blanks", "common.pep8", "no-explanation",
)

CALL = LlmCall(max_tokens=1800, timeout_seconds=45, temperature=0.7)
RETRY_DELAYS_SECONDS: tuple[float, ...] = (0.4, 0.8)
BLANK = re.compile(r"_{3,}")


@dataclass(frozen=True)
class MicrodrillDraft:
    prompt: str
    template: str
    answers: list[str]
    solution: str
    language: str


def system_prompt(_request: FlowMicroDrillRequest) -> str:
    return render(PIECES, PROMPT_KEYS)


def payload(request: FlowMicroDrillRequest) -> dict[str, Any]:
    return request.model_dump(exclude={"tags"})


def parse(reply: Any) -> MicrodrillDraft | None:
    """The reply as a drill, or ``None`` if it can't be used: wrong blanks, fences, multi-line answers."""
    if not isinstance(reply, dict):
        return None
    template, answers, task = reply.get("template", ""), reply.get("answers", []), reply.get("prompt", "")
    if (
        not isinstance(template, str) or not isinstance(task, str) or not task.strip()
        or not isinstance(answers, list) or not 1 <= len(answers) <= 4
        or len(BLANK.findall(template)) != len(answers)
        or "```" in template or len(template.splitlines()) > 40
        or any(not isinstance(answer, str) or not answer.strip() or "\n" in answer or "\r" in answer for answer in answers)
    ):
        return None
    template = template.rstrip("\r\n")
    replacements = iter(answers)
    solution = BLANK.sub(lambda _: next(replacements), template)
    return MicrodrillDraft(
        prompt=task.strip(), template=template, answers=[str(answer) for answer in answers], solution=solution,
        language=str(reply.get("language") or "python"),
    )


async def generate(
    request: FlowMicroDrillRequest, providers: Sequence[str], *, call_json: CallJson = call_llm_json_with
) -> MicrodrillDraft:
    """A usable drill, retrying and then trying the next provider; :class:`GenerationError` if none."""
    outcome = await complete_json_with_fallback(
        system_prompt(request), payload(request), providers, CALL, parse,
        call_json=call_json, retry_delays_seconds=RETRY_DELAYS_SECONDS, label="Microdrill generation",
    )
    if outcome is None:
        raise GenerationError("The generated microdrill was incomplete. Try again.")
    return outcome[0]
