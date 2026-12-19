from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import create_app


async def _ensure_database(database_url: str) -> None:
    conn = await asyncpg.connect(database_url)
    await conn.close()


async def _fetch_question_row(database_url: str, question_id: str) -> asyncpg.Record | None:
    conn = await asyncpg.connect(database_url)
    try:
        return await conn.fetchrow(
            """
            SELECT id, question, explanation, choices, correct_choice_id, algorithm_slug, created_at
            FROM mcq_question
            WHERE id = $1
            """,
            question_id,
        )
    finally:
        await conn.close()


async def _delete_question_row(database_url: str, question_id: str) -> None:
    conn = await asyncpg.connect(database_url)
    try:
        await conn.execute("DELETE FROM mcq_question WHERE id = $1", question_id)
    finally:
        await conn.close()


@pytest.mark.integration
def test_multiple_choice_route_persists_generated_question(model) -> None:
    try:
        asyncio.run(_ensure_database(settings.database_url))
    except Exception as exc:  # pragma: no cover - environment-dependent integration guard
        pytest.skip(f"Postgres not available for integration test: {exc}")

    question = f"Which invariant prevents infinite loops in binary search? ({uuid4().hex[:10]})"
    model.queue = [{
        "title": "Binary Search Invariant",
        "skill": "bounds",
        "question": question,
        "choices": [
            {"id": "A", "text": "Use left <= right and tighten bounds each step."},
            {"id": "B", "text": "Always move both pointers together."},
            {"id": "C", "text": "Sort inside the loop before comparing."},
            {"id": "D", "text": "Reset pointers to zero after each midpoint."},
        ],
        "correctChoiceId": "A",
        "explanation": "Monotonic bounds updates guarantee termination.",
    }]
    with TestClient(create_app()) as client:
        response = client.post(
            "/api/coach/multiple-choice-drills",
            json={
                "count": 1,
                "difficulty": "Med.",
                "llmProvider": "openai",
                "specimen": {"cardTitle": "704. Binary Search", "algorithm": "Binary Search", "target": "def search(): ...", "tags": ["binary-search"]},
            },
        )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["llmUsed"] is True
    assert len(payload["drills"]) == 1
    drill = payload["drills"][0]
    question_id = drill["id"]

    row = asyncio.run(_fetch_question_row(settings.database_url, question_id))
    try:
        assert row is not None
        assert row["id"] == question_id
        assert row["question"] == question
        assert row["explanation"] == "Monotonic bounds updates guarantee termination."
        assert json.loads(row["choices"]) == drill["choices"]
        assert row["correct_choice_id"] == drill["correctChoiceId"]
        assert row["algorithm_slug"] == "binary-search"
        assert row["created_at"].tzinfo is not None
    finally:
        asyncio.run(_delete_question_row(settings.database_url, question_id))
