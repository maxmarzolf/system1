from __future__ import annotations

import asyncio

import asyncpg
import pytest

from app.models import SkillMapDrillsRequest, SkillMapNode, TemplateMode
from app.services.evaluation.pipeline import CONTEXT_BUILDERS, register_default_context_builders


@pytest.fixture(scope="session")
def migrated_database():
    """Create the schema before integration tests that seed rows without starting the app."""
    from app.config import settings
    from app.database import connect, disconnect

    async def bootstrap() -> None:
        await connect()
        await disconnect()

    try:
        asyncio.run(bootstrap())
    except (OSError, asyncpg.PostgresError) as exc:  # pragma: no cover - infrastructure guard
        pytest.skip(f"Postgres not available for integration test: {exc}")


@pytest.fixture(autouse=True)
def integration_schema(request):
    if request.node.get_closest_marker("integration"):
        request.getfixturevalue("migrated_database")


@pytest.fixture(autouse=True)
def everything_switched_on(request, monkeypatch):
    """Unit tests have no settings table: practice treats every modality and algorithm as on.

    Integration tests read the real practice settings.
    """
    if request.node.get_closest_marker("integration"):
        return
    from app.services import practice_availability

    async def all_on() -> practice_availability.Availability:
        return practice_availability.Availability()

    monkeypatch.setattr(practice_availability, "availability", all_on)


@pytest.fixture(autouse=True)
def default_context_builders():
    """Register context builders the way the app factory does, and undo test overrides afterwards."""
    saved = dict(CONTEXT_BUILDERS)
    CONTEXT_BUILDERS.clear()
    register_default_context_builders()
    yield
    CONTEXT_BUILDERS.clear()
    CONTEXT_BUILDERS.update(saved)


@pytest.fixture
def skill_map_request() -> SkillMapDrillsRequest:
    return SkillMapDrillsRequest(
        questionType="skill-map",
        count=2,
        templateMode=TemplateMode.algorithm,
        templateTargets={},
        llmProvider="openai",
        skillMap=[
            SkillMapNode(algorithm="sliding-window", skills=["expand-shrink"]),
            SkillMapNode(algorithm="two-pointers", skills=["left-right"]),
        ],
    )


@pytest.fixture
def progress_summary() -> dict:
    return {
        "overall": {"attemptCount": 4, "successRate": 75.0},
        "patterns": {
            "sliding-window": {"attemptCount": 3, "readiness": 62, "successRate": 66.7},
            "two-pointers": {"attemptCount": 1, "readiness": 95, "successRate": 100},
        },
    }


@pytest.fixture
def llm_drills_payload() -> dict:
    return {
        "drills": [
            {
                "id": "llm-1",
                "title": "Sliding Window Core",
                "difficulty": "medium",
                "prompt": "Algorithm: recall sliding window update loop.",
                "solution": "def solve(nums):\n    out = []\n    for n in nums:\n        {{missing}}\n    return out",
                "missing": "out.append(n)",
                "hint": "Track window state and update per element.",
                "tags": ["skill-map", "sliding-window"],
            },
            {
                "id": "llm-2",
                "title": "Two Pointers Core",
                "difficulty": "hard",
                "prompt": "Algorithm: recall pointer movement rule.",
                "solution": "def solve(nums):\n    left, right = 0, len(nums)-1\n    while left < right:\n        {{missing}}\n    return left",
                "missing": "left += 1",
                "hint": "Move one side based on the decision rule.",
                "tags": ["skill-map", "two-pointers"],
            },
        ]
    }


class ModelReplies:
    """Stands in for the model: answers each call from ``queue`` (the last reply repeats) or with
    ``answer(system_prompt, payload)``, and records every call."""

    def __init__(self) -> None:
        self.queue: list = []
        self.answer = None
        self.calls: list[dict] = []

    def __call__(self, system_prompt, payload, provider, call):
        self.calls.append({"prompt": system_prompt, "payload": payload, "provider": provider, "call": call})
        if self.answer is not None:
            return self.answer(system_prompt, payload)
        reply = self.queue.pop(0) if len(self.queue) > 1 else (self.queue[0] if self.queue else None)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def model(monkeypatch) -> ModelReplies:
    """Question generators call this instead of a provider, with no waiting between retries.

    Only OpenAI has a key, unless a test changes ``question_generation.llm_provider_available``."""
    from app.core.generator import base
    from app.services import question_generation

    replies = ModelReplies()
    monkeypatch.setattr(base, "call_llm_json_with", replies)
    monkeypatch.setattr(base.QuestionGenerator, "retry_delays_seconds", (0.0, 0.0))
    monkeypatch.setattr(question_generation, "llm_provider_available", lambda provider: provider == "openai")
    return replies


@pytest.fixture
def generation_settings(monkeypatch):
    """Generation settings without a database: the defaults, with a recognisable specimen style."""
    from app.services import app_settings_service

    settings = app_settings_service.GenerationSettingsModel(specimen={"typeHints": "include", "comments": "brief"})

    async def generation():
        return settings

    monkeypatch.setattr(app_settings_service, "generation", generation)
    return settings
