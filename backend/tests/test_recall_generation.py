"""Recall decks: what makes a card, and how the service stores and streams them."""

from __future__ import annotations

import json

import pytest

from app.contracts.coaching import SkillMapDrillsRequest, SkillMapNode
from app.core.generator import recall
from app.core.generator.inputs import UserContext
from app.core.generator.recall import MISSING, RecallGenerator, recall_inputs, template_card
from app.services import question_generation, recall_service

CODE = (
    "def best_sum(nums, k):\n    total = sum(nums[:k])\n    best = total\n    for i in range(k, len(nums)):\n"
    "        total += nums[i] - nums[i - k]\n        best = max(best, total)\n    return best"
)
REPLY = {
    "title": "Best window", "difficulty": "Easy", "prompt": "Slide a fixed window; keep the best.",
    "solution": CODE, "missing": "best = max(best, total)", "hint": "Compare each window.",
}
WINDOW = SkillMapNode(algorithm="Sliding Window", skills=["fixed vs variable window"])


def source(node: SkillMapNode = WINDOW, style: dict | None = None, question_type: str = "skill-map"):
    return recall_inputs(SkillMapDrillsRequest(questionType=question_type, count=1, skillMap=[node]), style or {}, {})[0]


# ── one card ──


def test_the_server_derives_what_the_model_was_not_asked_for() -> None:
    card = RecallGenerator().parse(REPLY, source())
    assert card.solution == CODE.replace("best = max(best, total)", MISSING)
    assert card.templateTargets["algorithm"] == CODE
    assert card.templateTargets["inline"].startswith("def best_sum(nums, k):") and card.templateTargets["inline"] != CODE
    assert card.tags == ["skill-map", "sliding-window"]
    assert card.plainEnglishPromptDetail["interviewQuestion"]


def test_a_playlist_card_is_named_and_tagged_after_its_problem() -> None:
    node = SkillMapNode(algorithm="Sliding Window", skills=["x"], questionTitle="3. Longest Substring", playlistSlug="shapes")
    card = RecallGenerator().parse(REPLY, source(node, question_type="playlist:shapes"))
    assert card.title == "3. Longest Substring"
    assert card.tags[:3] == ["skill-map", "sliding-window", "shapes"] and len(card.tags) == 4


def test_the_target_follows_the_admin_code_style() -> None:
    typed = {**REPLY, "solution": CODE.replace("nums, k", "nums: list[int], k: int")}
    assert "list[int]" not in RecallGenerator().parse(typed, source()).templateTargets["algorithm"]
    assert "list[int]" in RecallGenerator().parse(typed, source(style={"typeHints": "include"})).templateTargets["algorithm"]


@pytest.mark.parametrize(
    "change",
    [
        {"missing": " "},
        {"missing": "return total"},  # not a line of the solution
        {"solution": CODE + "\n    best = max(best, total)"},  # two candidate lines
        {"missing": "best = max(best, total)\n    return best"},  # two lines
        {"missing": "max(best, total)"},  # part of a line
        {"solution": CODE + "\n    return ("},  # not Python
        {"solution": f"```python\n{CODE}\n```"},
        {"difficulty": "Impossible"},
    ],
)
def test_a_card_with_no_single_line_to_hide_or_broken_code_is_rejected(change) -> None:
    assert RecallGenerator().parse({**REPLY, **change}, source()) is None


def test_a_placeholder_the_model_wrote_itself_is_kept() -> None:
    card = RecallGenerator().parse({**REPLY, "solution": CODE.replace("best = max(best, total)", MISSING)}, source())
    assert card.templateTargets["algorithm"] == CODE


def test_a_template_card_has_the_same_fields() -> None:
    card = template_card(source())
    assert "result.append(value)" in card.templateTargets["algorithm"] and MISSING in card.solution
    assert card.prompt.startswith("Sliding Window: ") and card.tags == ["skill-map", "sliding-window"]


# ── a deck's inputs ──


def test_a_playlist_keeps_its_order_and_other_decks_are_shuffled(monkeypatch) -> None:
    monkeypatch.setattr(recall.random, "sample", lambda items, _count: list(reversed(items)))
    nodes = [SkillMapNode(algorithm=name, skills=["a", "b"]) for name in ("Heap", "Intervals", "Graphs")]

    def order(question_type):
        sources = recall_inputs(SkillMapDrillsRequest(questionType=question_type, count=2, skillMap=nodes), {}, {})
        return [(item.subject.algorithm, item.subject.skills) for item in sources]

    assert order("playlist:shapes") == [("Heap", ["a", "b"]), ("Intervals", ["a", "b"])]
    assert order("skill-map") == [("Intervals", ["b", "a"]), ("Heap", ["b", "a"])]


