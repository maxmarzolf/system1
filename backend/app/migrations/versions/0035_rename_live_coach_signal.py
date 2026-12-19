"""Rename live_coach_event to live_coach_signal.

Revision ID: 0035
Revises: 0034
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        ALTER TABLE live_coach_event RENAME TO live_coach_signal;
        ALTER INDEX IF EXISTS live_coach_event_pkey RENAME TO live_coach_signal_pkey;
        ALTER INDEX IF EXISTS idx_live_coach_event_session RENAME TO idx_live_coach_signal_session;
        ALTER SEQUENCE IF EXISTS live_coach_event_id_seq RENAME TO live_coach_signal_id_seq;
        ALTER TABLE live_coach_signal
            RENAME CONSTRAINT live_coach_event_session_id_fkey TO live_coach_signal_session_id_fkey;
        ALTER TABLE live_coach_signal
            RENAME CONSTRAINT live_coach_event_kind_check TO live_coach_signal_kind_check;
        ALTER TABLE live_coach_signal
            RENAME CONSTRAINT live_coach_event_elapsed_ms_check TO live_coach_signal_elapsed_ms_check;
    """)


def downgrade() -> None:
    execute_script("""
        ALTER TABLE live_coach_signal
            RENAME CONSTRAINT live_coach_signal_elapsed_ms_check TO live_coach_event_elapsed_ms_check;
        ALTER TABLE live_coach_signal
            RENAME CONSTRAINT live_coach_signal_kind_check TO live_coach_event_kind_check;
        ALTER TABLE live_coach_signal
            RENAME CONSTRAINT live_coach_signal_session_id_fkey TO live_coach_event_session_id_fkey;
        ALTER SEQUENCE IF EXISTS live_coach_signal_id_seq RENAME TO live_coach_event_id_seq;
        ALTER INDEX IF EXISTS idx_live_coach_signal_session RENAME TO idx_live_coach_event_session;
        ALTER INDEX IF EXISTS live_coach_signal_pkey RENAME TO live_coach_event_pkey;
        ALTER TABLE live_coach_signal RENAME TO live_coach_event;
    """)
