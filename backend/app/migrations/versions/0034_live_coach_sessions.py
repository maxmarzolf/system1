"""Persist live coach sessions and trajectory events (observations, coach replies, self-corrections, stalls, pivots).

Revision ID: 0034
Revises: 0033
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        CREATE TABLE live_coach_session (
            id BIGSERIAL PRIMARY KEY,
            card_id VARCHAR(160) NOT NULL,
            card_title TEXT NOT NULL DEFAULT '',
            algorithm_slug VARCHAR(120) REFERENCES algorithm(slug) ON DELETE SET NULL,
            modality VARCHAR(30) NOT NULL DEFAULT 'total-recall',
            provider VARCHAR(30) NOT NULL DEFAULT '',
            model VARCHAR(120) NOT NULL DEFAULT '',
            submission_id BIGINT REFERENCES submission(id) ON DELETE SET NULL,
            outcome VARCHAR(20) NOT NULL DEFAULT 'active'
                CHECK (outcome IN ('active', 'submitted', 'abandoned', 'pivoted')),
            pivot_target VARCHAR(30),
            stuck_detected BOOLEAN NOT NULL DEFAULT FALSE,
            stuck_line_number INTEGER,
            stuck_line_text TEXT,
            stuck_reason VARCHAR(40),
            self_correction_count INTEGER NOT NULL DEFAULT 0 CHECK (self_correction_count >= 0),
            coach_turn_count INTEGER NOT NULL DEFAULT 0 CHECK (coach_turn_count >= 0),
            max_progress_line INTEGER NOT NULL DEFAULT 0 CHECK (max_progress_line >= 0),
            started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            ended_at TIMESTAMPTZ
        );

        CREATE INDEX idx_live_coach_session_card_started
            ON live_coach_session(card_id, started_at DESC, id DESC);
        CREATE INDEX idx_live_coach_session_submission
            ON live_coach_session(submission_id) WHERE submission_id IS NOT NULL;

        CREATE TABLE live_coach_event (
            id BIGSERIAL PRIMARY KEY,
            session_id BIGINT NOT NULL REFERENCES live_coach_session(id) ON DELETE CASCADE,
            sequence INTEGER NOT NULL DEFAULT 0,
            kind VARCHAR(30) NOT NULL
                CHECK (kind IN ('observation', 'coach_reply', 'self_correction', 'stuck', 'pivot', 'idle')),
            elapsed_ms INTEGER NOT NULL DEFAULT 0 CHECK (elapsed_ms >= 0),
            frontier_line INTEGER,
            code_snapshot TEXT,
            message TEXT,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );

        CREATE INDEX idx_live_coach_event_session
            ON live_coach_event(session_id, id ASC);
    """)


def downgrade() -> None:
    execute_script("""
        DROP TABLE live_coach_event;
        DROP TABLE live_coach_session;
    """)
