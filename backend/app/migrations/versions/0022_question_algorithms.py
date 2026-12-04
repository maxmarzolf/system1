"""Answers count toward their question's algorithm; tags are no longer stored.

Every question table names the algorithm it practises (``algorithm_slug``), and readers count an
answer toward that algorithm instead of the first algorithm tag it was filed under. This revision:

- adds ``algorithm_slug`` to ``recall_question`` and ``ghost_question``, set from the source
  problem's algorithm;
- gives a question with no algorithm yet (a recall card with no source problem, an MCQ stored
  without one) the algorithm its first answer's tags named, by the rule readers used until now
  (the first tag naming a known algorithm, aliases included);
- rehashes recall and ghost questions without their tags (the hash now covers the algorithm), and
  merges questions that differed only by tags, repointing their submissions;
- drops ``recall_question.tags``, ``ghost_question.tags``, ``mcq_question.tags`` and
  ``submission.context_tags``.

Revision ID: 0022
Revises: 0021
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from alembic import op
from sqlalchemy.util import await_only

from app.core import taxonomy
from app.migrations.runner import execute_script

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

_CODE_TABLES = {"recall_question": "recall_question_id", "ghost_question": "ghost_question_id"}
_QUESTION_TABLES = {
    "recall_question": "recall_question_id",
    "ghost_question": "ghost_question_id",
    "mcq_question": "mcq_question_id",
    "microdrill_question": "microdrill_question_id",
    "ladder_question": "ladder_question_id",
}


def content_hash(row: dict[str, Any]) -> str:
    """A frozen copy of ``CodeQuestion.content_hash`` as of this revision."""
    payload = {key: row[key] for key in ("problem_slug", "algorithm_slug", "title", "prompt", "target", "target_kind", "card")}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _json(value):
    """The migration connection may already decode JSON."""
    return json.loads(value) if isinstance(value, str) else value


async def _has_column(connection, table: str, column: str) -> bool:
    return bool(await connection.fetchval(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = $1 AND column_name = $2)",
        table, column,
    ))


async def _algorithms_from_tags(connection) -> None:
    """A question with no algorithm takes the one its first answer's tags named."""
    if not await _has_column(connection, "submission", "context_tags"):
        return
    known = {str(row["slug"]) for row in await connection.fetch("SELECT slug FROM algorithm")}
    for table, column in _QUESTION_TABLES.items():
        own_tags = "q.tags" if await _has_column(connection, table, "tags") else "'{}'::text[]"
        rows = await connection.fetch(
            f"""
            SELECT q.id, {own_tags} || COALESCE((
                SELECT s.context_tags FROM submission s WHERE s.{column} = q.id ORDER BY s.created_at, s.id LIMIT 1
            ), '{{}}'::text[]) AS tags
            FROM {table} q
            WHERE q.algorithm_slug IS NULL
            """
        )
        for row in rows:
            slug = taxonomy.primary_algorithm_slug([str(tag) for tag in row["tags"] or []], known)
            if slug:
                await connection.execute(f"UPDATE {table} SET algorithm_slug = $1 WHERE id = $2", slug, row["id"])


async def _rehash(connection) -> None:
    """Hash recall and ghost questions without tags; questions that now match become one row."""
    for table, column in _CODE_TABLES.items():
        rows = await connection.fetch(
            f"SELECT id, problem_slug, algorithm_slug, title, prompt, target, target_kind, card FROM {table} ORDER BY id"
        )
        kept: dict[str, int] = {}
        for row in rows:
            question = {**dict(row), "card": _json(row["card"])}
            digest = content_hash(question)
            if digest in kept:
                await connection.execute(f"UPDATE submission SET {column} = $1 WHERE {column} = $2", kept[digest], row["id"])
                await connection.execute(f"DELETE FROM {table} WHERE id = $1", row["id"])
                continue
            kept[digest] = row["id"]
        # Old hashes cannot collide with new ones (the payload has different keys), so update in place.
        for digest, question_id in kept.items():
            await connection.execute(f"UPDATE {table} SET content_hash = $1 WHERE id = $2", digest, question_id)


async def _migrate(connection) -> None:
    await _algorithms_from_tags(connection)
    await _rehash(connection)


def upgrade() -> None:
    execute_script(
        """
        ALTER TABLE recall_question
            ADD COLUMN IF NOT EXISTS algorithm_slug VARCHAR(80) REFERENCES algorithm(slug) ON DELETE SET NULL;
        ALTER TABLE ghost_question
            ADD COLUMN IF NOT EXISTS algorithm_slug VARCHAR(80) REFERENCES algorithm(slug) ON DELETE SET NULL;
        CREATE INDEX IF NOT EXISTS idx_recall_question_algorithm ON recall_question(algorithm_slug);
        CREATE INDEX IF NOT EXISTS idx_ghost_question_algorithm ON ghost_question(algorithm_slug);
        UPDATE recall_question q SET algorithm_slug = p.algorithm_slug
        FROM problem p WHERE p.slug = q.problem_slug AND q.algorithm_slug IS NULL;
        UPDATE ghost_question q SET algorithm_slug = p.algorithm_slug
        FROM problem p WHERE p.slug = q.problem_slug AND q.algorithm_slug IS NULL;
        """
    )
    connection = op.get_bind().connection.driver_connection
    await_only(_migrate(connection))
    execute_script(
        """
        ALTER TABLE recall_question DROP COLUMN IF EXISTS tags;
        ALTER TABLE ghost_question DROP COLUMN IF EXISTS tags;
        ALTER TABLE mcq_question DROP COLUMN IF EXISTS tags;
        ALTER TABLE submission DROP COLUMN IF EXISTS context_tags;
        """
    )


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0022 is forward-only")
