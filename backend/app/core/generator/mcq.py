"""MCQ generation: one multiple-choice question about a card."""

from __future__ import annotations

import random
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from app.contracts.coaching import MultipleChoiceCard, MultipleChoiceChoice, MultipleChoiceDrillsRequest, MultipleChoiceSpecimenFocus
from app.core.generator.base import QuestionGenerator
from app.core.generator.code_style import normalize_python_markdown_display
from app.core.generator.inputs import CardSubject, GenerationInput, LearnerAttempt, UserContext
from app.core.generator.prompt import GeneratorPrompt
from app.core.llm import LlmCall
from app.core.taxonomy import slugify

ChoiceId = Literal["A", "B", "C", "D"]
CHOICE_IDS: tuple[ChoiceId, ...] = ("A", "B", "C", "D")

# The questions of a set are written in parallel, so each gets its own angle to keep them apart.
QUESTION_ANGLES = (
    "the invariant the code maintains",
    "a boundary or edge case",
    "a state update or loop decision",
    "a common implementation bug and how to repair it",
    "complexity, or a tradeoff against an adjacent approach",
)

PROMPT = GeneratorPrompt(
    question=(
        "Write one multiple-choice question about why the code in `subject.target` works: its invariant, state variables, loop or branch decisions, "
        "boundary handling, or a likely implementation mistake. Test the angle in `task.angle`; other questions cover the other angles. "
        "Match `task.difficulty`, and use `task.seed` to vary the wording and scenario between sets. "
        "Prefer showing a short Python snippet when it makes the idea concrete; about one question in four can be purely conceptual. "
        "Make the wrong choices plausible: common code-level mistakes, or what would be right for a neighbouring pattern."
    ),
    context=(
        "The card in `subject` is the source of truth. Don't drift into other problems or general trivia about the pattern. "
        "When there are `learner.missedLines`, make them the target, seen from the angle in `task.angle`: why a line exists, what bug the learner's version causes, how to repair it, or what invariant it protects. "
        "Use `learner.recentAttempts` and `learner.weaknessSummary`, which span every way they practise, to address the most persistent weakness without repeating a recent question. "
        "When `learner.phase` is challenge or mastered, raise the challenge with an edge case, transfer case, competing invariant, tradeoff or subtle bug in the same card. "
        "When it is remediate, stay narrow and corrective."
    ),
    output=(
        "Exactly one choice is correct: before replying, check that each other choice is false, not just a weaker answer. Put Python snippets in ```python fences, at most 4 short lines in `question` and one short line in each of the `choices`. "
        "`explanation` says why the answer is right in one or two sentences; don't refer to choices by letter, because they are shuffled."
    ),
)


class McqReplyChoice(BaseModel):
    id: ChoiceId
    text: str = Field(min_length=1)


class McqReply(BaseModel):
    title: str = Field(min_length=1, description="Short, pattern first")
    skill: str = Field(min_length=1, description="The one technique or decision it tests, in two to four words, like \"shrinking the window\"")
    question: str = Field(min_length=1)
    choices: list[McqReplyChoice] = Field(min_length=4, max_length=4)
    correctChoiceId: ChoiceId
    explanation: str = Field(min_length=1)


class McqGenerator(QuestionGenerator[CardSubject, McqReply, MultipleChoiceCard]):
    label = "multiple-choice question"
    prompt = PROMPT
    reply_model = McqReply
    call = LlmCall(max_tokens=1200, timeout_seconds=60, temperature=0.7)

    def build(self, reply: McqReply, source: GenerationInput[CardSubject]) -> MultipleChoiceCard | None:
        text_of = {choice.id: normalize_python_markdown_display(choice.text) for choice in reply.choices}
        question = normalize_python_markdown_display(reply.question)
        explanation = normalize_python_markdown_display(reply.explanation)
        # Four different choices with four different labels, or the answer would be ambiguous.
        if len(set(text_of.values())) != len(CHOICE_IDS) or not all((question, explanation, *text_of.values())):
            return None
        # Models favour some positions for the right answer, so the order is ours.
        order = random.sample(CHOICE_IDS, len(CHOICE_IDS))
        algorithm = source.subject.algorithm or "Algorithm"
        tags = ["skill-map", "skill-map-mcq", slugify(algorithm), slugify(reply.skill)]
        return MultipleChoiceCard(
            id=f"mcq-{datetime.now(tz=timezone.utc):%Y%m%d%H%M%S%f}-{random.randrange(10_000):04}",
            title=reply.title.strip(),
            algorithm=algorithm,
            skill=reply.skill.strip(),
            difficulty=source.task["difficulty"],
            question=question,
            choices=[MultipleChoiceChoice(id=label, text=text_of[original]) for label, original in zip(CHOICE_IDS, order)],
            correctChoiceId=CHOICE_IDS[order.index(reply.correctChoiceId)],
            explanation=explanation,
            tags=list(dict.fromkeys(tag for tag in tags if tag)),
        )


def mcq_inputs(request: MultipleChoiceDrillsRequest) -> list[GenerationInput[CardSubject]]:
    """One input per question of the set, each from a different angle."""
    card, focus = request.specimen, request.specimen.focus or MultipleChoiceSpecimenFocus()
    subject = CardSubject(title=card.cardTitle, prompt=card.prompt, target=card.target, algorithm=card.algorithm)
    user = UserContext(
        phase=focus.phase,
        proficiency=focus.proficiency if request.specimen.focus else None,
        focusSummary=focus.focusSummary,
        weaknessSummary=focus.weaknessSummary,
        missedLines=focus.missedLines,
        recentAttempts=[LearnerAttempt(**attempt.model_dump(mode="json")) for attempt in focus.recentAttempts],
    )
    difficulty = "Hard" if request.difficulty.strip().lower() in {"hard", "difficult"} else "Med."
    seed = random.randrange(1_000_000)
    return [
        GenerationInput(subject, {"angle": QUESTION_ANGLES[index % len(QUESTION_ANGLES)], "difficulty": difficulty, "seed": f"{seed}-{index + 1}"}, user)
        for index in range(request.count)
    ]
