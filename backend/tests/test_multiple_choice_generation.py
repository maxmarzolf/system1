"""MCQ generation: building a card from a reply, then generating, storing and serving a set."""

from __future__ import annotations

import pytest

from app.contracts.errors import LlmUnavailableError
from app.core.generator.mcq import QUESTION_ANGLES, McqGenerator, mcq_inputs
from app.core.llm import record_llm_exchange
from app.models import MultipleChoiceDrillsRequest
from app.repositories.coach_repository import _multiple_choice_question_fingerprint
from app.services import multiple_choice_service as service

REPLY = {
    "title": "Binary Search Boundary",
    "skill": "left / right bounds",
    "question": "What makes binary search safe?",
    "choices": [
        {"id": "A", "text": "The answer space is monotonic."},
        {"id": "B", "text": "The array is always tiny."},
        {"id": "C", "text": "Every candidate is visited."},
        {"id": "D", "text": "A heap tracks the best midpoint."},
    ],
    "correctChoiceId": "A",
    "explanation": "A monotonic decision lets each midpoint discard one side.",
}


def _request(count: int = 1, **fields) -> MultipleChoiceDrillsRequest:
    card = {"cardTitle": "704. Binary Search", "algorithm": "Binary Search", "prompt": "Find it.", "target": "def search(nums, target): ...", "tags": ["binary-search"]}
    return MultipleChoiceDrillsRequest(count=count, specimen={**card, **fields.pop("specimen", {})}, **fields)


def _card(reply: dict, **fields):
    return McqGenerator().parse(reply, mcq_inputs(_request(**fields))[0])


@pytest.fixture(autouse=True)
def stored(monkeypatch, generation_settings):
    """Each stored set, as the insert's arguments. Rows come back as they were written."""
    sets: list[dict] = []

    async def insert(**fields):
        sets.append(fields)
        return [{key: question[key] for key in ("id", "choices", "correctChoiceId")} for question in fields["questions"]]

    monkeypatch.setattr(service, "insert_generated_multiple_choice_question_rows", insert)
    return sets


# ── one card from one reply ──


def test_a_card_is_tagged_by_its_pattern_and_keeps_its_right_answer_when_shuffled() -> None:
    for _ in range(20):
        card = _card(REPLY, difficulty="Hard")
        assert [choice.id for choice in card.choices] == ["A", "B", "C", "D"]
        assert next(choice.text for choice in card.choices if choice.id == card.correctChoiceId) == "The answer space is monotonic."
    assert (card.algorithm, card.difficulty) == ("Binary Search", "Hard")
    assert card.tags == ["skill-map", "skill-map-mcq", "binary-search", "left-right-bounds"]


def test_a_card_normalizes_python_code_blocks() -> None:
    card = _card({
        **REPLY,
        "question": "Which update keeps the window score current?\n```python\nl,r=0,len(nums)-1\nwhile l<r:\n  s=nums[l]+nums[r]\n```",
        "choices": [{"id": "A", "text": "```python\nleft += 1   \n```"}, *REPLY["choices"][1:]],
        "explanation": "The update should preserve state.\n```python\n\twindow_count[ch] += 1   \n```",
    })
    assert "```python\nl, r = 0, len(nums) - 1\nwhile l < r:\n    s = nums[l] + nums[r]\n```" in card.question
    assert next(choice.text for choice in card.choices if choice.id == card.correctChoiceId) == "```python\nleft += 1\n```"
    assert "```python\nwindow_count[ch] += 1\n```" in card.explanation


@pytest.mark.parametrize("change", [
    {"choices": REPLY["choices"][:3]},
    {"correctChoiceId": "E"},  # used to become "A", which could mark a wrong answer right
    {"choices": [REPLY["choices"][0], {"id": "A", "text": "Another A"}, *REPLY["choices"][2:]]},
    {"choices": [REPLY["choices"][0], {"id": "B", "text": "The answer space is monotonic."}, *REPLY["choices"][2:]]},
    {"question": "  "},
    {"explanation": ""},
])
def test_an_ambiguous_or_incomplete_card_is_rejected(change) -> None:
    assert _card({**REPLY, **change}) is None


def test_the_questions_of_a_set_have_different_angles() -> None:
    inputs = mcq_inputs(_request(count=7))
    assert [source.task["angle"] for source in inputs] == [*QUESTION_ANGLES, *QUESTION_ANGLES[:2]]
    assert len({source.task["seed"] for source in inputs}) == 7


def test_what_the_flow_knows_about_the_learner_is_sent() -> None:
    missed = {"lineNumber": 2, "expected": "    left = 0", "actual": "", "status": "missing"}
    attempt = {"modality": "total-recall", "successful": False, "score": 62, "weakness": "shrink loop", "question": "Recall it."}
    focus = {"phase": "challenge", "proficiency": 86, "weaknessSummary": "if vs while", "focusSummary": "left", "recentAttempts": [attempt], "missedLines": [missed]}
    learner = mcq_inputs(_request(specimen={"focus": focus}))[0].payload()["learner"]
    assert learner["missedLines"] == [missed]
    assert learner["recentAttempts"][0]["weakness"] == "shrink loop"
    assert (learner["phase"], learner["proficiency"], learner["weaknessSummary"], learner["focusSummary"]) == ("challenge", 86, "if vs while", "left")
    # A standalone set knows nothing, and doesn't claim a proficiency of zero.
    assert mcq_inputs(_request())[0].payload()["learner"] == {"phase": "establish"}


