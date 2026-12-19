"""Persist per-card verified learner target variants (naming and idiom adaptations).

Revision ID: 0036
Revises: 0035
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        CREATE TABLE card_learner_variant (
            card_id VARCHAR(160) PRIMARY KEY,
            adapted_target TEXT NOT NULL,
            source VARCHAR(30) NOT NULL
                CHECK (source IN ('naming', 'passed_recall', 'completed_ghost')),
            naming_map JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
    """)


def downgrade() -> None:
    execute_script("""
        DROP TABLE card_learner_variant;
    """)
