"""``submission`` drops ``modality_context`` and ``card_id``; the card moves onto the question.

- ``card_id`` (the deck card practised) is a fact about the question: recall and ghost questions
  are made from one card, and a drill or rung is generated for one. Recall, ghost, microdrill and
  ladder questions get ``card_id``, filled from their answers, and readers take ``card_key`` from
  the question (an MCQ's key stays its own id).
- ``modality_context`` held facts the client sent with the answer. Each one repeats the modality,
  the answer, the question or ``live_coach_used``, except ``missedLineCount``, which the adaptive
  flow reads; it is now the code-computed ``missedLines`` signal. Answers graded before that
  signal get a ``missedLines`` row outside their grade holding the client's count, so stored
  evaluations read back unchanged. The legacy question copies saved by 0021 can differ between
  answers to the same question, so their original context is archived per submission.

The upgrade stops if a question's answers name different cards or if any answer's ``card_key``
would change.

Revision ID: 0026
Revises: 0025
"""

from __future__ import annotations

from alembic import op
from sqlalchemy.util import await_only

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

MISSED_LINES = "missedLines"
BACKFILL_NOTE = "Counted by the practice screen before this signal graded answers; not part of this grade."
LEGACY_KEYS = ("legacyCard", "legacyCorrectAnswer", "legacyProblemSlug")
# question table -> submission FK
QUESTION_TABLES = {
    "recall_question": "recall_question_id",
    "ghost_question": "ghost_question_id",
    "microdrill_question": "microdrill_question_id",
    "ladder_question": "ladder_question_id",
}
# Frozen copies of the seeded missedLines definitions as of this revision: modality -> description.
_MISSED_LINES_DEFAULTS = {
    "total-recall": "How many lines differ from the reference. Picks the lines to repair; never scored.",
    "ghost-rep": "How many lines differ from the target. Picks the lines to repair; never scored.",
}

_MODALITY = """
    CASE
        WHEN s.mcq_question_id IS NOT NULL THEN 'mcq'
        WHEN s.recall_question_id IS NOT NULL THEN 'total-recall'
        WHEN s.ghost_question_id IS NOT NULL THEN 'ghost-rep'
        WHEN s.microdrill_question_id IS NOT NULL THEN 'microdrill'
        ELSE 'ladder'
    END
"""
_OLD_CARD_KEY = "COALESCE(s.card_id, s.mcq_question_id, s.microdrill_question_id, s.ladder_question_id)"
_NEW_CARD_KEY = """COALESCE(
    (SELECT q.card_id FROM recall_question q WHERE q.id = s.recall_question_id),
    (SELECT q.card_id FROM ghost_question q WHERE q.id = s.ghost_question_id),
    (SELECT q.card_id FROM microdrill_question q WHERE q.id = s.microdrill_question_id),
    (SELECT q.card_id FROM ladder_question q WHERE q.id = s.ladder_question_id),
    s.mcq_question_id, s.microdrill_question_id, s.ladder_question_id
)"""


async def _has_column(connection, table: str, column: str) -> bool:
    return bool(await connection.fetchval(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = $1 AND column_name = $2)",
        table, column,
    ))


async def _archive_legacy_copies(connection) -> None:
    # These are per-answer snapshots. A shared MCQ row cannot hold all of them.
    await connection.execute("""
        CREATE TABLE IF NOT EXISTS submission_legacy_question_context (
            submission_id BIGINT PRIMARY KEY REFERENCES submission(id) ON DELETE CASCADE,
            context JSONB NOT NULL CHECK (jsonb_typeof(context) = 'object')
        )
    """)
    await connection.execute("""
        INSERT INTO submission_legacy_question_context (submission_id, context)
        SELECT id, modality_context FROM submission
        WHERE modality_context ?| $1::text[]
        ON CONFLICT (submission_id) DO NOTHING
    """, list(LEGACY_KEYS))
    lost = await connection.fetch("""
        SELECT s.id FROM submission s
        LEFT JOIN submission_legacy_question_context saved ON saved.submission_id = s.id
        WHERE s.modality_context ?| $1::text[]
          AND saved.context IS DISTINCT FROM s.modality_context
        ORDER BY s.id
    """, list(LEGACY_KEYS))
    if lost:
        listed = ", ".join(str(row["id"]) for row in lost[:10])
        raise RuntimeError(f"{len(lost)} submissions would lose legacy question context: {listed}.")


