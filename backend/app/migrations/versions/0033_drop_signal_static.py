"""Drop the unused signal_static table.

Revision ID: 0033
Revises: 0032
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("DROP TABLE IF EXISTS signal_static;")


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0033 is forward-only")
