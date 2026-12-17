"""The microdrill and ladder generator modules: checking replies, retrying, falling back to the next provider."""

from __future__ import annotations

import pytest

from app.contracts.coaching import FlowMicroDrillRequest, SlidingWindowLadderRequest
from app.core.generator import ladder, microdrill
from app.core.generator.types import GenerationError

DRILL = {"prompt": "Update the total.", "template": "total = ___ + ___", "answers": ["total", "value"]}
RUNG = {
    "question": "Add a key to counts.",
    "starterCode": "def add(counts, key):\n    pass",
    "solution": "def add(counts, key):\n    counts[key] = counts.get(key, 0) + 1",
}


def _replies(*replies):
    """A call_json stub that answers in turn and records (provider, system prompt)."""
    calls: list[tuple[str, str]] = []
    queue = list(replies)

    def call_json(system_prompt, _payload, provider, _call):
        calls.append((provider, system_prompt))
        return queue.pop(0) if queue else None

    return call_json, calls


def test_microdrill_parse_builds_the_solution_and_rejects_unusable_replies() -> None:
    draft = microdrill.parse({**DRILL, "template": DRILL["template"] + "\n"})
    assert (draft.solution, draft.template, draft.language) == ("total = total + value", "total = ___ + ___", "python")
    for reply in (None, {}, {**DRILL, "answers": ["total"]}, {**DRILL, "template": "```\n___ ___\n```"}, {**DRILL, "answers": ["a\nb", "c"]}):
        assert microdrill.parse(reply) is None


async def test_microdrill_retries_then_tries_the_next_provider(monkeypatch) -> None:
    monkeypatch.setattr(microdrill, "RETRY_DELAYS_SECONDS", (0.0, 0.0))
    call_json, calls = _replies(None, {}, {"prompt": ""}, DRILL)
    draft = await microdrill.generate(FlowMicroDrillRequest(cardTitle="W", prompt="p", target="t"), ["openai", "claude"], call_json=call_json)
    assert draft.prompt == "Update the total."
    assert [provider for provider, _ in calls] == ["openai", "openai", "openai", "claude"]
    with pytest.raises(GenerationError, match="incomplete"):
        await microdrill.generate(FlowMicroDrillRequest(cardTitle="W", prompt="p", target="t"), ["openai"], call_json=_replies()[0])


async def test_ladder_asks_again_with_the_retry_piece_then_tries_the_next_provider() -> None:
    body = SlidingWindowLadderRequest(cardTitle="W", technique="fixed", rungIndex=0, rep=1)
    call_json, calls = _replies(None, {**RUNG, "solution": "def other(counts, key):\n    return 1"}, RUNG)
    draft = await ladder.generate(body, ["openai", "claude"], call_json=call_json)
    assert (draft.rung_title, draft.question) == ("Add window state", "Add a key to counts.")
    assert [provider for provider, _ in calls] == ["openai", "openai", "claude"]
    assert ladder.PIECES["retry"] not in calls[0][1] and calls[1][1].endswith(ladder.PIECES["retry"])
    with pytest.raises(GenerationError, match="Ladder question"):
        await ladder.generate(body, ["openai"], call_json=_replies()[0])


def test_ladder_parse_rejects_a_repeat_of_a_recent_question() -> None:
    body = SlidingWindowLadderRequest(
        cardTitle="W", technique="fixed", rungIndex=0, rep=2, recentAttempts=[{"rungIndex": 0, "successful": True, "question": "add a key"}]
    )
    assert ladder.parse(RUNG, body) is None
    assert ladder.parse(RUNG, body.model_copy(update={"recentAttempts": []})) is not None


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
