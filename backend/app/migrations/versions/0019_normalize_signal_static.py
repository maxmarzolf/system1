"""Make static skill signals self-contained and remove the section intro column.

Revision ID: 0019
Revises: 0018
"""

from __future__ import annotations

from app.migrations.runner import execute_script, read_sql

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script(read_sql(__file__))


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0019 is forward-only")
