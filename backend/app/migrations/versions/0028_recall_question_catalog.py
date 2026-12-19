"""Make recall_question the sole practice catalog and retire problem.

Existing answer snapshots remain. Catalog questions are seeded from code after
the migration, and generated questions are written there directly at runtime.

Revision ID: 0028
Revises: 0027
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        ALTER TABLE recall_question
            ADD COLUMN catalog_slug VARCHAR(120),
            ADD COLUMN difficulty VARCHAR(20),
            ADD COLUMN source_type VARCHAR(40),
            ADD COLUMN question_type VARCHAR(50),
            ADD COLUMN missing TEXT,
            ADD COLUMN hint TEXT,
            ADD COLUMN tags TEXT[] NOT NULL DEFAULT '{}',
            ADD COLUMN leetcode_examples JSONB NOT NULL DEFAULT '[]'::jsonb,
            ADD COLUMN generation_context JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN display_order INTEGER,
            ADD COLUMN updated_at TIMESTAMPTZ;
        CREATE UNIQUE INDEX uq_recall_question_catalog_slug ON recall_question(catalog_slug);
        CREATE INDEX idx_recall_question_catalog_algorithm
            ON recall_question(algorithm_slug, display_order) WHERE catalog_slug IS NOT NULL;
        CREATE INDEX idx_recall_question_catalog_tags
            ON recall_question USING GIN(tags) WHERE catalog_slug IS NOT NULL;

        DELETE FROM playlist_problem_order;
        ALTER TABLE playlist_problem_order DROP CONSTRAINT playlist_problem_order_problem_slug_fkey;
        ALTER TABLE recall_question DROP CONSTRAINT recall_question_problem_slug_fkey;
        ALTER TABLE ghost_question DROP CONSTRAINT ghost_question_problem_slug_fkey;
        ALTER TABLE playlist_problem_order ADD CONSTRAINT playlist_problem_order_catalog_slug_fkey
            FOREIGN KEY (problem_slug) REFERENCES recall_question(catalog_slug) ON DELETE CASCADE;
        DROP TABLE problem;
        DELETE FROM seed_state WHERE key = 'catalog';
    """)


def downgrade() -> None:
    raise RuntimeError("0028 cannot be downgraded without reconstructing the retired problem table")
