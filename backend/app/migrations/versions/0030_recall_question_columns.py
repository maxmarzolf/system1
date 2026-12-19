"""Keep only the original recall_question columns.

Catalog metadata moves into card. Catalog rows use target_kind='catalog' and
problem_slug as their stable slug. Playlist order points at the question id.

Revision ID: 0030
Revises: 0029
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        ALTER TABLE playlist_problem_order ADD COLUMN recall_question_id BIGINT;
        UPDATE playlist_problem_order ppo
        SET recall_question_id = q.id
        FROM recall_question q
        WHERE q.catalog_slug = ppo.problem_slug;
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM playlist_problem_order WHERE recall_question_id IS NULL) THEN
                RAISE EXCEPTION 'A playlist item has no catalog recall question';
            END IF;
        END $$;
        ALTER TABLE playlist_problem_order DROP CONSTRAINT playlist_problem_order_catalog_slug_fkey;
        ALTER TABLE playlist_problem_order DROP CONSTRAINT playlist_problem_order_pkey;
        ALTER TABLE playlist_problem_order DROP COLUMN problem_slug;
        ALTER TABLE playlist_problem_order ALTER COLUMN recall_question_id SET NOT NULL;
        ALTER TABLE playlist_problem_order ADD PRIMARY KEY (playlist_slug, order_slug, recall_question_id);
        ALTER TABLE playlist_problem_order ADD CONSTRAINT playlist_problem_order_recall_question_id_fkey
            FOREIGN KEY (recall_question_id) REFERENCES recall_question(id) ON DELETE CASCADE;
        CREATE INDEX idx_playlist_problem_order_question ON playlist_problem_order(recall_question_id);

        UPDATE recall_question
        SET card = COALESCE(card, '{}'::jsonb) || jsonb_build_object(
                'difficulty', difficulty,
                'sourceType', source_type,
                'questionType', question_type,
                'missing', missing,
                'hint', hint,
                'tags', to_jsonb(tags),
                'leetcodeExamples', leetcode_examples,
                'generationContext', generation_context,
                'displayOrder', display_order,
                'updatedAt', updated_at
            ),
            problem_slug = catalog_slug,
            target_kind = 'catalog'
        WHERE catalog_slug IS NOT NULL;
        DROP INDEX idx_recall_question_catalog_tags;
        CREATE UNIQUE INDEX uq_recall_question_catalog_problem_slug
            ON recall_question(problem_slug) WHERE target_kind = 'catalog';
        CREATE INDEX idx_recall_question_catalog_algorithm_order
            ON recall_question(algorithm_slug)
            WHERE target_kind = 'catalog';
        CREATE INDEX idx_recall_question_catalog_tags
            ON recall_question USING GIN ((card->'tags')) WHERE target_kind = 'catalog';

        ALTER TABLE recall_question
            DROP COLUMN catalog_slug,
            DROP COLUMN difficulty,
            DROP COLUMN source_type,
            DROP COLUMN question_type,
            DROP COLUMN missing,
            DROP COLUMN hint,
            DROP COLUMN tags,
            DROP COLUMN leetcode_examples,
            DROP COLUMN generation_context,
            DROP COLUMN display_order,
            DROP COLUMN updated_at;
        DELETE FROM seed_state WHERE key = 'catalog';
    """)


def downgrade() -> None:
    raise RuntimeError("0030 cannot restore the removed recall_question columns")
