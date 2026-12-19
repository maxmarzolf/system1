"""Switching a modality or algorithm off on /admin keeps it out of practice: decks, flows, generation, grading."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.contracts.errors import PracticeDisabledError
from app.main import create_app
from app.models import FlowMicroDrillRequest, MultipleChoiceDrillsRequest, SkillMapDrillsRequest, SkillMapNode
from app.services import (
    app_settings_service,
    coach_orchestration_service,
    flow_control,
    micro_drill_service,
    multiple_choice_service,
    practice_availability,
    problem_practice_service,
)
from app.services.practice_availability import Availability, ensure_enabled
from tests.test_flow_control import submission

ALGORITHMS = [{"slug": "sliding-window", "name": "Sliding Window"}, {"slug": "heap", "name": "Heap / Priority Queue"}]


@pytest.fixture
def switched_off(monkeypatch):
    """Practice with ghost reps, the ladder and the heap algorithm switched off."""
    available = Availability(frozenset({"ghost-rep", "ladder"}), frozenset({"heap"}))

    async def current() -> Availability:
        return available

    async def algorithms():
        return ALGORITHMS

    monkeypatch.setattr(practice_availability, "availability", current)
    monkeypatch.setattr(practice_availability.signal_definition_repository, "fetch_algorithms", algorithms)
    return available


def test_availability_answers_for_modalities_algorithms_and_drills() -> None:
    available = Availability(frozenset({"mcq"}), frozenset({"heap"}))
    assert not available.modality_enabled("mcq") and available.modality_enabled("total-recall")
    assert not available.algorithm_enabled("heap")
    # An unknown algorithm is never blocked by an algorithm switch.
    assert available.algorithm_enabled(None) and available.algorithm_enabled("") and available.algorithm_enabled("default")
    drills = [{"id": "a", "tags": ["skill-map", "heap"]}, {"id": "b", "tags": ["skill-map", "sliding-window"]}, {"id": "c", "algorithmSlug": "heap"}]
    assert [drill["id"] for drill in available.drills(drills)] == ["b"]


def test_ensure_enabled_names_what_is_off() -> None:
    available = Availability(frozenset({"ghost-rep"}), frozenset({"heap"}))
    with pytest.raises(PracticeDisabledError) as modality:
        ensure_enabled(available, "ghost-rep", "sliding-window")
    with pytest.raises(PracticeDisabledError) as algorithm:
        ensure_enabled(available, "total-recall", "heap")
    assert (modality.value.code, modality.value.subject, modality.value.message) == (
        "modality_disabled", "ghost-rep", "Ghost reps is switched off in /admin.",
    )
    assert (algorithm.value.code, algorithm.value.subject) == ("algorithm_disabled", "heap")
    ensure_enabled(available, "total-recall", "sliding-window")


async def test_settings_validate_modalities_and_algorithms(monkeypatch) -> None:
    async def algorithms():
        return ALGORITHMS

    saved = {}

    async def save(key, value, version):
        saved[key] = value
        return version + 1

    monkeypatch.setattr(app_settings_service.signal_definition_repository, "fetch_algorithms", algorithms)
    monkeypatch.setattr(app_settings_service.app_setting_repository, "save_setting", save)

    with pytest.raises(app_settings_service.SettingsValidationError) as modality:
        await app_settings_service.update_section("practice", {"disabledModalities": ["poetry"]}, 0)
    with pytest.raises(app_settings_service.SettingsValidationError) as algorithm:
        await app_settings_service.update_section("practice", {"disabledAlgorithms": ["origami"]}, 0)
    result = await app_settings_service.update_section(
        "practice", {"disabledModalities": ["ladder", "mcq", "mcq"], "disabledAlgorithms": [" heap ", "heap"]}, 0
    )

    assert "Unknown modalities: poetry" in str(modality.value.errors)
    assert algorithm.value.errors == {"disabledAlgorithms": "Unknown algorithms: origami."}
    # Stored in canonical order, without duplicates.
    assert (result["value"]["disabledModalities"], result["value"]["disabledAlgorithms"]) == (["mcq", "ladder"], ["heap"])
    assert saved["practice"]["disabledAlgorithms"] == ["heap"]


def _stage(rows: list[dict], enabled: set[str]) -> str:
    attempts = flow_control.attempts_from_history(list(reversed(rows)))
    return flow_control.next_stage(attempts, flow_control.summarize(attempts), frozenset(enabled))[0]


def test_flow_skips_switched_off_modalities() -> None:
    every = set(flow_control.MODALITIES)
    missed_recall = [submission("total-recall", successful=False, score=40, missed=2)]
    assert _stage(missed_recall, every) == "ghost"
    # Ghost is off: the repair passes to the stage after ghost.
    assert _stage(missed_recall, every - {"ghost-rep"}) == "multiple-choice"
    assert _stage([], every - {"total-recall"}) == "multiple-choice"
    # An untested modality that is off is not "proved".
    proven_recall = [submission("total-recall", score=95)]
    assert _stage(proven_recall, every - {"mcq"}) == "microdrill"
    with pytest.raises(PracticeDisabledError):
        _stage([], set())


async def test_generators_refuse_switched_off_modalities_and_algorithms(switched_off) -> None:
    with pytest.raises(PracticeDisabledError, match="Ghost|ladder|Ladder|heap"):
        from app.models import SlidingWindowLadderRequest
        from app.services import sliding_window_ladder_service

        await sliding_window_ladder_service.generate_ladder_question(
            SlidingWindowLadderRequest(cardTitle="Window", technique="fixed", rungIndex=0, rep=1)
        )
    with pytest.raises(PracticeDisabledError) as drill:
        await micro_drill_service.generate_flow_micro_drill(
            FlowMicroDrillRequest(cardTitle="Heap", prompt="p", target="t", tags=["skill-map", "heap"])
        )
    with pytest.raises(PracticeDisabledError) as mcq:
        await multiple_choice_service.generate_multiple_choice_drills(
            MultipleChoiceDrillsRequest(specimen={"tags": ["skill-map", "heap"]})
        )
    with pytest.raises(PracticeDisabledError) as deck:
        await problem_practice_service.problem_drills_for_algorithm("heap")
    with pytest.raises(PracticeDisabledError) as skill_map:
        await coach_orchestration_service.coach_skill_map_drills(
            SkillMapDrillsRequest(skillMap=[SkillMapNode(algorithm="Heap / Priority Queue")])
        )
    assert drill.value.subject == mcq.value.subject == deck.value.subject == skill_map.value.subject == "heap"


async def test_decks_leave_switched_off_algorithms_out(switched_off, monkeypatch) -> None:
    excluded = {}

    async def random_rows(count, *, exclude_algorithms=None, core_families_only=False, family_slugs=None):
        excluded["random"] = exclude_algorithms
        return []

    async def playlist(_slug, _order):
        return {"drills": [{"id": "a", "tags": ["heap"]}, {"id": "b", "tags": ["sliding-window"]}], "llmUsed": False}

    seen = {}

    async def generate(body, **_kwargs):
        seen["nodes"] = [node.algorithm for node in body.skillMap]
        return {"drills": [{"id": "x", "tags": ["skill-map", "sliding-window"]}, {"id": "y", "tags": ["skill-map", "heap"]}], "llmUsed": True}

    async def summary(_body):
        return {}

    monkeypatch.setattr(problem_practice_service, "fetch_random_problem_practice_rows", random_rows)
    monkeypatch.setattr(problem_practice_service, "_static_playlist_drills", playlist)
    monkeypatch.setattr(coach_orchestration_service.drill_generation_service, "coach_skill_map_drills", generate)
    monkeypatch.setattr(coach_orchestration_service.history_service, "load_skill_map_generation_summary", summary)

    await problem_practice_service.random_problem_drills(5)
    listed = await problem_practice_service.static_playlist_drills("google")
    generated = await coach_orchestration_service.coach_skill_map_drills(
        SkillMapDrillsRequest(skillMap=[SkillMapNode(algorithm="Sliding Window"), SkillMapNode(algorithm="Heap / Priority Queue")])
    )

    assert excluded["random"] == ["heap"]
    assert [drill["id"] for drill in listed["drills"]] == ["b"]
    assert seen["nodes"] == ["Sliding Window"] and [drill["id"] for drill in generated["drills"]] == ["x"]


def test_switched_off_requests_are_a_409(switched_off) -> None:
    with TestClient(create_app()) as client:
        ladder = client.post("/api/coach/sliding-window-ladder", json={"cardTitle": "W", "technique": "fixed", "rungIndex": 0, "rep": 1})
        deck = client.get("/api/coach/problem-drills/heap")
    assert ladder.status_code == 409
    assert ladder.json()["detail"] == {"code": "modality_disabled", "subject": "ladder", "message": "The ladder is switched off in /admin."}
    assert deck.status_code == 409 and deck.json()["detail"]["code"] == "algorithm_disabled"


async def test_grading_refuses_an_answer_for_a_switched_off_modality_or_algorithm(switched_off, monkeypatch) -> None:
    from types import SimpleNamespace

    from app.models import AttemptCreate
    from app.services.evaluation import pipeline

    class Builder:
        def __init__(self, algorithm: str):
            self.algorithm = algorithm

        async def build(self, _body):
            return SimpleNamespace(algorithm_slug=self.algorithm)

    monkeypatch.setitem(pipeline.CONTEXT_BUILDERS, "ghost-rep", Builder("sliding-window"))
    monkeypatch.setitem(pipeline.CONTEXT_BUILDERS, "total-recall", Builder("heap"))
    with pytest.raises(PracticeDisabledError) as ghost:
        await pipeline.evaluate(AttemptCreate(mode="main-recall", cardId="c", modality="ghost-rep", userAnswer="a"))
    with pytest.raises(PracticeDisabledError) as recall:
        await pipeline.evaluate(AttemptCreate(mode="main-recall", cardId="c", modality="total-recall", userAnswer="a"))
    assert (ghost.value.code, recall.value.code) == ("modality_disabled", "algorithm_disabled")