def test_multiple_choice_question_fingerprint_is_shuffle_stable() -> None:
    card_a = {
        "question": "Which update keeps the window score current?",
        "choices": [
            {"id": "A", "text": "left += 1"},
            {"id": "B", "text": "sort(nums)"},
            {"id": "C", "text": "reset_map()"},
            {"id": "D", "text": "return mid"},
        ],
        "correctChoiceId": "A",
    }
    card_b = {
        "question": " Which update keeps the window score current? ",
        "choices": [
            {"id": "A", "text": "sort(nums)"},
            {"id": "B", "text": "return mid"},
            {"id": "C", "text": "left += 1"},
            {"id": "D", "text": "reset_map()"},
        ],
        "correctChoiceId": "C",
    }

    assert _multiple_choice_question_fingerprint(card_a) == _multiple_choice_question_fingerprint(card_b)


# ── a set: generate, store, serve ──


def _question_for(payload: dict) -> dict:
    return {**REPLY, "question": f"About {payload['task']['angle']}?"}


async def test_a_set_is_stored_with_each_questions_own_exchanges(model, stored, generation_settings) -> None:
    def answer(_prompt, payload):
        record_llm_exchange({"angle": payload["task"]["angle"]})
        return _question_for(payload)

    model.answer = answer
    response = await service.generate_multiple_choice_drills(_request(count=3))
    assert [drill.question for drill in response.drills] == [f"About {angle}?" for angle in QUESTION_ANGLES[:3]]
    assert response.llmUsed
    [saved] = stored
    assert [[exchange["angle"] for exchange in trace] for trace in saved["generation_traces"]] == [[angle] for angle in QUESTION_ANGLES[:3]]
    assert saved["algorithm_slugs"] == ["binary-search"] * 3 and saved["created_at"].tzinfo is not None
    # The models and timeout set on /admin, with the generator's own token budget.
    call = model.calls[0]["call"]
    assert call.models == generation_settings.mcqModels.model_dump() and call.max_tokens == McqGenerator.call.max_tokens


async def test_the_stored_card_is_served(model, monkeypatch) -> None:
    """A repeat of an earlier question is served with that row's id and choice order."""
    choices = [{"id": label, "text": choice["text"]} for label, choice in zip("ABCD", reversed(REPLY["choices"]))]

    async def insert(**_fields):
        return [{"id": "mcq-stored", "choices": choices, "correctChoiceId": "D"}]

    monkeypatch.setattr(service, "insert_generated_multiple_choice_question_rows", insert)
    model.queue = [REPLY]
    [drill] = (await service.generate_multiple_choice_drills(_request())).drills
    assert (drill.id, drill.correctChoiceId) == ("mcq-stored", "D")
    assert [choice.model_dump() for choice in drill.choices] == choices


async def test_one_bad_reply_retries_only_its_own_question(model) -> None:
    seen: list[str] = []

    def answer(_prompt, payload):
        angle = payload["task"]["angle"]
        seen.append(angle)
        return {} if angle == QUESTION_ANGLES[1] and seen.count(angle) == 1 else _question_for(payload)

    model.answer = answer
    assert len((await service.generate_multiple_choice_drills(_request(count=3))).drills) == 3
    assert [seen.count(angle) for angle in QUESTION_ANGLES[:3]] == [1, 2, 1]


async def test_a_question_that_never_works_fails_the_set(model, stored) -> None:
    model.answer = lambda _prompt, payload: {} if payload["task"]["angle"] == QUESTION_ANGLES[1] else _question_for(payload)
    with pytest.raises(LlmUnavailableError) as error:
        await service.generate_multiple_choice_drills(_request(count=3))
    assert error.value.code == "mcq_generation_no_response"
    assert stored == []


async def test_a_set_that_cannot_be_stored_is_not_served(model, monkeypatch) -> None:
    async def insert(**_fields):
        raise RuntimeError("db unavailable")

    monkeypatch.setattr(service, "insert_generated_multiple_choice_question_rows", insert)
    model.queue = [REPLY]
    with pytest.raises(LlmUnavailableError) as error:
        await service.generate_multiple_choice_drills(_request())
    assert error.value.code == "mcq_generation_persist_failed"


async def test_no_configured_provider_names_the_requested_one(model, monkeypatch) -> None:
    monkeypatch.setattr("app.services.question_generation.llm_provider_available", lambda _: False)
    with pytest.raises(LlmUnavailableError, match="Claude") as error:
        await service.generate_multiple_choice_drills(_request(llmProvider="claude"))
    assert error.value.code == "mcq_generation_missing_api_key"
