"""Question rows a submission points at, and the one way readers join a submission to its question.

Writes run on the submission's connection, inside its transaction. Readers select from
:data:`SUBMISSION_WITH_QUESTION` instead of ``submission``: it is every ``submission`` column plus
the question facts under the names the readers used before questions had their own tables
(``correct_answer``, ``generated_card``, ``generated_card_id``, ``problem_slug``,
``multiple_choice_problem_id``, ``exercise_id``), ``algorithm_slug`` (the algorithm the question
practises, which the answer counts toward), ``modality`` (from which question FK is set; each
modality has its own question table), ``elapsed_ms`` (the time the app measured, read from the
answer's ``completionTime`` signal row; 0 when it was never measured), ``card_title`` (the card's title; for a microdrill or
ladder rung, the title of the card it was generated for) and ``card_key``, the id the coach looks
practice up by: the deck card the question was made from (``card_id`` on recall, ghost, microdrill
and ladder questions), else the MCQ, drill or rung id. Look answers up by card with
:func:`answers_for_card_sql`, which uses the indexes.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

from app.contracts.question_rows import (
    CODE_MODALITIES,
    EXERCISE_MODALITIES,
    QUESTION_COLUMNS,
    QUESTION_TABLES,
    CodeQuestion,
)
from app.contracts.submission import SubmissionRecord
from app.repositories.exercise_repository import insert_exercise_row

SUBMISSION_WITH_QUESTION = """(
    SELECT
        s.*,
        COALESCE(sq_recall.card_id, sq_ghost.card_id, sq_microdrill.card_id, sq_ladder.card_id) AS generated_card_id,
        CASE
            WHEN s.mcq_question_id IS NOT NULL THEN 'mcq'
            WHEN s.recall_question_id IS NOT NULL THEN 'total-recall'
            WHEN s.ghost_question_id IS NOT NULL THEN 'ghost-rep'
            WHEN s.microdrill_question_id IS NOT NULL THEN 'microdrill'
            ELSE 'ladder'
        END AS modality,
        COALESCE((
            SELECT round(ss.value_number)::int
            FROM submission_signal ss
            JOIN signal_definition sd ON sd.id = ss.signal_definition_id
            WHERE ss.submission_id = s.id AND sd.key = 'completionTime' AND ss.value_number IS NOT NULL
            LIMIT 1
        ), 0) AS elapsed_ms,
        s.mcq_question_id AS multiple_choice_problem_id,
        COALESCE(s.microdrill_question_id, s.ladder_question_id) AS exercise_id,
        COALESCE(
            sq_recall.card_id, sq_ghost.card_id, sq_microdrill.card_id, sq_ladder.card_id,
            s.mcq_question_id, s.microdrill_question_id, s.ladder_question_id
        ) AS card_key,
        COALESCE(sq_recall.problem_slug, sq_ghost.problem_slug) AS problem_slug,
        COALESCE(sq_recall.card, sq_ghost.card, sq_mcq.legacy_card) AS generated_card,
        COALESCE(sq_recall.question, sq_ghost.question, sq_mcq.question,
                 sq_microdrill.question, sq_ladder.prompt) AS question,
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
        COALESCE(
            sq_recall.algorithm_slug, sq_ghost.algorithm_slug, sq_mcq.algorithm_slug,
            sq_microdrill.algorithm_slug, sq_ladder.algorithm_slug
        ) AS algorithm_slug
    FROM submission s
    LEFT JOIN recall_question sq_recall ON sq_recall.id = s.recall_question_id
    LEFT JOIN ghost_question sq_ghost ON sq_ghost.id = s.ghost_question_id
    LEFT JOIN mcq_question sq_mcq ON sq_mcq.id = s.mcq_question_id
    LEFT JOIN microdrill_question sq_microdrill ON sq_microdrill.id = s.microdrill_question_id
    LEFT JOIN ladder_question sq_ladder ON sq_ladder.id = s.ladder_question_id
)"""

def answers_for_card_sql(param: str, alias: str = "a") -> str:
    """A WHERE condition for answers to card ``param`` (a placeholder such as ``$1``): its questions
    (by their ``card_id``) or an MCQ, drill or rung with that id. Each branch uses an index."""
    return f"""{alias}.id IN (
        SELECT s.id FROM submission s WHERE s.recall_question_id IN (SELECT id FROM recall_question WHERE card_id = {param})
        UNION ALL SELECT s.id FROM submission s WHERE s.ghost_question_id IN (SELECT id FROM ghost_question WHERE card_id = {param})
        UNION ALL SELECT s.id FROM submission s WHERE s.microdrill_question_id IN (SELECT id FROM microdrill_question WHERE card_id = {param})
        UNION ALL SELECT s.id FROM submission s WHERE s.ladder_question_id IN (SELECT id FROM ladder_question WHERE card_id = {param})
        UNION ALL SELECT s.id FROM submission s WHERE s.mcq_question_id = {param}
        UNION ALL SELECT s.id FROM submission s WHERE s.microdrill_question_id = {param}
        UNION ALL SELECT s.id FROM submission s WHERE s.ladder_question_id = {param}
    )"""


_CODE_COLUMNS = ("problem_slug", "algorithm_slug", "title", "question", "target", "target_kind", "card", "content_hash")


async def code_question_id(conn: Any, modality: str, question: CodeQuestion) -> int:
    """The id of ``question`` in its modality's table, stored if it is new. An algorithm that is
    not in ``algorithm`` is stored (and hashed) as none."""
    if modality not in CODE_MODALITIES:
        raise ValueError(f"{modality!r} has no code question table")
    table = QUESTION_TABLES[modality]
    if question.algorithm_slug:
        known = await conn.fetchval("SELECT slug FROM algorithm WHERE slug = $1", question.algorithm_slug)
        question = replace(question, algorithm_slug=known)
    return int(await conn.fetchval(
        f"""
        INSERT INTO {table} ({', '.join(_CODE_COLUMNS)})
        VALUES ((SELECT problem_slug FROM recall_question WHERE problem_slug = $1 AND target_kind = 'catalog'), $2, $3, $4, $5, $6, $7::text::jsonb, $8)
        ON CONFLICT (content_hash) DO UPDATE SET content_hash = EXCLUDED.content_hash
        RETURNING id
        """,
        question.problem_slug,
        question.algorithm_slug,
        question.title,
        question.prompt,
        question.target,
        question.target_kind,
        json.dumps(question.card) if question.card is not None else None,
        question.content_hash(),
    ))


async def link_question(
    conn: Any, *, modality: str, record: SubmissionRecord, card_id: str | None = None
) -> tuple[str, Any]:
    """The submission column naming the question ``record`` answered, and its value (storing the
    question if it is new). ``card_id``, the deck card practised, is recorded on a recall, ghost,
    microdrill or ladder question that doesn't name its card yet."""
    column, question_id = await _question(conn, modality=modality, record=record)
    if card_id and modality != "mcq":
        await conn.execute(
            f"UPDATE {QUESTION_TABLES[modality]} SET card_id = $2 WHERE id = $1 AND card_id IS NULL", question_id, card_id
        )
    return column, question_id


async def _question(conn: Any, *, modality: str, record: SubmissionRecord) -> tuple[str, Any]:
    column = QUESTION_COLUMNS.get(modality)
    if column is None:
        raise ValueError(f"Unknown modality {modality!r}")
    if modality in CODE_MODALITIES:
        if record.code_question is None:
            raise ValueError(f"A {modality} submission needs the question it answered")
        question_id = await code_question_id(conn, modality, record.code_question)
        return column, question_id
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
        return column, exercise_id
    if not record.mcq_question_id:
        raise ValueError("An MCQ submission needs its stored question")
    return column, record.mcq_question_id
