"""Microdrill generation: one fill-in-the-blank coding drill for a card."""

from __future__ import annotations

import ast
import re
import textwrap
from dataclasses import dataclass

from pydantic import BaseModel, Field

from app.contracts.coaching import FlowMicroDrillRequest
from app.core.generator.base import QuestionGenerator
from app.core.generator.inputs import CardSubject, GenerationInput, LearnerAttempt, UserContext
from app.core.generator.prompt import GeneratorPrompt
from app.core.llm import LlmCall

BLANK = re.compile(r"_{3,}")
MAX_TEMPLATE_LINES = 40

PROMPT = GeneratorPrompt(
    question=(
        "Write one small, self-contained fill-in-the-blank coding drill that reinforces the card in `subject`. "
        "The card's prompt and target are the anchor: drill the same skill, but vary the scenario."
    ),
    context=(
        "`learner.focusSummary` is what to work on. Use `learner.recentAttempts` and `learner.weaknessSummary` to repair the weakness "
        "that is still unresolved, and don't repeat a recent question. "
        "When `learner.phase` is challenge or mastered, make it harder with an edge case, a transfer case, a different constraint or a subtle bug, "
        "staying within the same card's skill. Otherwise keep the drill narrow and corrective."
    ),
    output=(
        "`template` is raw code without Markdown fences, under 30 lines. Mark each blank with exactly three underscores, and use 1 to 4 blanks; "
        "don't use triple underscores anywhere else. Blank out a whole name, expression or condition, never a bare operator. Each answer is only the text that replaces its blank, on one line, "
        "without any of the code before or after it. Filling the blanks with `answers`, in order, must give the complete correct solution. "
        "Don't put the answers in `prompt`."
    ),
)


class MicrodrillReply(BaseModel):
    prompt: str = Field(min_length=1, description="The task, in a sentence or two")
    language: str = Field(default="python")
    template: str = Field(min_length=1, description="The code, with a blank for each answer")
    answers: list[str] = Field(min_length=1, max_length=4, description="One per blank, in order")


@dataclass(frozen=True)
class Microdrill:
    prompt: str
    template: str
    answers: list[str]
    solution: str
    language: str


def _parses(code: str) -> bool:
    try:
        ast.parse(textwrap.dedent(code))
    except SyntaxError:
        return False
    return True


class MicrodrillGenerator(QuestionGenerator[CardSubject, MicrodrillReply, Microdrill]):
    label = "microdrill"
    prompt = PROMPT
    reply_model = MicrodrillReply
    call = LlmCall(max_tokens=1800, timeout_seconds=45, temperature=0.7)

    def build(self, reply: MicrodrillReply, source: GenerationInput[CardSubject]) -> Microdrill | None:
        template, answers = reply.template.rstrip("\r\n"), reply.answers
        if (
            not reply.prompt.strip()
            or len(BLANK.findall(template)) != len(answers)
            or "```" in template or len(template.splitlines()) > MAX_TEMPLATE_LINES
            or any(not answer.strip() or "\n" in answer or "\r" in answer for answer in answers)
        ):
            return None
        replacements = iter(answers)
        solution = BLANK.sub(lambda _: next(replacements), template)
        language = reply.language.strip() or "python"
        if language.lower() == "python" and not _parses(solution):
            return None
        return Microdrill(reply.prompt.strip(), template, answers, solution, language)


def microdrill_input(request: FlowMicroDrillRequest) -> GenerationInput[CardSubject]:
    return GenerationInput(
        subject=CardSubject(title=request.cardTitle, prompt=request.prompt, target=request.target),
        task={"rep": request.rep},
        user=UserContext(
            phase=request.phase,
            proficiency=request.proficiency,
            focusSummary=request.focus,
            weaknessSummary=request.weaknessSummary,
            recentAttempts=[LearnerAttempt(**attempt.model_dump(mode="json")) for attempt in request.recentAttempts],
        ),
    )
