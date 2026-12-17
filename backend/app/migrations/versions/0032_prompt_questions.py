"""Versioned learner-facing questions, separate from historical question snapshots.

Revision ID: 0032
Revises: 0031
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        CREATE TABLE prompt_questions (
            id BIGSERIAL PRIMARY KEY,
            card_id VARCHAR(160) NOT NULL,
            card_title TEXT NOT NULL DEFAULT '',
            modality VARCHAR(30) NOT NULL CHECK (modality IN ('total-recall', 'ghost-rep', 'mcq', 'microdrill')),
            question TEXT NOT NULL CHECK (length(btrim(question)) > 0),
            version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (card_id, modality)
        );

        CREATE TABLE prompt_revision (
            id BIGSERIAL PRIMARY KEY,
            prompt_question_id BIGINT NOT NULL REFERENCES prompt_questions(id) ON DELETE CASCADE,
            action VARCHAR(20) NOT NULL CHECK (action IN ('generate', 'create', 'edit', 'regenerate', 'revert')),
            before JSONB,
            after JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX idx_prompt_revision_question ON prompt_revision(prompt_question_id, id DESC);

        CREATE TABLE prompt_version (
            prompt_question_id BIGINT NOT NULL REFERENCES prompt_questions(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            question TEXT NOT NULL,
            action VARCHAR(20) NOT NULL CHECK (action IN ('generate', 'create', 'edit', 'regenerate', 'revert')),
            restored_from INTEGER,
            generation_trace JSONB NOT NULL DEFAULT '[]'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (prompt_question_id, version)
        );
    """)


def downgrade() -> None:
    execute_script("""
        DROP TABLE prompt_version;
        DROP TABLE prompt_revision;
        DROP TABLE prompt_questions;
    """)
