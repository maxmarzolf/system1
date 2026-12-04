"""Remove the free-form tag array from submissions.

Revision ID: 0020
Revises: 0019
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        DROP INDEX IF EXISTS idx_submission_category_tags;
        ALTER TABLE submission DROP COLUMN IF EXISTS category_tags;
    """)


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0020 is forward-only")
