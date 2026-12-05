"""Migrations 0021-0023: questions get their own tables after 0020 removed submission tags.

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
from app.contracts.question_rows import CodeQuestion
from app.migrations import runner

LEGACY_COLUMNS = (
    "correct_answer", "generated_card", "generated_card_id", "category_tags", "problem_slug",
    "multiple_choice_problem_id", "exercise_id",
)

# The reader join as of 0022 (the app's own reader has moved on with later revisions).
_READER_AT_0022 = """(
    SELECT
        s.*,
        s.card_id AS generated_card_id,
        s.mcq_question_id AS multiple_choice_problem_id,
        COALESCE(s.microdrill_question_id, s.ladder_question_id) AS exercise_id,
        COALESCE(s.card_id, s.mcq_question_id, s.microdrill_question_id, s.ladder_question_id) AS card_key,
        COALESCE(sq_recall.problem_slug, sq_ghost.problem_slug) AS problem_slug,
        COALESCE(sq_recall.card, sq_ghost.card, sq_mcq.legacy_card) AS generated_card,
        -- The card's title, or for an exercise the title of the card it was generated for.
        COALESCE(
            NULLIF(COALESCE(sq_recall.card, sq_ghost.card, sq_mcq.legacy_card)->>'title', ''),
            NULLIF(COALESCE(sq_microdrill.metadata, sq_ladder.metadata)->>'cardTitle', '')
        ) AS card_title,
        COALESCE(
            sq_recall.target,
            sq_ghost.target,
            sq_microdrill.reference,
            sq_ladder.reference,
            (
                SELECT sq_mcq.correct_choice_id || '. ' || (choice->>'text')
                FROM jsonb_array_elements(sq_mcq.choices) AS choice
                WHERE choice->>'id' = sq_mcq.correct_choice_id
                LIMIT 1
            )
        ) AS correct_answer,
        COALESCE(sq_recall.tags, sq_ghost.tags, sq_mcq.tags, '{}'::text[]) || s.context_tags AS category_tags
    FROM submission s
    LEFT JOIN recall_question sq_recall ON sq_recall.id = s.recall_question_id
    LEFT JOIN ghost_question sq_ghost ON sq_ghost.id = s.ghost_question_id
    LEFT JOIN mcq_question sq_mcq ON sq_mcq.id = s.mcq_question_id
    LEFT JOIN microdrill_question sq_microdrill ON sq_microdrill.id = s.microdrill_question_id
    LEFT JOIN ladder_question sq_ladder ON sq_ladder.id = s.ladder_question_id
)"""

WINDOW_CARD = {
    "id": "core-algorithm-fx_window", "title": "Window", "prompt": "Recall the window.",
    "tags": ["skill-map", "core-algorithm", "sliding-window"], "solution": "def w():\n    return 1",
    "templateTargets": {"algorithm": "def w():\n    pass"},
}
MCQ_CARD = {
    "id": "fx-mcq-1", "title": "Shrink", "question": "When does it shrink?", "tags": ["skill-map", "skill-map-mcq", "sliding-window"],
    "choices": [{"id": "A", "text": "While invalid"}, {"id": "B", "text": "Never"}], "correctChoiceId": "A",
}

# (name, modality, columns): what each submission looked like before main's 0020.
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
    # No source problem, but its tags name an algorithm.
    ("tagged", "total-recall", {
        "generated_card_id": "fx-tagged", "correct_answer": "def t(): ...", "category_tags": ["skill-map", "fx-algo", "template-full"],
    }),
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
        "category_tags": ["skill-map", "skill-map-mcq", "fx-algo", "mode-multiple-choice"],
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
    # Main's 0020 discarded per-answer tags. The new question migration can recover
    # only the tags retained on each card snapshot.
    for row in before.values():
        card = row["generated_card"]
        row["category_tags"] = list(card.get("tags") or []) if isinstance(card, dict) else []
    await _upgrade(url, "0022")
    conn = await asyncpg.connect(url)
    try:
        rebuilt = {
            row["id"]: _legacy(row)
            for row in await conn.fetch(f"SELECT id, {', '.join(LEGACY_COLUMNS)} FROM {_READER_AT_0022} a")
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
    assert len(result["recall"]) == 4
    question = result["recall"][template["recall_question_id"]]
    assert (question["problem_slug"], question["target"], question["target_kind"]) == ("fx_window", "def w():\n    pass", None)
    assert (question["title"], question["prompt"]) == ("Window", "Recall the window.")
    assert list(question["tags"]) == WINDOW_CARD["tags"] and _decoded(question["card"]) == WINDOW_CARD
    assert list(template["context_tags"]) == []
    assert template["card_id"] == WINDOW_CARD["id"]

    # The old per-answer tags were dropped by 0020; only card tags can be recovered.
    drifted = submissions[ids["drifted_tags"]]
    assert list(result["recall"][drifted["recall_question_id"]]["tags"]) == WINDOW_CARD["tags"]
    assert list(drifted["context_tags"]) == []

    bare = result["recall"][submissions[ids["bare"]]["recall_question_id"]]
    assert (bare["problem_slug"], bare["target"], bare["card"]) == (None, "", None)

    (ghost,) = result["ghost"]
    assert ghost["target"] == "    return 1" and list(submissions[ids["ghost"]]["context_tags"]) == []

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
    await _upgrade(url, "0021")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(
            "UPDATE ghost_question SET target = 'changed' WHERE id = (SELECT ghost_question_id FROM submission WHERE id = $1)",
            ids["ghost"],
        )
    finally:
        await conn.close()
    try:
        await _upgrade(url, "0022")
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
def test_0022_keeps_the_old_columns_when_a_question_does_not_match() -> None:
    result = _run(_mismatch_stops_the_drop)
    assert result["error"] is not None and f"submission {result['ids']['ghost']}: correct_answer" in result["error"]
    assert result["version"] == "0021" and result["kept"] is True


async def _orphan_mcq_stops_0021(url: str) -> str | None:
    await _upgrade(url, "0019")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute("INSERT INTO submission (answer, modality) VALUES ('a', 'mcq')")
    finally:
        await conn.close()
    try:
        await _upgrade(url, "0021")
    except RuntimeError as exc:
        return str(exc)
    return None


@pytest.mark.integration
def test_0021_refuses_an_mcq_answer_without_its_question() -> None:
    error = _run(_orphan_mcq_stops_0021)
    assert error is not None and "an MCQ answer with no stored question" in error


async def _algorithms_replace_tags(url: str) -> dict:
    ids, _before = await _seed_at_0019(url)
    await _upgrade(url, "0022")
    conn = await asyncpg.connect(url)
    try:
        template_question = await conn.fetchval("SELECT recall_question_id FROM submission WHERE id = $1", ids["template"])
        # The template question again, differing only by its tags: after 0023 the two are one.
        duplicate = await conn.fetchval(
            """
            INSERT INTO recall_question (problem_slug, title, prompt, target, target_kind, tags, card, content_hash)
            SELECT problem_slug, title, prompt, target, target_kind, ARRAY['other'], card, repeat('d', 64)
            FROM recall_question WHERE id = $1
            RETURNING id
            """,
            template_question,
        )
        ids["duplicate"] = await conn.fetchval(
            "INSERT INTO submission (answer, modality, recall_question_id) VALUES ('a', 'total-recall', $1) RETURNING id", duplicate,
        )
    finally:
        await conn.close()
    await _upgrade(url, "0023")
    conn = await asyncpg.connect(url)
    try:
        return {
            "ids": ids,
            "template_question": template_question,
            "duplicate": duplicate,
            "submissions": {row["id"]: dict(row) for row in await conn.fetch("SELECT * FROM submission")},
            "recall": {row["id"]: dict(row) for row in await conn.fetch("SELECT * FROM recall_question")},
            "ghost": [dict(row) for row in await conn.fetch("SELECT * FROM ghost_question")],
            "mcq": {row["id"]: row["algorithm_slug"] for row in await conn.fetch("SELECT id, algorithm_slug FROM mcq_question")},
            "tag_columns": [tuple(row) for row in await conn.fetch(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE column_name IN ('tags', 'context_tags') "
                "AND table_name IN ('submission', 'recall_question', 'ghost_question', 'mcq_question')"
            )],
        }
    finally:
        await conn.close()


@pytest.mark.integration
def test_0023_gives_every_question_its_algorithm_and_drops_the_tags() -> None:
    result = _run(_algorithms_replace_tags)
    ids, submissions, recall = result["ids"], result["submissions"], result["recall"]
    assert result["tag_columns"] == []

    def question_of(name: str) -> dict:
        return recall[submissions[ids[name]]["recall_question_id"]]

    # From the source problem; else from the first answer's tags; else none.
    assert question_of("template")["algorithm_slug"] == "fx-algo"
    (ghost,) = result["ghost"]
    assert ghost["algorithm_slug"] == "fx-algo"
    assert question_of("tagged")["algorithm_slug"] is None
    assert question_of("bare")["algorithm_slug"] is None
    # The MCQ cards have no known algorithm, and 0020 discarded their answer tags.
    assert result["mcq"] == {"fx-mcq-1": None, "fx-mcq-2": None}

    # Questions that differed only by tags are one row, and their answers point at it.
    assert result["duplicate"] not in recall
    assert submissions[ids["duplicate"]]["recall_question_id"] == result["template_question"]

    # The stored hash is the one the app computes, so the app finds these rows again.
    template = question_of("template")
    app_question = CodeQuestion(
        target=template["target"], problem_slug=template["problem_slug"], algorithm_slug=template["algorithm_slug"],
        title=template["title"], prompt=template["prompt"], target_kind=template["target_kind"],
        card=_decoded(template["card"]),
    )
    assert template["content_hash"] == app_question.content_hash()


async def _preserve_main_0020_legacy_rows(url: str) -> dict:
    await _seed_at_0019(url)
    conn = await asyncpg.connect(url)
    try:
        drill_id = await conn.fetchval(
            """INSERT INTO submission
                (answer, modality, problem_slug, generated_card_id, generated_card, correct_answer)
                VALUES ('answer', 'microdrill', 'fx_window', $1, $2::jsonb, 'legacy reference')
                RETURNING id""",
            WINDOW_CARD["id"], json.dumps(WINDOW_CARD),
        )
        mcq_id = await conn.fetchval(
            """INSERT INTO submission (answer, modality, multiple_choice_problem_id, correct_answer)
                VALUES ('A', 'mcq', 'fx-mcq-1', 'legacy answer copy') RETURNING id"""
        )
    finally:
        await conn.close()

    await _upgrade(url, "0023")
    conn = await asyncpg.connect(url)
    try:
        drill = dict(await conn.fetchrow(
            """SELECT s.microdrill_question_id, s.modality_context, q.reference, q.algorithm_slug, q.metadata
               FROM submission s JOIN microdrill_question q ON q.id = s.microdrill_question_id
               WHERE s.id = $1""", drill_id,
        ))
        mcq = dict(await conn.fetchrow(
            "SELECT mcq_question_id, modality_context FROM submission WHERE id = $1", mcq_id,
        ))
        # The reader's card as of 0023 (a later revision moved legacy copies off the submission).
        mcq["reader_card"] = await conn.fetchval(
            """SELECT CASE WHEN s.modality_context ? 'legacyCard'
                       THEN NULLIF(s.modality_context->'legacyCard', 'null'::jsonb) ELSE q.legacy_card END
               FROM submission s JOIN mcq_question q ON q.id = s.mcq_question_id WHERE s.id = $1""", mcq_id,
        )
        return {"drill": drill, "mcq": mcq}
    finally:
        await conn.close()


@pytest.mark.integration
def test_question_upgrade_preserves_legacy_drills_and_mcq_answer_copies() -> None:
    result = _run(_preserve_main_0020_legacy_rows)
    drill, mcq = result["drill"], result["mcq"]
    assert drill["microdrill_question_id"].startswith("legacy-microdrill-")
    assert (drill["reference"], drill["algorithm_slug"]) == ("legacy reference", "fx-algo")
    assert _decoded(drill["metadata"])["fromLegacySubmission"] is True
    assert _decoded(drill["modality_context"])["legacyProblemSlug"] == "fx_window"
    assert mcq["mcq_question_id"] == "fx-mcq-1"
    assert _decoded(mcq["modality_context"])["legacyCorrectAnswer"] == "legacy answer copy"
    assert _decoded(mcq["modality_context"])["legacyCard"] is None
    assert mcq["reader_card"] is None
