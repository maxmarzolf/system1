"""Total recall card generation: one function to memorise for a skill-map entry.

Its helpers are :mod:`prompts` (the card's prompt and prompt detail), :mod:`inline_notes`,
:mod:`code_style` and :mod:`text`.
"""

from __future__ import annotations

import ast
import random
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.config import settings
from app.contracts.coaching import SkillMapDrillsRequest, SkillMapNode
from app.core.generator.base import QuestionGenerator
from app.core.generator.code_style import apply_specimen_tuning_to_target, normalize_specimen_tuning
from app.core.generator.inline_notes import inline_template_target, normalize_inline_template_target
from app.core.generator.inputs import GenerationInput, UserContext
from app.core.generator.prompt import GeneratorPrompt
from app.core.generator.prompts import plain_english_prompt_detail, recall_prompt
from app.core.generator.text import question_slug
from app.core.llm import LlmCall
from app.core.taxonomy import algorithm_slug, slugify

MISSING = "{{missing}}"
Difficulty = Literal["Easy", "Med.", "Hard"]

PROMPT = GeneratorPrompt(
    question=(
        "Write one recall card: a short, complete Python function the learner will memorise and type from memory. "
        "It teaches one reusable LeetCode move from the pattern in `subject.algorithm`: the first of `subject.skills`, not a story problem. "
        "When `subject.questionTitle` is set, write the card for that exact problem; the pattern is then its core shape, and the skills are hints. "
        "Keep the code short enough to memorise but realistic enough to reuse in a senior-level interview. "
        "Use `task.seed` to vary the snippet between decks. "
        "Follow `task.codeStyle`. typeHints: omit leaves out type hints and return annotations; include adds simple ones to parameters and returns. "
        "comments: omit means no comments; brief allows at most two, only to clarify an invariant. "
        "variableNames: readable means names like queue, output, neighbor and val; concise means conventional short names like l, r and cnt; "
        "descriptive means explicit names like best_length."
    ),
    context=(
        "`learner` is how they are doing with this pattern. When `learner.weaknessSummary` is set, choose code and a `missing` line that practise it. "
        "When `learner.proficiency` (0 to 100) is low, write the simplest standard form of the move; when it is high, a more realistic one."
    ),
    output=(
        "`solution` is the complete working code with every line written out, including the one in `missing`. "
        "Keep its indentation in the JSON string: four spaces for each level, so a line inside a loop inside a function starts with eight. "
        "`missing` is one whole line copied exactly from `solution`: the line that carries the key decision. It must appear only once in `solution`. "
        "`prompt` says why the pattern helps and then names the key move, like \"Exploit sorted data; discard half each step.\", "
        "in at most `task.maxPromptWords` words. `hint` points at the idea without giving the code away. No Markdown fences."
    ),
)


class RecallReply(BaseModel):
    title: str = Field(min_length=1, description="Short, pattern first")
    difficulty: Difficulty
    prompt: str = Field(min_length=1)
    solution: str = Field(min_length=1)
    missing: str = Field(min_length=1)
    hint: str = ""


class RecallCard(BaseModel):
    id: str
    title: str
    difficulty: Difficulty
    prompt: str
    # The code to recall (``algorithm``) and the same code with a note on each line (``inline``).
    templateTargets: dict[str, str]
    # The code with :data:`MISSING` where the ``missing`` line goes.
    solution: str
    missing: str
    hint: str
    tags: list[str]
    plainEnglishPromptDetail: dict[str, Any]


def _with_placeholder(solution: str, missing: str) -> str | None:
    """The solution with its ``missing`` line replaced by :data:`MISSING`, keeping the indentation;
    ``None`` unless exactly one line of it is that code."""
    if solution.count(MISSING) == 1 and missing:
        return solution  # the model placed it itself
    lines = solution.split("\n")
    matches = [index for index, line in enumerate(lines) if missing and line.strip() == missing]
    if len(matches) != 1:
        return None
    line = lines[matches[0]]
    lines[matches[0]] = line[: len(line) - len(line.lstrip())] + MISSING
    return "\n".join(lines)


