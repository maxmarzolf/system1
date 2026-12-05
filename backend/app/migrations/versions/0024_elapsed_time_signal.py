"""Elapsed time lives only in the answer's ``completionTime`` signal row.

``submission.elapsed_ms`` duplicated the value the timing signal already stores in
``submission_signal.value_number``. Readers now take it from that row
(``question_repository.SUBMISSION_WITH_QUESTION``), so this revision moves every measured time there
and drops the column:

- restores any archived ``completionTime`` definition (the timing signal can no longer be archived),
  and creates it, as the app seeds it, for a modality with timed answers that has none;
- checks every timing row that holds a value against ``elapsed_ms`` and stops on any mismatch;
- fills the value of timing rows that hold none (rows the LLM grader wrote, rubric entries only;
  the rebuilt evaluation doesn't read their value, so it is unchanged);
- gives every other measured answer (``elapsed_ms > 0``) a timing row outside its grade
  (``not_applicable``, ``in_results`` false, no rubric entry, no score), so its stored evaluation
  reads back unchanged;
- checks every measured answer reads its time back from the signal rows, then drops
  ``submission.elapsed_ms``.

An ``elapsed_ms`` of 0 was never measured (clients send at least 1 ms) and gets no value.

Revision ID: 0024
Revises: 0023
"""

from __future__ import annotations

from alembic import op
from sqlalchemy.util import await_only

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

TIMING_KEY = "completionTime"
BACKFILL_NOTE = "Measured before this signal graded answers; not part of this grade."

# Frozen copies of the seeded timing definitions as of this revision, for a database the app never
# seeded: modality -> (implementation, weight, description).
_CODE_TIMING = "codeCompletionTime"
_TIMING_DEFAULTS = {
    "mcq": ("completionTime", 0.05,
            "Answer time: 100 at 10s or faster, falling linearly to 0 at 90s. Computed locally; no Jev call."),
    "total-recall": (_CODE_TIMING, 0.05, "Typing time against the reference's length. Computed locally."),
    "ghost-rep": (_CODE_TIMING, 0.1, "Typing time against the target's length. Computed locally."),
    "microdrill": (_CODE_TIMING, 0.05, "Answer time against the solution's length. Computed locally."),
    "ladder": (_CODE_TIMING, 0.05, "Typing time against the reference's length. Computed locally."),
}

# A frozen copy of the reader's subselect as of this revision.
_READ_BACK = """
    COALESCE((
        SELECT round(ss.value_number)::int
        FROM submission_signal ss
        JOIN signal_definition sd ON sd.id = ss.signal_definition_id
        WHERE ss.submission_id = s.id AND sd.key = 'completionTime' AND ss.value_number IS NOT NULL
        LIMIT 1
    ), 0)
"""


async def _has_elapsed_column(connection) -> bool:
    return bool(await connection.fetchval(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
        "WHERE table_name = 'submission' AND column_name = 'elapsed_ms')"
    ))


async def _migrate(connection) -> None:
    if not await _has_elapsed_column(connection):
        return
    await connection.execute(
        "UPDATE signal_definition SET status = 'active', archived_at = NULL, updated_at = now() "
        "WHERE key = $1 AND status = 'archived'",
        TIMING_KEY,
    )

    mismatched = await connection.fetch(
        """
        SELECT s.id, s.elapsed_ms, ss.value_number
        FROM submission s
        JOIN submission_signal ss ON ss.submission_id = s.id
        JOIN signal_definition sd ON sd.id = ss.signal_definition_id AND sd.key = $1
        WHERE ss.value_number IS NOT NULL AND round(ss.value_number)::int <> s.elapsed_ms
        ORDER BY s.id
        """,
        TIMING_KEY,
    )
    if mismatched:
        listed = ", ".join(f"{row['id']} ({row['elapsed_ms']} vs {row['value_number']})" for row in mismatched[:10])
        raise RuntimeError(
            f"{len(mismatched)} submissions store a different time in elapsed_ms than in their {TIMING_KEY} "
            f"row: {listed}. Resolve them before dropping submission.elapsed_ms."
        )

    await connection.execute(
        """
        UPDATE submission_signal ss
        SET value_kind = 'integer', value_number = s.elapsed_ms
        FROM submission s, signal_definition sd
        WHERE ss.submission_id = s.id AND sd.id = ss.signal_definition_id AND sd.key = $1
          AND ss.value_number IS NULL AND ss.value_text IS NULL AND ss.value_boolean IS NULL
          AND NOT ss.in_results AND s.elapsed_ms > 0
        """,
        TIMING_KEY,
    )

    no_definition_sql = """
        SELECT DISTINCT s.modality
        FROM submission s
        WHERE s.elapsed_ms > 0
          AND NOT EXISTS (SELECT 1 FROM signal_definition sd WHERE sd.key = $1 AND sd.modality = s.modality)
    """
    for row in await connection.fetch(no_definition_sql, TIMING_KEY):
        defaults = _TIMING_DEFAULTS.get(str(row["modality"]))
        if defaults is None:
            continue
        implementation, weight, description = defaults
        await connection.execute(
            """
            INSERT INTO signal_definition
                (key, modality, label, description, source, implementation, role, axis, weight)
            VALUES ($1, $2, 'Speed and fluency', $3, 'deterministic', $4, 'modifier', 'fluency', $5)
            """,
            TIMING_KEY, row["modality"], description, implementation, weight,
        )
    unknown = await connection.fetch(no_definition_sql, TIMING_KEY)
    if unknown:
        modalities = ", ".join(sorted(str(row["modality"]) for row in unknown))
        raise RuntimeError(f"Submissions with an elapsed time have no {TIMING_KEY} signal to hold it: {modalities}.")

    await connection.execute(
        """
        INSERT INTO submission_signal (
            submission_id, signal_definition_id, definition_version, role, weight, label, status, score,
            value_kind, value_number, note, source, position, rubric_placement, in_results
        )
        SELECT s.id, sd.id, sd.version, sd.role, sd.weight, sd.label, 'not_applicable', NULL,
               'integer', s.elapsed_ms, $2, 'deterministic',
               COALESCE((SELECT max(other.position) + 1 FROM submission_signal other WHERE other.submission_id = s.id), 0),
               NULL, false
        FROM submission s
        JOIN signal_definition sd ON sd.key = $1 AND sd.modality = s.modality
        WHERE s.elapsed_ms > 0
          AND NOT EXISTS (
              SELECT 1 FROM submission_signal ss
              JOIN signal_definition timing ON timing.id = ss.signal_definition_id AND timing.key = $1
              WHERE ss.submission_id = s.id
          )
        """,
        TIMING_KEY,
        BACKFILL_NOTE,
    )

    lost = await connection.fetch(
        f"SELECT s.id, s.elapsed_ms, {_READ_BACK} AS read_back FROM submission s "
        f"WHERE s.elapsed_ms <> {_READ_BACK} ORDER BY s.id"
    )
    if lost:
        listed = ", ".join(f"{row['id']} ({row['elapsed_ms']} read back as {row['read_back']})" for row in lost[:10])
        raise RuntimeError(f"{len(lost)} submissions would lose their elapsed time: {listed}.")

    await connection.execute("ALTER TABLE submission DROP COLUMN elapsed_ms")


def upgrade() -> None:
    connection = op.get_bind().connection.driver_connection
    await_only(_migrate(connection))


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0024 is forward-only: restore from a backup taken before upgrading.")
