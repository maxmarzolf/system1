"""Store the curated sliding-window skill signals as ordered reference data.

Revision ID: 0018
Revises: 0017
"""

from __future__ import annotations

from app.migrations.runner import execute_script, read_sql

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script(read_sql(__file__))


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0018 is forward-only")
