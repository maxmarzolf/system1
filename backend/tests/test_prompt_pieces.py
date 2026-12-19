"""Question prompts are text kept as data: every generator's prompt is made of its PIECES and nothing else."""

from __future__ import annotations

import pytest

from app.contracts.coaching import (
    SkillMapDrillsRequest,
    SkillMapNode,
)
from app.core.generator import recall
from app.core.generator.prompt_pieces import fill, placeholders, render

NODE = SkillMapNode(algorithm="Sliding Window", skills=["fixed window"])


def test_render_fills_placeholders_and_leaves_literal_braces() -> None:
    pieces = {"a": 'Shape {"drill": {...}} with {fields}.', "b": "Keep '{{missing}}'.", "empty": ""}
    assert render(pieces, ["a", "empty", "b"], {"fields": "title"}) == "Shape {\"drill\": {...}} with title. Keep '{{missing}}'."
    assert placeholders(pieces["a"]) == {"fields"} and placeholders(pieces["b"]) == set()
    with pytest.raises(KeyError, match="fields"):
        fill(pieces["a"], {})


def _recall_prompts() -> list[str]:
    summary = {"overall": {}, "patterns": {}}
    return [
        recall.build_generator_context(SkillMapDrillsRequest(questionType=question_type, count=1, skillMap=[NODE]), summary, "openai", "OpenAI").system_prompt
        for question_type in ("skill-map", "skill-map-targeted")
    ]


# Each generator, the prompts it can build, and the placeholders it fills.
GENERATORS = {
    "recall": (recall.PIECES, _recall_prompts, {"prompt_words", "template_prompt_min_words", "specimen_style"}),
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
    module = {"recall": recall}[name]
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
