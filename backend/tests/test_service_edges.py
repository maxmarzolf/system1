"""Fallback and failure branches across the smaller services."""

from __future__ import annotations

import pytest

from app.core.signals import registry as signal_registry
from app.core.llm import LlmUnavailableError
from app.models import AttemptCreate, InlineCompletionRequest
from app.services import inline_completion_service


pytestmark = pytest.mark.usefixtures("generation_settings")


def test_unknown_deterministic_implementation() -> None:
    with pytest.raises(KeyError, match="Unknown deterministic implementation"):
        signal_registry.get_implementation("nope")


# ── inline completion ──


@pytest.fixture
def completion_llm(monkeypatch):
    state: dict = {"result": None, "error": None}
    monkeypatch.setattr(inline_completion_service, "resolve_available_llm_provider", lambda requested: "openai")
    monkeypatch.setattr(inline_completion_service, "llm_provider_available", lambda provider: True)

    def call(*_args):
        if state["error"]:
            raise state["error"]
        return state["result"]

    monkeypatch.setattr(inline_completion_service, "call_llm_json", call)
    return state


@pytest.mark.parametrize(
    ("result", "prediction"),
    [(None, ""), ({"completion": 3}, ""), ({"completion": "```py\nx\n```"}, ""), ({"completion": "x" * 700}, "x" * 600)],
)
async def test_inline_completion_sanitizes_output(completion_llm, result, prediction) -> None:
    completion_llm["result"] = result
    response = await inline_completion_service.generate_inline_completion(InlineCompletionRequest(prefix="def f(", suffix=""))
    assert response.prediction == prediction


async def test_inline_completion_wraps_provider_crashes(completion_llm) -> None:
    completion_llm["error"] = RuntimeError("socket closed")
    with pytest.raises(inline_completion_service.InlineCompletionGenerationError):
        await inline_completion_service.generate_inline_completion(InlineCompletionRequest(prefix="x", suffix=""))
