"""Give the four practice question tables a common question column.

Revision ID: 0031
Revises: 0030
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        ALTER TABLE recall_question RENAME COLUMN prompt TO question;
        ALTER TABLE ghost_question RENAME COLUMN prompt TO question;
        ALTER TABLE microdrill_question RENAME COLUMN prompt TO question;
        ALTER TABLE mcq_question RENAME COLUMN question_text TO question;
    """)


def downgrade() -> None:
    execute_script("""
        ALTER TABLE mcq_question RENAME COLUMN question TO question_text;
        ALTER TABLE microdrill_question RENAME COLUMN question TO prompt;
        ALTER TABLE ghost_question RENAME COLUMN question TO prompt;
        ALTER TABLE recall_question RENAME COLUMN question TO prompt;
    """)