async def _move_cards(connection) -> None:
    for table, column in QUESTION_TABLES.items():
        await connection.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS card_id VARCHAR(80)")
        await connection.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{table}_card_id ON {table} (card_id) WHERE card_id IS NOT NULL"
        )
        conflicts = await connection.fetch(
            f"""
            SELECT s.{column} AS question_id, array_agg(DISTINCT s.card_id) AS cards
            FROM submission s
            WHERE s.{column} IS NOT NULL AND s.card_id IS NOT NULL
            GROUP BY s.{column}
            HAVING count(DISTINCT s.card_id) > 1
            """
        )
        if conflicts:
            listed = ", ".join(f"{row['question_id']} {list(row['cards'])}" for row in conflicts[:10])
            raise RuntimeError(f"{len(conflicts)} {table} rows were answered from different cards: {listed}.")
        await connection.execute(
            f"""
            UPDATE {table} q SET card_id = picked.card_id
            FROM (
                SELECT s.{column} AS question_id, min(s.card_id) AS card_id
                FROM submission s
                WHERE s.{column} IS NOT NULL AND s.card_id IS NOT NULL
                GROUP BY s.{column}
            ) picked
            WHERE q.id = picked.question_id AND q.card_id IS NULL
            """
        )
    changed = await connection.fetch(
        f"SELECT s.id, {_OLD_CARD_KEY} AS old_key, {_NEW_CARD_KEY} AS new_key FROM submission s "
        f"WHERE {_OLD_CARD_KEY} IS DISTINCT FROM {_NEW_CARD_KEY} ORDER BY s.id"
    )
    if changed:
        listed = ", ".join(f"{row['id']} ({row['old_key']} -> {row['new_key']})" for row in changed[:10])
        raise RuntimeError(f"{len(changed)} submissions would be filed under a different card: {listed}.")


async def _backfill_missed_lines(connection) -> None:
    rows_sql = f"""
        SELECT s.id, {_MODALITY} AS modality, (s.modality_context->>'missedLineCount')::numeric AS missed
        FROM submission s
        WHERE jsonb_typeof(s.modality_context->'missedLineCount') = 'number'
          AND NOT EXISTS (
              SELECT 1 FROM submission_signal ss
              JOIN signal_definition sd ON sd.id = ss.signal_definition_id AND sd.key = $1
              WHERE ss.submission_id = s.id
          )
    """
    rows = await connection.fetch(rows_sql, MISSED_LINES)
    for modality in sorted({str(row["modality"]) for row in rows}):
        exists = await connection.fetchval(
            "SELECT EXISTS (SELECT 1 FROM signal_definition WHERE key = $1 AND modality = $2)", MISSED_LINES, modality
        )
        description = _MISSED_LINES_DEFAULTS.get(modality)
        if not exists and description is None:
            raise RuntimeError(f"{modality} answers carry missedLineCount but {modality} has no {MISSED_LINES} signal.")
        if not exists:
            await connection.execute(
                """
                INSERT INTO signal_definition (key, modality, label, description, source, implementation, role, weight)
                VALUES ($1, $2, 'Missed lines', $3, 'deterministic', $1, 'diagnostic', 0)
                """,
                MISSED_LINES, modality, description,
            )
    await connection.execute(
        f"""
        INSERT INTO submission_signal (
            submission_id, signal_definition_id, definition_version, role, weight, label, status, score,
            value_kind, value_number, note, source, position, rubric_placement, in_results
        )
        SELECT r.id, sd.id, sd.version, sd.role, sd.weight, sd.label, 'not_applicable', NULL,
               'integer', round(r.missed), $2, 'deterministic',
               COALESCE((SELECT max(other.position) + 1 FROM submission_signal other WHERE other.submission_id = r.id), 0),
               NULL, false
        FROM ({rows_sql}) r
        JOIN signal_definition sd ON sd.key = $1 AND sd.modality = r.modality
        """,
        MISSED_LINES,
        BACKFILL_NOTE,
    )
    lost = await connection.fetchval(
        """
        SELECT count(*) FROM submission s
        WHERE jsonb_typeof(s.modality_context->'missedLineCount') = 'number'
          AND round((s.modality_context->>'missedLineCount')::numeric) IS DISTINCT FROM (
              SELECT round(ss.value_number) FROM submission_signal ss
              JOIN signal_definition sd ON sd.id = ss.signal_definition_id AND sd.key = $1
              WHERE ss.submission_id = s.id AND ss.value_number IS NOT NULL LIMIT 1
          )
        """,
        MISSED_LINES,
    )
    if lost:
        raise RuntimeError(f"{lost} submissions would lose their missed-line count.")


async def _migrate(connection) -> None:
    if await _has_column(connection, "submission", "modality_context"):
        await _archive_legacy_copies(connection)
    if await _has_column(connection, "submission", "card_id"):
        await _move_cards(connection)
    if await _has_column(connection, "submission", "modality_context"):
        await _backfill_missed_lines(connection)
    await connection.execute(
        """
        DROP INDEX IF EXISTS idx_submission_card_id_created_at;
        ALTER TABLE submission DROP COLUMN IF EXISTS modality_context;
        ALTER TABLE submission DROP COLUMN IF EXISTS card_id;
        """
    )


def upgrade() -> None:
    connection = op.get_bind().connection.driver_connection
    await_only(_migrate(connection))


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0026 is forward-only: restore from a backup taken before upgrading.")
