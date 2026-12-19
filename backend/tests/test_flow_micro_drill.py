import pytest

from app.contracts.errors import GenerationError
from app.models import FlowMicroDrillRequest
from app.services import micro_drill_service as service


@pytest.fixture(autouse=True)
def stored(monkeypatch):
    """Generated exercises are stored; capture what would be written."""
    items: list[dict] = []

    async def insert_exercise(**fields):
        items.append(fields)
        return {"id": f"{fields['modality']}-1", **fields}

    monkeypatch.setattr(service.exercise_repository, "insert_exercise", insert_exercise)
    return items


async def test_flow_micro_drill_reconstructs_solution_and_sends_the_learner_context(model, stored):
    model.queue = [{"prompt": "Return the updated total.", "template": "def add(total, value):\n    return ___ + ___", "answers": ["total", "value"], "language": "python"}]
    result = await service.generate_flow_micro_drill(FlowMicroDrillRequest(
        cardTitle="Sum",
        prompt="Add",
        target="return a + b",
        focus="Update the running total",
        rep=3,
        phase="challenge",
        proficiency=84,
        weaknessSummary="The update order is still fragile.",
        recentAttempts=[{"modality": "mcq", "successful": False, "score": 0, "weakness": "update order", "question": "Which value updates first?"}],
        tags=["sliding-window"],
    ))
    assert result.solution == "def add(total, value):\n    return total + value"
    assert result.template.count("___") == 2
    payload = model.calls[0]["payload"]
    assert payload["task"] == {"rep": 3}
    assert payload["subject"]["title"] == "Sum" and payload["subject"]["target"] == "return a + b"
    assert payload["learner"]["focusSummary"] == "Update the running total"
    assert payload["learner"]["phase"] == "challenge" and payload["learner"]["proficiency"] == 84
    assert payload["learner"]["recentAttempts"][0]["modality"] == "mcq"
    # Stored so the answer is graded against it, with its answers and generation trace.
    assert result.id == "microdrill-1"
    assert stored[0]["modality"] == "microdrill" and stored[0]["reference"] == result.solution
    assert stored[0]["algorithm_slug"] == "sliding-window"
    assert stored[0]["metadata"]["answers"] == ["total", "value"]
    assert stored[0]["metadata"]["template"] == result.template


@pytest.mark.parametrize("reply", [None, {}, {"prompt": "Task", "template": "return ___", "answers": []}, {"prompt": "Task", "template": "return ___", "answers": ["a\nb"]}])
async def test_unusable_replies_store_nothing(model, stored, reply):
    model.queue = [reply]
    with pytest.raises(GenerationError, match="incomplete"):
        await service.generate_flow_micro_drill(FlowMicroDrillRequest(cardTitle="Sum", prompt="Add", target="return a + b"))
    assert stored == []


async def test_no_configured_provider_is_reported(model, monkeypatch):
    monkeypatch.setattr("app.services.question_generation.llm_provider_available", lambda _: False)
    with pytest.raises(GenerationError, match="Configure a model provider"):
        await service.generate_flow_micro_drill(FlowMicroDrillRequest(cardTitle="Sum", prompt="Add", target="return a + b"))
    assert model.calls == []