def _parses(code: str) -> bool:
    try:
        ast.parse(code)
    except SyntaxError:
        return False
    return True


def _card(
    source: GenerationInput[SkillMapNode], *, title: str, difficulty: Difficulty, prompt: str, solution: str, missing: str, hint: str
) -> RecallCard:
    """A card for the skill-map entry, with everything the server derives: tags, targets and prompt detail."""
    node = source.subject
    pattern_slug, family = slugify(node.algorithm), algorithm_slug(node.algorithm)
    question_title = node.questionTitle.strip()
    title = question_title or title
    target = apply_specimen_tuning_to_target(solution.replace(MISSING, missing).strip(), source.task["codeStyle"])
    inline = normalize_inline_template_target(family, inline_template_target(family, target))
    prompt = recall_prompt(node.algorithm, prompt, target, settings.coach_generator_prompt_max_chars)
    tags = ["skill-map", pattern_slug, node.playlistSlug.strip(), question_slug(question_title) if question_title else ""]
    return RecallCard(
        id=f"skill-map-{datetime.now(tz=timezone.utc):%Y%m%d%H%M%S%f}-{random.randrange(10_000):04}",
        title=title,
        difficulty=difficulty,
        prompt=prompt,
        templateTargets={"algorithm": target, "inline": inline},
        solution=solution,
        missing=missing,
        hint=hint,
        tags=list(dict.fromkeys(tag for tag in tags if tag)),
        plainEnglishPromptDetail=plain_english_prompt_detail(node.algorithm, _first_skill(node)),
    )


def _first_skill(node: SkillMapNode) -> str:
    return next((skill.strip() for skill in node.skills if skill.strip()), "core method")


class RecallGenerator(QuestionGenerator[SkillMapNode, RecallReply, RecallCard]):
    label = "recall card"
    prompt = PROMPT
    reply_model = RecallReply
    call = LlmCall(max_tokens=1500, timeout_seconds=90, temperature=0.7)

    def build(self, reply: RecallReply, source: GenerationInput[SkillMapNode]) -> RecallCard | None:
        missing = reply.missing.strip()
        solution = _with_placeholder(reply.solution.strip(), missing)
        if solution is None or "```" in solution or not _parses(solution.replace(MISSING, missing)):
            return None
        return _card(
            source, title=reply.title.strip(), difficulty=reply.difficulty, prompt=reply.prompt, solution=solution, missing=missing,
            hint=reply.hint.strip(),
        )


def template_card(source: GenerationInput[SkillMapNode]) -> RecallCard:
    """A plain loop to recall, for when no model could write a card for this entry."""
    pattern, skill = source.subject.algorithm, _first_skill(source.subject)
    function = (slugify(pattern) or "pattern").replace("-", "_")
    return _card(
        source,
        title=f"Skill Map - {pattern.title()}: {skill.title()}",
        difficulty="Med.",
        prompt="",
        solution=f"def {function}_template(nums):\n    result = []\n    for value in nums:\n        {MISSING}\n    return result",
        missing="result.append(value)",
        hint=f"Focus on reproducing the reusable {pattern.lower()} scaffold from memory.",
    )


def recall_inputs(
    request: SkillMapDrillsRequest, code_style: Mapping[str, str], learner: Mapping[str, UserContext]
) -> list[GenerationInput[SkillMapNode]]:
    """One input per skill-map entry. ``learner`` is keyed by pattern slug.

    A playlist keeps its order; any other deck is shuffled, and so are the skills of each entry."""
    nodes = list(request.skillMap[: request.count])
    if not request.questionType.startswith("playlist:"):
        nodes = [node.model_copy(update={"skills": random.sample(node.skills, len(node.skills))}) for node in random.sample(nodes, len(nodes))]
    style = normalize_specimen_tuning(code_style)
    seed = random.randrange(1_000_000)
    return [
        GenerationInput(
            node,
            {"codeStyle": style, "maxPromptWords": settings.coach_generator_prompt_words, "seed": f"{seed}-{index + 1}"},
            learner.get(slugify(node.algorithm), UserContext()),
        )
        for index, node in enumerate(nodes)
    ]
