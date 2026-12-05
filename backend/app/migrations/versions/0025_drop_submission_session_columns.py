"""``submission`` drops ``modality``, ``session_id`` and ``interaction_id``.

- ``modality`` restated which question FK is set: each modality has its own question table, and
  ``submission_question_modality_check`` kept the two in step. Readers now derive it from the FK
  (``question_repository.SUBMISSION_WITH_QUESTION``).
- ``session_id`` was never a session: it held a copy of ``interaction_id`` or the flow's run id
  (which ``flow_context`` also keeps), and ``'0000'`` once clients stopped sending one.
- ``interaction_id`` was a per-answer id the browser minted; nothing looked anything up by it.

The upgrade checks every row's ``modality`` matches its question FK (it stops on any mismatch),
then drops the two modality checks and the three columns.

Revision ID: 0025
Revises: 0024
"""

from __future__ import annotations

from alembic import op
from sqlalchemy.util import await_only

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

# A frozen copy of the reader's derived modality as of this revision.
_DERIVED_MODALITY = """
    CASE
        WHEN s.mcq_question_id IS NOT NULL THEN 'mcq'
        WHEN s.recall_question_id IS NOT NULL THEN 'total-recall'
        WHEN s.ghost_question_id IS NOT NULL THEN 'ghost-rep'
        WHEN s.microdrill_question_id IS NOT NULL THEN 'microdrill'
        ELSE 'ladder'
    END
"""


async def _has_column(connection, column: str) -> bool:
    return bool(await connection.fetchval(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'submission' AND column_name = $1)",
        column,
    ))


async def _migrate(connection) -> None:
    if await _has_column(connection, "modality"):
        mismatched = await connection.fetch(
            f"SELECT s.id, s.modality, {_DERIVED_MODALITY} AS derived FROM submission s "
            f"WHERE s.modality IS DISTINCT FROM {_DERIVED_MODALITY} ORDER BY s.id"
        )
        if mismatched:
            listed = ", ".join(f"{row['id']} ({row['modality']} vs {row['derived']})" for row in mismatched[:10])
            raise RuntimeError(
                f"{len(mismatched)} submissions name a modality that doesn't match their question: {listed}."
            )
    await connection.execute(
        """
        ALTER TABLE submission DROP CONSTRAINT IF EXISTS submission_question_modality_check;
        ALTER TABLE submission DROP CONSTRAINT IF EXISTS submission_modality_check;
        ALTER TABLE submission DROP COLUMN IF EXISTS modality;
        ALTER TABLE submission DROP COLUMN IF EXISTS session_id;
        ALTER TABLE submission DROP COLUMN IF EXISTS interaction_id;
        """
    )


def upgrade() -> None:
    connection = op.get_bind().connection.driver_connection
    await_only(_migrate(connection))


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0025 is forward-only: restore from a backup taken before upgrading.")
