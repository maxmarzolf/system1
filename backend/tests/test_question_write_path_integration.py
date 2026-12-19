"""Saving an answer stores the question it answered (once) and points the submission at it."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core.jev import JevResponse
from app.main import create_app
from app.services.evaluation import pipeline


class _FakeJev:
    async def system_one(self, state, questions):
        answers = {}
        for key, question in questions.items():
            if question["type"] == "noul":
                answers[key] = {"type": "noul", "noul": 0.5}
            elif question["type"] == "score":
                answers[key] = {"type": "score", "score": 1.0, "confidence": 0.7}
            else:
                answers[key] = {"type": "choice", "choice": next(iter(question["criteria"])), "confidence": 0.9}
        return JevResponse(model="jev-itest", answers=answers, request_id="req-itest")


@pytest.fixture(autouse=True)
def fake_grading(monkeypatch):
    """Jev answers locally, and no feedback LLM is called."""
    async def no_feedback(*_args, **_kwargs):
        return None

    monkeypatch.setattr(pipeline, "jev_gateway_factory", lambda: _FakeJev())
    monkeypatch.setattr(pipeline, "write_feedback", no_feedback)


async def _core_problem() -> dict:
    conn = await asyncpg.connect(settings.database_url)
    try:
        return dict(await conn.fetchrow(
            "SELECT problem_slug AS slug, title, question AS prompt, target AS code, algorithm_slug FROM recall_question WHERE target_kind = 'catalog' AND card->>'sourceType' = 'core-catalog' ORDER BY (card->>'displayOrder')::integer LIMIT 1"
        ))
    finally:
        await conn.close()


async def _read(interaction: str) -> dict:
    """The submissions saved under ``interaction`` with their questions; all of it is deleted afterwards."""
    conn = await asyncpg.connect(settings.database_url)
    try:
        rows = [dict(row) for row in await conn.fetch(
            """
            SELECT s.id, COALESCE(r.card_id, m.card_id) AS card_id, s.recall_question_id, s.microdrill_question_id,
                   s.mcq_question_id, r.algorithm_slug AS recall_algorithm, r.target AS recall_target,
                   r.question AS recall_prompt, r.problem_slug, r.target_kind, m.question AS drill_prompt,
                   m.reference AS drill_reference, m.metadata AS drill_metadata, m.algorithm_slug AS drill_algorithm
            FROM submission s
            LEFT JOIN recall_question r ON r.id = s.recall_question_id
            LEFT JOIN microdrill_question m ON m.id = s.microdrill_question_id
            WHERE s.flow_context->>'runId' LIKE $1 ORDER BY s.id
            """,
            f"{interaction}%",
        )]
        await conn.execute("DELETE FROM submission WHERE flow_context->>'runId' LIKE $1", f"{interaction}%")
        recall_ids = [row["recall_question_id"] for row in rows if row["recall_question_id"]]
        drill_ids = [row["microdrill_question_id"] for row in rows if row["microdrill_question_id"]]
        await conn.execute(
            "DELETE FROM recall_question q WHERE id = ANY($1::bigint[])"
            " AND NOT EXISTS (SELECT 1 FROM submission WHERE recall_question_id = q.id)",
            recall_ids,
        )
        await conn.execute(
            "DELETE FROM microdrill_question q WHERE id = ANY($1::text[])"
            " AND NOT EXISTS (SELECT 1 FROM submission WHERE microdrill_question_id = q.id)",
            drill_ids,
        )
        return {"rows": rows}
    finally:
        await conn.close()


async def _mcq(question_id: str, *, delete: bool = False) -> None:
    conn = await asyncpg.connect(settings.database_url)
    try:
        if delete:
            await conn.execute("DELETE FROM submission WHERE mcq_question_id = $1", question_id)
            await conn.execute("DELETE FROM mcq_question WHERE id = $1", question_id)
            return
        await conn.execute(
            """
            INSERT INTO mcq_question (id, question, choices, correct_choice_id, fingerprint, algorithm_slug)
            VALUES ($1, 'Pick one', '[{"id": "A", "text": "One"}, {"id": "B", "text": "Two"}]'::jsonb, 'A', $1,
                    'sliding-window')
            """,
            question_id,
        )
    finally:
        await conn.close()


def _post(client: TestClient, body: dict) -> int:
    response = client.post("/api/attempts", json={"mode": "main-recall", **body})
    assert response.status_code == 201, response.text
    return int(response.json()["attemptId"])


@pytest.mark.integration
def test_the_same_recall_question_is_stored_once_and_a_new_variant_again() -> None:
    interaction = f"itest-questions-{uuid4().hex[:8]}"
    try:
        problem = asyncio.run(_core_problem())
    except (OSError, asyncpg.PostgresError) as exc:  # pragma: no cover - environment-dependent integration guard
        pytest.skip(f"Postgres not available for integration test: {exc}")
    card_id = f"core-algorithm-{problem['slug']}"
    card = {"id": card_id, "title": problem["title"], "tags": ["skill-map", "core-algorithm"], "prompt": "Recall it."}
    base = {
        "cardId": card_id, "generatedCardId": card_id, "modality": "total-recall", "userAnswer": problem["code"],
        "categoryTags": [*card["tags"], "template-full", "target-algorithm"],
    }
    try:
        with TestClient(create_app()) as client:
            for index in range(2):
                _post(client, {**base, "question": "Recall it.", "generatedCard": card, "signals": {"flow": {"runId": f"{interaction}-{index}"}}})
            _post(client, {
                **base, "question": "Recall it again.", "generatedCard": {**card, "prompt": "Recall it again."},
                "signals": {"flow": {"runId": f"{interaction}-2"}},
            })
    finally:
        result = asyncio.run(_read(interaction))

    first, second, variant = result["rows"]
    assert first["recall_question_id"] == second["recall_question_id"] != variant["recall_question_id"]
    assert (first["problem_slug"], first["recall_prompt"], first["target_kind"]) == (problem["slug"], problem["prompt"], "full")
    assert variant["recall_prompt"] == problem["prompt"]  # client copy cannot change Jev's prompt
    assert first["recall_target"] and first["card_id"] == card_id
    # The question practises its source problem's algorithm; tags are not stored.
    assert first["recall_algorithm"] == problem["algorithm_slug"]


@pytest.mark.integration
def test_a_microdrill_without_a_stored_exercise_stores_the_browsers_copy() -> None:
    interaction = f"itest-questions-{uuid4().hex[:8]}"
    solution = "def f(nums):\n    return len(nums)"
    try:
        with TestClient(create_app()) as client:
            _post(client, {
                "cardId": "card-x", "generatedCardId": "card-x", "modality": "microdrill", "question": "Return the length.",
                "correctAnswer": solution, "userAnswer": solution,
                "generatedCard": {"id": "card-x", "tags": ["skill-map", "sliding-window"]},
                "signals": {"flow": {"runId": interaction}},
            })
    except (OSError, asyncpg.PostgresError) as exc:  # pragma: no cover - environment-dependent integration guard
        pytest.skip(f"Postgres not available for integration test: {exc}")
    finally:
        result = asyncio.run(_read(interaction))

    (row,) = result["rows"]
    assert (row["drill_prompt"], row["drill_reference"]) == ("Return the length.", solution)
    assert row["card_id"] == "card-x"  # the deck card is recorded on the drill
    metadata = row["drill_metadata"]
    assert (json.loads(metadata) if isinstance(metadata, str) else metadata) == {"fromClient": True}
    # Current clients omit categoryTags; the card snapshot still names the algorithm.
    assert row["drill_algorithm"] == "sliding-window"


@pytest.mark.integration
def test_an_mcq_answer_counts_toward_its_questions_algorithm() -> None:
    interaction = f"itest-questions-{uuid4().hex[:8]}"
    question_id = f"mcq-itest-{uuid4().hex[:10]}"
    try:
        asyncio.run(_mcq(question_id))
        with TestClient(create_app()) as client:
            _post(client, {
                "cardId": question_id, "modality": "mcq", "multipleChoiceProblemId": question_id, "selectedChoiceId": "A",
                # The tags name another algorithm; the stored question's wins.
                "categoryTags": ["skill-map", "heap-priority-queue", "mode-multiple-choice"],
                "signals": {"flow": {"runId": interaction}},
            })
            history = client.post("/api/coach/history", json={"cardId": question_id, "limit": 5}).json()
        rows = asyncio.run(_read(interaction))["rows"]
    except (OSError, asyncpg.PostgresError) as exc:  # pragma: no cover - environment-dependent integration guard
        pytest.skip(f"Postgres not available for integration test: {exc}")
    finally:
        asyncio.run(_mcq(question_id, delete=True))

    (row,) = rows
    assert row["mcq_question_id"] == question_id and row["card_id"] is None
    (entry,) = history["entries"]
    assert entry["algorithmSlug"] == "sliding-window" and "categoryTags" not in entry
