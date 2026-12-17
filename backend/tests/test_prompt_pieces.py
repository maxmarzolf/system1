"""Question prompts are text kept as data: every generator's prompt is made of its PIECES and nothing else."""

from __future__ import annotations

import pytest

from app.contracts.coaching import (
    FlowMicroDrillRequest,
    MultipleChoiceDrillsRequest,
    MultipleChoiceSpecimenContext,
    MultipleChoiceSpecimenFocus,
    MultipleChoiceSpecimenFocusLine,
    SkillMapDrillsRequest,
    SkillMapNode,
    SlidingWindowLadderRequest,
)
from app.core.generator import ladder, mcq, microdrill, recall
from app.core.generator.prompt_pieces import fill, placeholders, render

NODE = SkillMapNode(algorithm="Sliding Window", skills=["fixed window"])


def test_render_fills_placeholders_and_leaves_literal_braces() -> None:
    pieces = {"a": 'Shape {"drill": {...}} with {fields}.', "b": "Keep '{{missing}}'.", "empty": ""}
    assert render(pieces, ["a", "empty", "b"], {"fields": "title"}) == "Shape {\"drill\": {...}} with title. Keep '{{missing}}'."
    assert placeholders(pieces["a"]) == {"fields"} and placeholders(pieces["b"]) == set()
    with pytest.raises(KeyError, match="fields"):
        fill(pieces["a"], {})


def _mcq_prompts() -> list[str]:
    focus = MultipleChoiceSpecimenFocus(missedLines=[MultipleChoiceSpecimenFocusLine()], weaknessSummary="w", phase="challenge")
    bodies = [
        MultipleChoiceDrillsRequest(count=2, skillMap=[NODE]),
        MultipleChoiceDrillsRequest(count=2, skillMap=[NODE], sourceMode="skill-map", flowMode="progressive"),
        MultipleChoiceDrillsRequest(count=1, sourceMode="card", specimen=MultipleChoiceSpecimenContext(focus=focus)),
        MultipleChoiceDrillsRequest(
            count=1, sourceMode="card", specimen=MultipleChoiceSpecimenContext(focus=MultipleChoiceSpecimenFocus(phase="remediate"))
        ),
    ]
    prompts = []
    for body in bodies:
        prompts.append(mcq.question_request(body, NODE, 0, "Med.", "s").system_prompt)
        prompts.append(mcq.progressive_set_request(body, [NODE], "Med.", "s").system_prompt)
    return prompts


def _recall_prompts() -> list[str]:
    summary = {"overall": {}, "patterns": {}}
    return [
        recall.build_generator_context(SkillMapDrillsRequest(questionType=question_type, count=1, skillMap=[NODE]), summary, "openai", "OpenAI").system_prompt
        for question_type in ("skill-map", "skill-map-targeted")
    ]


def _microdrill_prompts() -> list[str]:
    return [microdrill.system_prompt(FlowMicroDrillRequest(cardTitle="W", prompt="p", target="t"))]


def _ladder_prompts() -> list[str]:
    return [
        ladder.system_prompt(SlidingWindowLadderRequest(cardTitle="W", technique=technique, rungIndex=index, rep=1), retry=retry)
        for technique in ("fixed", "variable") for index in range(5) for retry in (False, True)
    ]


# Each generator, the prompts it can build, and the placeholders it fills.
GENERATORS = {
    "recall": (recall.PIECES, _recall_prompts, {"prompt_words", "template_prompt_min_words", "specimen_style"}),
    "mcq": (mcq.PIECES, _mcq_prompts, {"fields", "angle"}),
    "microdrill": (microdrill.PIECES, _microdrill_prompts, set()),
    "ladder": (ladder.PIECES, _ladder_prompts, {"technique", "rung_title", "contract"}),
}


@pytest.mark.parametrize("name", GENERATORS)
def test_every_piece_uses_only_placeholders_its_generator_fills(name) -> None:
    pieces, _prompts, filled = GENERATORS[name]
    used = set().union(*(placeholders(text) for text in pieces.values()))
    assert used <= filled


@pytest.mark.parametrize("name", GENERATORS)
def test_prompts_are_made_of_pieces_only(name, monkeypatch) -> None:
    """Each prompt is exactly what ``render`` made from the generator's pieces: the code adds no
    prose of its own. Across the sample requests, every piece is used (no dead text)."""
    pieces, prompts, _filled = GENERATORS[name]
    module = {"recall": recall, "mcq": mcq, "microdrill": microdrill, "ladder": ladder}[name]
    rendered: list[str] = []
    used: set[str] = set()

    def recording(source, keys, values=None, **options):
        assert source is pieces
        keys = list(keys)
        used.update(keys)
        used.update(key for key, text in pieces.items() if any(text == str(value) for value in (values or {}).values()))
        rendered.append(render(source, keys, values, **options))
        return rendered[-1]

    monkeypatch.setattr(module, "render", recording)
    built = prompts()
    assert built == rendered
    assert used == set(pieces)


@pytest.mark.parametrize("name", GENERATORS)
def test_every_prompt_has_the_common_pieces(name) -> None:
    from app.core.generator import common

    _pieces, prompts, _filled = GENERATORS[name]
    for prompt in prompts():
        assert all(text in prompt for text in common.PIECES.values()), prompt
