"""Question rows a submission points at, and the one way readers join a submission to its question.

Writes run on the submission's connection, inside its transaction. Readers select from
:data:`SUBMISSION_WITH_QUESTION` instead of ``submission``: it is every ``submission`` column plus
the question facts under the names the readers used before questions had their own tables
(``correct_answer``, ``generated_card``, ``generated_card_id``, ``category_tags``,
``problem_slug``, ``multiple_choice_problem_id``, ``exercise_id``), ``card_title`` (the card's
title; for a microdrill or ladder rung, the title of the card it was generated for) and
``card_key``, the id the coach looks practice up by (indexed).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from app.contracts.question_rows import (
    CODE_MODALITIES,
    EXERCISE_MODALITIES,
    QUESTION_COLUMNS,
    QUESTION_TABLES,
    CodeQuestion,
    context_tags,
)
from app.contracts.submission import SubmissionRecord
from app.repositories.exercise_repository import insert_exercise_row

SUBMISSION_WITH_QUESTION = """(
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

_CODE_COLUMNS = ("problem_slug", "title", "prompt", "target", "target_kind", "tags", "card", "content_hash")


async def code_question_id(conn: Any, modality: str, question: CodeQuestion) -> int:
    """The id of ``question`` in its modality's table, stored if it is new."""
    if modality not in CODE_MODALITIES:
        raise ValueError(f"{modality!r} has no code question table")
    table = QUESTION_TABLES[modality]
    return int(await conn.fetchval(
        f"""
        INSERT INTO {table} ({', '.join(_CODE_COLUMNS)})
        VALUES ((SELECT slug FROM problem WHERE slug = $1), $2, $3, $4, $5, $6::text[], $7::text::jsonb, $8)
        ON CONFLICT (content_hash) DO UPDATE SET content_hash = EXCLUDED.content_hash
        RETURNING id
        """,
        question.problem_slug,
        question.title,
        question.prompt,
        question.target,
        question.target_kind,
        list(question.tags),
        json.dumps(question.card) if question.card is not None else None,
        question.content_hash(),
    ))


async def link_question(
    conn: Any, *, modality: str, category_tags: Sequence[str], record: SubmissionRecord,
) -> tuple[str, Any, list[str]]:
    """The submission column naming the question ``record`` answered, its value (storing the
    question if it is new), and the submission's context tags."""
    column = QUESTION_COLUMNS.get(modality)
    if column is None:
        raise ValueError(f"Unknown modality {modality!r}")
    if modality in CODE_MODALITIES:
        if record.code_question is None:
            raise ValueError(f"A {modality} submission needs the question it answered")
        question_id = await code_question_id(conn, modality, record.code_question)
        return column, question_id, context_tags(category_tags, record.code_question.tags)
    if modality in EXERCISE_MODALITIES:
        exercise_id = record.exercise_id
        if not exercise_id and record.exercise_copy is not None:
            copy = record.exercise_copy
            stored = await insert_exercise_row(
                conn, modality=modality, prompt=copy.prompt, reference=copy.reference,
                metadata={"fromClient": True}, generation_trace=[], algorithm_slug=copy.algorithm_slug,
            )
            exercise_id = stored["id"]
        if not exercise_id:
            raise ValueError(f"A {modality} submission needs its exercise")
        return column, exercise_id, list(category_tags)
    if not record.mcq_question_id:
        raise ValueError("An MCQ submission needs its stored question")
    stored_tags = await conn.fetchval("SELECT tags FROM mcq_question WHERE id = $1", record.mcq_question_id)
    return column, record.mcq_question_id, context_tags(category_tags, list(stored_tags or []))
