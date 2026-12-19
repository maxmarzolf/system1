import pytest

from app.contracts.errors import GenerationError
from app.core.generator.ladder import RUNGS
from app.models import SlidingWindowLadderRequest
from app.services import sliding_window_ladder_service as service

STARTER = "def add_char(counts, ch):\n    pass"
SOLUTION = "def add_char(counts, ch):\n    counts[ch] = counts.get(ch, 0) + 1"


@pytest.fixture(autouse=True)
def stored(monkeypatch):
    """Generated exercises are stored; capture what would be written."""
    items: list[dict] = []

    async def insert_exercise(**fields):
        items.append(fields)
        return {"id": f"{fields['modality']}-1", **fields}

    monkeypatch.setattr(service.exercise_repository, "insert_exercise", insert_exercise)
    return items


async def test_fixed_ladder_sends_the_card_rung_and_recent_attempts(model, stored):
    model.queue = [{"question": "Add the incoming character to counts. Example: {} and 'a' becomes {'a': 1}.", "starterCode": STARTER, "solution": SOLUTION}]
    result = await service.generate_ladder_question(SlidingWindowLadderRequest(
        cardTitle="567. Permutation in String",
        cardPrompt="Find a permutation",
        cardTarget="def solution(s1, s2): ...",
        technique="fixed",
        rungIndex=0,
        rep=2,
        recentAttempts=[{"rungIndex": 0, "successful": False, "weakness": "New character raised KeyError", "question": "Add a character to counts"}],
    ))
    assert result.rungTitle == "Add window state"
    assert "counts.get" in result.solution
    payload = model.calls[0]["payload"]
    title, contract = RUNGS["fixed"][0]
    assert payload["task"] == {"technique": "fixed", "rungTitle": title, "contract": contract, "rep": 2}
    assert payload["subject"]["title"] == "567. Permutation in String"
    assert payload["learner"]["recentAttempts"][0]["weakness"] == "New character raised KeyError"
    assert result.id == "ladder-1"
    assert stored[0]["modality"] == "ladder" and stored[0]["reference"] == result.solution
    assert stored[0]["metadata"]["starterCode"] == result.starterCode and stored[0]["metadata"]["rungIndex"] == 0
    assert stored[0]["algorithm_slug"] == "sliding-window"


async def test_ladder_rewrites_a_repeated_question(model):
    model.queue = [
        {"question": "Add a character again.", "starterCode": STARTER, "solution": SOLUTION},
        {"question": "Add a new key safely.", "starterCode": STARTER, "solution": SOLUTION},
    ]
    result = await service.generate_ladder_question(SlidingWindowLadderRequest(
        cardTitle="567. Permutation in String", technique="fixed", rungIndex=0, rep=2,
        recentAttempts=[{"rungIndex": 0, "successful": True, "question": "Add a character again."}],
    ))
    assert result.question == "Add a new key safely."
    assert len(model.calls) == 2


@pytest.mark.parametrize("reply", [
    None,
    {"question": "Fill it", "starterCode": "def add(c, x):\n    return ___", "solution": "def add(c, x):\n    return c + x"},
    {"question": "Write it", "starterCode": "def add(c, x):\n    c[x] = 1", "solution": "def add(c, x):\n    return c + x"},
    {"question": "Write it", "starterCode": "def add(c, x):\n    update(c, x)\n    pass", "solution": "def add(c, x):\n    return c + x"},
    {"question": "Write it", "starterCode": "def add(c, x):\n    pass", "solution": "def other(c, x):\n    return c + x"},
])
async def test_unusable_replies_store_nothing(model, stored, reply):
    model.queue = [reply]
    with pytest.raises(GenerationError):
        await service.generate_ladder_question(SlidingWindowLadderRequest(cardTitle="W", technique="fixed", rungIndex=0, rep=1))
    assert stored == []