def test_each_card_gets_its_own_seed_and_its_patterns_progress() -> None:
    nodes = [WINDOW, SkillMapNode(algorithm="Heap")]
    learner = {"sliding-window": UserContext(proficiency=40)}
    inputs = recall_inputs(SkillMapDrillsRequest(questionType="playlist:x", count=2, skillMap=nodes), {}, learner)
    assert inputs[0].task["seed"] != inputs[1].task["seed"]
    assert [item.user.proficiency for item in inputs] == [40, None]


def test_progress_becomes_learner_context_and_an_unpractised_pattern_is_unknown() -> None:
    known = recall_service._learner({"attemptCount": 2, "readiness": 61.6, "latestPrimaryFocus": "shrink rule", "repeatedErrorTags": ["off-by-one"]})
    assert (known.proficiency, known.weaknessSummary) == (62, "shrink rule; off-by-one")
    assert recall_service._learner({"attemptCount": 0, "readiness": 0}) == UserContext()


# ── the service ──


@pytest.fixture
def stored(monkeypatch, generation_settings, progress_summary) -> list[dict]:
    """Cards written, in order; settings, history and switched-off algorithms without a database."""
    rows: list[dict] = []

    async def upsert(**row):
        rows.append(row)

    async def summary(_body):
        return progress_summary

    async def availability():
        return recall_service.practice_availability.Availability(frozenset(), frozenset())

    monkeypatch.setattr(recall_service, "upsert_generated_recall_question", upsert)
    monkeypatch.setattr(recall_service.history_service, "load_skill_map_generation_summary", summary)
    monkeypatch.setattr(recall_service.practice_availability, "availability", availability)
    return rows


@pytest.fixture
def deck_request(skill_map_request) -> SkillMapDrillsRequest:
    return skill_map_request.model_copy(update={"questionType": "playlist:shapes"})


def answer_per_pattern(_prompt, payload):
    """A good card named after its pattern, except that Two Pointers never gets one."""
    pattern = payload["subject"]["algorithm"]
    return None if pattern == "two-pointers" else {**REPLY, "title": pattern}


def events(chunks: list[str]) -> list[tuple[str, dict]]:
    return [(chunk.split("\n")[0].removeprefix("event: "), json.loads(chunk.split("\n")[1].removeprefix("data: "))) for chunk in chunks]


async def test_a_deck_is_stored_with_its_progress_and_a_failed_card_becomes_a_template(model, stored, deck_request, progress_summary) -> None:
    model.answer = answer_per_pattern
    result = await recall_service.generate_recall_deck(deck_request)
    first, second = result["drills"]
    assert result["llmUsed"] is True
    assert first["title"] == "sliding-window" and second["title"].startswith("Skill Map - ")
    assert [row["card_id"] for row in stored] == [first["id"], second["id"]] and first["id"] != second["id"]
    assert first["questionType"] == stored[0]["question_type"] == "playlist:shapes"
    assert stored[0]["solution"] == first["templateTargets"]["algorithm"] and MISSING not in stored[0]["solution"]
    contexts = [json.loads(row["generation_context_json"]) for row in stored]
    assert [context["llmUsed"] for context in contexts] == [True, False]
    assert contexts[0]["patternProgress"] == progress_summary["patterns"]["sliding-window"]
    # The model sees the pattern's progress and the server's code style.
    payload = next(call["payload"] for call in model.calls if call["payload"]["subject"]["algorithm"] == "sliding-window")
    assert payload["learner"]["proficiency"] == 62 and payload["task"]["codeStyle"]["typeHints"] == "include"


async def test_each_card_is_stored_before_it_is_streamed(model, stored, deck_request) -> None:
    model.answer = answer_per_pattern
    seen = []
    async for chunk in await recall_service.stream_recall_deck(deck_request):
        seen.append((chunk, len(stored)))
    sent = events([chunk for chunk, _ in seen])
    assert [name for name, _ in sent] == ["drill", "drill", "done"]
    assert [(data["index"], data["total"], data["llmUsed"]) for _, data in sent[:2]] == [(0, 2, True), (1, 2, False)]
    assert sent[2][1] == {"count": 2, "llmUsed": True}
    assert [count for _, count in seen[:2]] == [1, 2]


async def test_without_a_provider_the_deck_is_templates(model, monkeypatch, stored, deck_request) -> None:
    monkeypatch.setattr(question_generation, "llm_provider_available", lambda provider: False)
    result = await recall_service.generate_recall_deck(deck_request)
    assert len(result["drills"]) == 2 and result["llmUsed"] is False and model.calls == []


async def test_a_failure_while_streaming_is_an_error_event(model, monkeypatch, stored, deck_request) -> None:
    async def failing(**_row):
        raise RuntimeError("secret database detail")

    model.answer = answer_per_pattern
    monkeypatch.setattr(recall_service, "upsert_generated_recall_question", failing)
    sent = events([chunk async for chunk in await recall_service.stream_recall_deck(deck_request)])
    assert [name for name, _ in sent] == ["error"] and "secret" not in sent[0][1]["message"]
