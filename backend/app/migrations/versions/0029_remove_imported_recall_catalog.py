"""Remove catalog rows copied by an earlier 0028 run.

No problem content is retained. The startup seed writes core and static
questions directly to recall_question; generated questions start fresh.

Revision ID: 0029
Revises: 0028
"""

from __future__ import annotations

from app.migrations.runner import execute_script

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    execute_script("""
        DELETE FROM playlist_problem_order;
        DELETE FROM recall_question WHERE catalog_slug IS NOT NULL;
        DELETE FROM seed_state WHERE key = 'catalog';
    """)


def downgrade() -> None:
    raise RuntimeError("0029 cannot restore retired catalog data")
