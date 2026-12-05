"""Drop the question columns from ``submission`` once 0021's question rows reproduce every one.

For each submission, the question facts rebuilt from its question row, temporary tags and
preserved legacy context must equal the old columns. Any difference stops the upgrade before
anything is dropped. An older drill without a stored exercise gets a synthesized question;
its original card snapshot was the source card, not its drill question, so readers take its
title from the question's metadata.

Then the old columns go, with ``submission.submission_id`` (never set) and ``generated_exercise``
(its rows are in ``microdrill_question`` / ``ladder_question``).

Revision ID: 0022
Revises: 0021
"""

from __future__ import annotations

from alembic import op
from sqlalchemy.util import await_only

from app.migrations.runner import execute_script

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

# A frozen copy of the reader join (question_repository.SUBMISSION_WITH_QUESTION) as of 0021.
_MISMATCHES = """
WITH rebuilt AS (
    SELECT
        s.id,
        s.card_id,
        s.mcq_question_id,
        COALESCE(s.microdrill_question_id, s.ladder_question_id) AS exercise_id,
        COALESCE(r.problem_slug, g.problem_slug) AS problem_slug,
        COALESCE(r.card, g.card, m.legacy_card) AS card,
        COALESCE(r.target, g.target, md.reference, l.reference, (
            SELECT m.correct_choice_id || '. ' || (choice->>'text')
            FROM jsonb_array_elements(m.choices) AS choice
            WHERE choice->>'id' = m.correct_choice_id
            LIMIT 1
        )) AS correct_answer,
        COALESCE(r.tags, g.tags, m.tags, '{}'::text[]) || s.context_tags AS tags
    FROM submission s
    LEFT JOIN recall_question r ON r.id = s.recall_question_id
    LEFT JOIN ghost_question g ON g.id = s.ghost_question_id
    LEFT JOIN mcq_question m ON m.id = s.mcq_question_id
    LEFT JOIN microdrill_question md ON md.id = s.microdrill_question_id
    LEFT JOIN ladder_question l ON l.id = s.ladder_question_id
)
SELECT s.id, array_remove(ARRAY[
    CASE WHEN COALESCE(s.correct_answer, '') <> COALESCE(s.modality_context->>'legacyCorrectAnswer', x.correct_answer, '') THEN 'correct_answer' END,
    -- A microdrill's or ladder rung's card was the card it was generated for, not the question; its
    -- title is in the exercise's metadata, and the rest is not kept.
    CASE WHEN s.modality NOT IN ('microdrill', 'ladder') AND s.generated_card IS DISTINCT FROM
        CASE WHEN s.modality_context ? 'legacyCard'
            THEN NULLIF(s.modality_context->'legacyCard', 'null'::jsonb)
            ELSE x.card END THEN 'generated_card' END,
    CASE WHEN s.generated_card_id IS DISTINCT FROM x.card_id THEN 'generated_card_id' END,
    -- One MCQ question can have answers with different card snapshots; its tags are temporary.
    CASE WHEN s.modality <> 'mcq' AND s.category_tags IS DISTINCT FROM x.tags THEN 'category_tags' END,
    CASE WHEN s.problem_slug IS DISTINCT FROM COALESCE(s.modality_context->>'legacyProblemSlug', x.problem_slug) THEN 'problem_slug' END,
    CASE WHEN s.multiple_choice_problem_id IS DISTINCT FROM x.mcq_question_id THEN 'multiple_choice_problem_id' END,
    -- Legacy drills had no stored exercise, so 0021 created a question from the saved answer.
    CASE WHEN s.exercise_id IS NOT NULL AND s.exercise_id IS DISTINCT FROM x.exercise_id THEN 'exercise_id' END
], NULL) AS columns
FROM submission s
JOIN rebuilt x ON x.id = s.id
"""


async def _verify(connection) -> None:
    has_old_columns = await connection.fetchval(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'submission' AND column_name = 'correct_answer')"
    )
    if not has_old_columns:
        return
    rows = await connection.fetch(f"SELECT * FROM ({_MISMATCHES}) checked WHERE cardinality(columns) > 0 ORDER BY id")
    if rows:
        details = "; ".join(f"submission {row['id']}: {', '.join(row['columns'])}" for row in rows[:20])
        raise RuntimeError(f"Not dropping the question columns; 0021's question rows differ for {len(rows)} submission(s): {details}")


def upgrade() -> None:
    connection = op.get_bind().connection.driver_connection
    await_only(_verify(connection))
    execute_script(
        """
        ALTER TABLE submission
            DROP COLUMN IF EXISTS correct_answer,
            DROP COLUMN IF EXISTS generated_card,
            DROP COLUMN IF EXISTS generated_card_id,
            DROP COLUMN IF EXISTS category_tags,
            DROP COLUMN IF EXISTS problem_slug,
            DROP COLUMN IF EXISTS multiple_choice_problem_id,
            DROP COLUMN IF EXISTS exercise_id,
            DROP COLUMN IF EXISTS submission_id;
        DROP TABLE IF EXISTS generated_exercise;
        """
    )


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0022 is forward-only")
