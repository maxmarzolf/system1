"""What every question generator does the same way, checked against each of them."""

from __future__ import annotations

import asyncio
import json
import re

import pytest

from app.contracts.coaching import FlowMicroDrillRequest, MultipleChoiceDrillsRequest, SlidingWindowLadderRequest
from app.contracts.errors import GenerationError
from app.core.generator import base
from app.core.generator.base import Generated, QuestionGenerator
from app.core.generator.inputs import CardSubject, GenerationInput, UserContext
from app.core.generator.ladder import LadderGenerator, ladder_input
from app.core.generator.mcq import McqGenerator, mcq_inputs
from app.core.generator.microdrill import MicrodrillGenerator, microdrill_input
from app.core.generator.prompt import CODE_STYLE, PAYLOAD_GUIDE, RETRY_NOTE, GeneratorPrompt, reply_schema

DRILL = {"prompt": "Update the total.", "template": "total = ___ + ___\n", "answers": ["total", "value"]}
RUNG = {
    "question": "Add a key to counts.",
    "starterCode": "def add(counts, key):\n    pass",
    "solution": "def add(counts, key):\n    counts[key] = counts.get(key, 0) + 1",
}
QUESTION = {
    "title": "Window", "skill": "shrink", "question": "Why shrink?", "correctChoiceId": "B", "explanation": "To restore validity.",
    "choices": [{"id": label, "text": f"Because {label}"} for label in "ABCD"],
}

# Each generator, an input for it, and a reply it accepts.
CASES = {
    "microdrill": (MicrodrillGenerator(), microdrill_input(FlowMicroDrillRequest(cardTitle="W", prompt="p", target="t")), DRILL),
    "ladder": (LadderGenerator(), ladder_input(SlidingWindowLadderRequest(cardTitle="W", technique="fixed", rungIndex=0, rep=1)), RUNG),
    "mcq": (McqGenerator(), mcq_inputs(MultipleChoiceDrillsRequest(count=1, specimen={"cardTitle": "W", "algorithm": "Sliding Window"}))[0], QUESTION),
}


@pytest.fixture(params=CASES)
def case(request):
    return CASES[request.param]


def test_every_generator_is_covered() -> None:
    assert {type(generator) for generator, _, _ in CASES.values()} == set(QuestionGenerator.__subclasses__())


def test_prompt_is_the_same_three_sections(case) -> None:
    generator, _, _ = case
    question, context, output = generator.system_prompt().split("\n\n")
    assert question.startswith("# How to build the question\n") and question.endswith(CODE_STYLE)
    assert context.startswith("# How to use the context\n") and PAYLOAD_GUIDE in context
    assert output.startswith("# How to build the output\n") and reply_schema(generator.reply_model) in output


def _named_fields(text: str) -> set[str]:
    """The `fields` a prompt names; ``` fences aren't fields."""
    return set(re.findall(r"(?<!`)`([\w.]+)`(?!`)", text))


def test_output_rules_only_name_fields_the_reply_has(case) -> None:
    """`backticked` words in the output section are reply fields or Python keywords."""
    generator, _, _ = case
    assert _named_fields(generator.prompt.output) <= set(generator.reply_model.model_fields) | {"pass"}


def test_context_rules_only_name_fields_the_payload_has(case) -> None:
    generator, source, _ = case
    known = {"task", "subject", "learner"}
    known |= {f"task.{key}" for key in source.task} | {f"subject.{key}" for key in type(source.subject).model_fields}
    known |= {f"learner.{key}" for key in UserContext.model_fields} | {"strength", "weakness"}
    assert _named_fields(generator.prompt.question + generator.prompt.context) <= known


def test_payload_has_the_same_three_parts(case) -> None:
    _, source, _ = case
    payload = source.payload()
    assert list(payload) == ["task", "subject", "learner"]
    json.dumps(payload)


async def test_a_bad_reply_is_retried_with_a_note_then_the_next_provider_is_tried(case, model) -> None:
    generator, source, good = case
    model.queue = [None, {"wrong": True}, {}, good]
    generated = await generator.generate(source, ["openai", "claude"])
    assert isinstance(generated, Generated) and generated.provider == "claude"
    assert [call["provider"] for call in model.calls] == ["openai", "openai", "openai", "claude"]
    # No reply at all is a provider problem, so only a rejected reply adds the note; a new provider starts clean.
    assert [call["prompt"].endswith(RETRY_NOTE) for call in model.calls] == [False, False, True, False]


async def test_no_usable_reply_is_one_kind_of_error(case, model) -> None:
    generator, source, _ = case
    with pytest.raises(GenerationError, match=f"The generated {generator.label} was incomplete"):
        await generator.generate(source, ["openai"])
    model.queue = [RuntimeError("boom")]
    with pytest.raises(GenerationError, match="failed"):
        await generator.generate(source, ["openai"])


async def test_nothing_known_about_the_learner_is_fine(case, model) -> None:
    generator, source, good = case
    model.queue = [good]
    await generator.generate(GenerationInput(source.subject, source.task), ["openai"])
    assert model.calls[0]["payload"]["learner"] == {"phase": "establish"}


