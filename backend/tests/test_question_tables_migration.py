"""Migrations 0020/0021: questions get their own tables, without losing a value.

Each test builds a throwaway database at 0019, stores one submission of every question shape the
app has written (template targets, cards whose tags weren't filed first, answers without a card,
MCQs with and without the card older clients sent, a stored microdrill), and upgrades.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable

import asyncpg
import pytest
from alembic import command
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import settings
from app.migrations import runner
from app.repositories.question_repository import SUBMISSION_WITH_QUESTION

LEGACY_COLUMNS = (
    "correct_answer", "generated_card", "generated_card_id", "category_tags", "problem_slug",
    "multiple_choice_problem_id", "exercise_id",
)

WINDOW_CARD = {
    "id": "core-algorithm-fx_window", "title": "Window", "prompt": "Recall the window.",
    "tags": ["skill-map", "core-algorithm", "sliding-window"], "solution": "def w():\n    return 1",
    "templateTargets": {"algorithm": "def w():\n    pass"},
}
MCQ_CARD = {
    "id": "fx-mcq-1", "title": "Shrink", "question": "When does it shrink?", "tags": ["skill-map", "skill-map-mcq", "sliding-window"],
    "choices": [{"id": "A", "text": "While invalid"}, {"id": "B", "text": "Never"}], "correctChoiceId": "A",
}

# (name, modality, columns): what each submission looked like before 0020.
SUBMISSIONS = (
    # A template target, answered twice: one question row.
    ("template", "total-recall", {
        "generated_card_id": WINDOW_CARD["id"], "generated_card": WINDOW_CARD, "problem_slug": "fx_window",
        "correct_answer": "def w():\n    pass",
        "category_tags": [*WINDOW_CARD["tags"], "template-algorithm", "target-algorithm"],
    }),
    ("template_again", "total-recall", {
        "generated_card_id": WINDOW_CARD["id"], "generated_card": WINDOW_CARD, "problem_slug": "fx_window",
        "correct_answer": "def w():\n    pass",
        "category_tags": [*WINDOW_CARD["tags"], "template-algorithm", "target-algorithm"],
    }),
    # Filed under different tags than the card snapshot carries (older clients).
    ("drifted_tags", "total-recall", {
        "generated_card_id": WINDOW_CARD["id"], "generated_card": WINDOW_CARD, "problem_slug": "fx_window",
        "correct_answer": "def w():\n    return 1",
        "category_tags": ["skill-map", "windows", "template-full"],
    }),
    # A test fixture: no card, no problem, no expected answer.
    ("bare", "total-recall", {"generated_card_id": "fx-card", "category_tags": ["skill-map"]}),
    # A ghost rep over a subset of lines.
    ("ghost", "ghost-rep", {
        "generated_card_id": WINDOW_CARD["id"], "generated_card": WINDOW_CARD, "problem_slug": "fx_window",
        "correct_answer": "    return 1", "category_tags": [*WINDOW_CARD["tags"], "mode-flow", "flow-cycle-1"],
    }),
    ("mcq_with_card", "mcq", {
        "generated_card_id": "fx-mcq-1", "generated_card": MCQ_CARD, "multiple_choice_problem_id": "fx-mcq-1",
        "correct_answer": "A. While invalid",
        "category_tags": [*MCQ_CARD["tags"], "mode-multiple-choice", "source-card", "flow-random"],
    }),
    ("mcq_without_card", "mcq", {
        "multiple_choice_problem_id": "fx-mcq-2", "correct_answer": "B. Sometimes",
        "category_tags": ["skill-map", "skill-map-mcq", "generic", "mode-multiple-choice"],
    }),
    ("microdrill", "microdrill", {
        "generated_card_id": WINDOW_CARD["id"], "generated_card": WINDOW_CARD, "exercise_id": "microdrill-fx-1",
        "correct_answer": "def f():\n    return 1", "category_tags": [*WINDOW_CARD["tags"], "mode-flow"],
    }),
)


def _url(name: str) -> str:
    return settings.database_url.rsplit("/", 1)[0] + "/" + name


async def _upgrade(url: str, target: str) -> None:
    config = runner.alembic_config(url)
    engine = create_async_engine(config.get_main_option("sqlalchemy.url"), poolclass=pool.NullPool)
    try:
        async with engine.connect() as connection:
            def run(sync_connection):
                config.attributes["connection"] = sync_connection
                command.upgrade(config, target)
            await connection.run_sync(run)
            await connection.commit()
    finally:
        await engine.dispose()


def _decoded(value):
    return json.loads(value) if isinstance(value, str) else value


def _legacy(row) -> dict:
    """The legacy columns of a row, with the card snapshot decoded (asyncpg returns JSONB as text).
    A missing expected answer reads back as "" (every reader treats the two the same)."""
    values = {column: _decoded(row[column]) if column == "generated_card" else row[column] for column in LEGACY_COLUMNS}
    return {**values, "correct_answer": values["correct_answer"] or ""}


async def _seed_at_0019(url: str) -> tuple[dict[str, int], dict[int, dict]]:
    await _upgrade(url, "0019")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute("INSERT INTO algorithm (slug, name) VALUES ('fx-algo', 'Fx')")
        await conn.execute(
            "INSERT INTO problem (slug, algorithm_slug, title, difficulty, code, source_type) "
            "VALUES ('fx_window', 'fx-algo', 'Window', 'Easy', 'def w():\n    return 1', 'core-catalog')"
        )
        for question_id, text, key in (("fx-mcq-1", "When does it shrink?", "A"), ("fx-mcq-2", "Why?", "B")):
            await conn.execute(
                "INSERT INTO multiple_choice_problem (id, question_text, choices, correct_choice_id, fingerprint) "
                "VALUES ($1, $2, $3::jsonb, $4, $1)",
                question_id, text,
                json.dumps([{"id": "A", "text": "While invalid"}, {"id": "B", "text": "Sometimes" if question_id == "fx-mcq-2" else "Never"}]),
                key,
            )
        await conn.execute(
            "INSERT INTO generated_exercise (id, modality, prompt, reference) VALUES ('microdrill-fx-1', 'microdrill', 'Fill it.', $1)",
            "def f():\n    return 1",
        )
        ids = {}
        for name, modality, columns in SUBMISSIONS:
            names = ["answer", "modality", *columns]
            values = ["a", modality, *(json.dumps(v) if isinstance(v, dict) else v for v in columns.values())]
            casts = ["", "", *("::jsonb" if isinstance(v, dict) else "" for v in columns.values())]
            placeholders = ", ".join(f"${i}{cast}" for i, cast in enumerate(casts, 1))
            ids[name] = await conn.fetchval(
                f"INSERT INTO submission ({', '.join(names)}) VALUES ({placeholders}) RETURNING id", *values,
            )
        before = {
            row["id"]: _legacy(row) for row in await conn.fetch(f"SELECT id, {', '.join(LEGACY_COLUMNS)} FROM submission")
        }
        return ids, before
    finally:
        await conn.close()


async def _in_scratch_database(body: Callable[[str], Awaitable[object]]) -> object:
    name = f"fx_questions_{uuid.uuid4().hex[:12]}"
    admin = await asyncpg.connect(settings.database_url)
    try:
        await admin.execute(f'CREATE DATABASE "{name}"')
        try:
            return await body(_url(name))
        finally:
            await admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    finally:
        await admin.close()


def _run(body: Callable[[str], Awaitable[object]]):
    try:
        return asyncio.run(_in_scratch_database(body))
    except (OSError, asyncpg.PostgresError) as exc:  # pragma: no cover - environment-dependent integration guard
        pytest.skip(f"Postgres not available for integration test: {exc}")


async def _migrate_and_read(url: str) -> dict:
    ids, before = await _seed_at_0019(url)
    await _upgrade(url, "0021")
    conn = await asyncpg.connect(url)
    try:
        rebuilt = {
            row["id"]: _legacy(row)
            for row in await conn.fetch(f"SELECT id, {', '.join(LEGACY_COLUMNS)} FROM {SUBMISSION_WITH_QUESTION} a")
        }
        columns = {row["column_name"] for row in await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'submission'")}
        return {
            "ids": ids,
            "before": before,
            "rebuilt": rebuilt,
            "columns": columns,
            "submissions": {row["id"]: dict(row) for row in await conn.fetch("SELECT * FROM submission")},
            "recall": {row["id"]: dict(row) for row in await conn.fetch("SELECT * FROM recall_question")},
            "ghost": [dict(row) for row in await conn.fetch("SELECT * FROM ghost_question")],
            "mcq": {row["id"]: dict(row) for row in await conn.fetch("SELECT id, tags, legacy_card FROM mcq_question")},
            "microdrills": [row["id"] for row in await conn.fetch("SELECT id FROM microdrill_question")],
            "generated_exercise": await conn.fetchval("SELECT to_regclass('generated_exercise')"),
            "constraints": {row["conname"] for row in await conn.fetch(
                "SELECT conname FROM pg_constraint WHERE conrelid = 'submission'::regclass")},
        }
    finally:
        await conn.close()


@pytest.mark.integration
def test_every_question_moves_to_its_table_and_reads_back_identically() -> None:
    result = _run(_migrate_and_read)
    ids, submissions = result["ids"], result["submissions"]

    # Through the reader join, every submission shows exactly what its old columns held, except the
    # microdrill's card: it was the card the drill was generated for, not its question.
    microdrill = ids["microdrill"]
    assert result["rebuilt"][microdrill]["generated_card"] is None
    result["before"][microdrill]["generated_card"] = None
    assert result["rebuilt"] == result["before"]
    assert not set(LEGACY_COLUMNS) & result["columns"] and "submission_id" not in result["columns"]
    assert {"submission_one_question_check", "submission_question_modality_check"} <= result["constraints"]

    # The same question answered twice is one row; a different target or tags is another.
    template = submissions[ids["template"]]
    assert template["recall_question_id"] == submissions[ids["template_again"]]["recall_question_id"]
    assert len(result["recall"]) == 3
    question = result["recall"][template["recall_question_id"]]
    assert (question["problem_slug"], question["target"], question["target_kind"]) == ("fx_window", "def w():\n    pass", "algorithm")
    assert (question["title"], question["prompt"]) == ("Window", "Recall the window.")
    assert list(question["tags"]) == WINDOW_CARD["tags"] and _decoded(question["card"]) == WINDOW_CARD
    assert list(template["context_tags"]) == ["template-algorithm", "target-algorithm"]
    assert template["card_id"] == WINDOW_CARD["id"]

    # Tags the card didn't carry first: the question takes the ones before the first context tag.
    drifted = submissions[ids["drifted_tags"]]
    assert list(result["recall"][drifted["recall_question_id"]]["tags"]) == ["skill-map", "windows"]
    assert list(drifted["context_tags"]) == ["template-full"]

    bare = result["recall"][submissions[ids["bare"]]["recall_question_id"]]
    assert (bare["problem_slug"], bare["target"], bare["card"]) == (None, "", None)

    (ghost,) = result["ghost"]
    assert ghost["target"] == "    return 1" and list(submissions[ids["ghost"]]["context_tags"]) == ["mode-flow", "flow-cycle-1"]

    # MCQs: the card older clients sent names the question's tags; without one, every tag is context.
    assert list(result["mcq"]["fx-mcq-1"]["tags"]) == MCQ_CARD["tags"]
    assert _decoded(result["mcq"]["fx-mcq-1"]["legacy_card"]) == MCQ_CARD
    assert list(result["mcq"]["fx-mcq-2"]["tags"]) == [] and result["mcq"]["fx-mcq-2"]["legacy_card"] is None
    assert submissions[ids["mcq_without_card"]]["mcq_question_id"] == "fx-mcq-2"

    # Exercises move to their modality's table.
    assert result["microdrills"] == ["microdrill-fx-1"] and result["generated_exercise"] is None
    assert submissions[ids["microdrill"]]["microdrill_question_id"] == "microdrill-fx-1"


async def _mismatch_stops_the_drop(url: str) -> dict:
    ids, _before = await _seed_at_0019(url)
    await _upgrade(url, "0020")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(
            "UPDATE ghost_question SET target = 'changed' WHERE id = (SELECT ghost_question_id FROM submission WHERE id = $1)",
            ids["ghost"],
        )
    finally:
        await conn.close()
    try:
        await _upgrade(url, "0021")
        error = None
    except RuntimeError as exc:
        error = str(exc)
    conn = await asyncpg.connect(url)
    try:
        return {
            "ids": ids,
            "error": error,
            "version": await conn.fetchval("SELECT version_num FROM alembic_version"),
            "kept": await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'submission' AND column_name = 'correct_answer')"
            ),
        }
    finally:
        await conn.close()


@pytest.mark.integration
def test_0021_keeps_the_old_columns_when_a_question_does_not_match() -> None:
    result = _run(_mismatch_stops_the_drop)
    assert result["error"] is not None and f"submission {result['ids']['ghost']}: correct_answer" in result["error"]
    assert result["version"] == "0020" and result["kept"] is True


async def _orphan_mcq_stops_0020(url: str) -> str | None:
    await _upgrade(url, "0019")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute("INSERT INTO submission (answer, modality) VALUES ('a', 'mcq')")
    finally:
        await conn.close()
    try:
        await _upgrade(url, "0020")
    except RuntimeError as exc:
        return str(exc)
    return None


@pytest.mark.integration
def test_0020_refuses_an_mcq_answer_without_its_question() -> None:
    error = _run(_orphan_mcq_stops_0020)
    assert error is not None and "an MCQ answer with no stored question" in error