async def test_a_stored_prompt_can_replace_the_default(case, model) -> None:
    generator, source, good = case
    model.queue = [good]
    await type(generator)(GeneratorPrompt("QQ", "CC", "OO")).generate(source, ["openai"])
    prompt = model.calls[0]["prompt"]
    assert all(text in prompt for text in ("QQ", "CC", "OO")) and generator.prompt.question not in prompt


async def test_a_set_comes_back_in_order_and_a_failure_costs_one_question(monkeypatch) -> None:
    """Later questions finish first here; one never succeeds."""
    generator = MicrodrillGenerator()
    running = most = 0

    async def generate(source, _providers, **_options):
        nonlocal running, most
        running += 1
        most = max(most, running)
        index = int(source.subject.title)
        await asyncio.sleep((20 - index) / 1000)
        running -= 1
        if index == 3:
            raise GenerationError("no")
        return Generated(index, "openai", [])

    monkeypatch.setattr(generator, "generate", generate)
    sources = [GenerationInput(CardSubject(title=str(index))) for index in range(10)]
    results = [result async for result in generator.generate_many(sources, ["openai"])]
    assert [result.question if isinstance(result, Generated) else "failed" for result in results] == [0, 1, 2, "failed", 4, 5, 6, 7, 8, 9]
    assert most == base.MAX_CONCURRENT_CALLS


async def test_stopping_early_cancels_the_rest_of_the_set(monkeypatch) -> None:
    generator = MicrodrillGenerator()
    finished: list[str] = []

    async def generate(source, _providers, **_options):
        if source.subject.title != "0":
            await asyncio.sleep(5)
        finished.append(source.subject.title)
        return Generated(source.subject.title, "openai", [])

    monkeypatch.setattr(generator, "generate", generate)
    results = generator.generate_many([GenerationInput(CardSubject(title=str(index))) for index in range(3)], ["openai"])
    assert (await anext(results)).question == "0"
    await results.aclose()
    await asyncio.sleep(0)
    assert finished == ["0"]


def test_microdrill_fills_in_the_solution_and_rejects_unusable_replies() -> None:
    generator, source, _ = CASES["microdrill"]
    drill = generator.parse(DRILL, source)
    assert (drill.solution, drill.template, drill.language) == ("total = total + value", "total = ___ + ___", "python")
    for reply in (None, {}, {**DRILL, "answers": ["total"]}, {**DRILL, "template": "```\n___ ___\n```"}, {**DRILL, "answers": ["a\nb", "c"]}, {**DRILL, "answers": ["total +", "+ value ="]}):
        assert generator.parse(reply, source) is None


def test_ladder_rejects_a_repeat_of_a_recent_question() -> None:
    body = SlidingWindowLadderRequest(
        cardTitle="W", technique="fixed", rungIndex=0, rep=2, recentAttempts=[{"rungIndex": 0, "successful": True, "question": "add a key"}]
    )
    assert LadderGenerator().parse(RUNG, ladder_input(body)) is None
    assert LadderGenerator().parse(RUNG, ladder_input(body.model_copy(update={"recentAttempts": []}))) is not None


FULL = "def best_sum(nums, k):\n    total = sum(nums[:k])\n    best = total\n    for i in range(k, len(nums)):\n        total += nums[i] - nums[i - k]\n        best = max(best, total)\n    return best"


def test_recall_puts_the_placeholder_where_the_model_wrote_the_missing_line() -> None:
    from app.contracts.coaching import SkillMapDrillsRequest, SkillMapNode
    from app.core.generator import recall

    placed = recall._with_missing_placeholder(FULL, "total += nums[i] - nums[i - k]")
    assert "        {{missing}}\n" in placed and placed.replace("{{missing}}", "total += nums[i] - nums[i - k]") == FULL
    # A reply shaped like the ones models send: the full solution, no placeholder. It now makes a card.
    node = SkillMapNode(algorithm="Sliding Window", skills=["fixed window"])
    raw = {"title": "Best window", "prompt": "Slide a fixed window.", "solution": FULL, "missing": "best = max(best, total)", "tags": []}
    card = recall._process_raw_drill(raw, 0, SkillMapDrillsRequest(count=1, skillMap=[node]), [node])
    assert card is not None and card["solution"].count("{{missing}}") == 1 and card["missing"] == "best = max(best, total)"


@pytest.mark.parametrize(
    ("solution", "missing"),
    [
        (FULL, ""),  # nothing to place
        (FULL, "return total"),  # not a line of the solution
        (FULL + "\n    best = max(best, total)", "best = max(best, total)"),  # two candidate lines
        (FULL, "best = max(best, total)\n    return best"),  # multi-line missing
        (FULL, "max(best, total)"),  # only part of a line
    ],
)
def test_recall_still_rejects_a_solution_with_no_single_place_for_the_missing_line(solution, missing) -> None:
    from app.core.generator import recall

    assert recall._with_missing_placeholder(solution, missing) is None


def test_recall_keeps_a_placeholder_the_model_already_wrote() -> None:
    from app.core.generator import recall

    solution = FULL.replace("best = max(best, total)", "{{missing}}")
    assert recall._with_missing_placeholder(solution, "best = max(best, total)") == solution
