"""Signal versions count content changes, and each version's content is kept so it can be restored.

- ``signal_definition_version`` holds every version of every definition (the correctness question
  included): its content (the writable columns), how it was made (seed, create, update, revert)
  and, for a revert, the version it restored.
- The revision log records restoring an older version as ``revert``.
- Archiving and restoring a signal used to bump ``version`` without changing what it grades with,
  so numbers skipped (1, then 3). Versions are renumbered so only content changes count, and
  ``submission_signal.definition_version`` and the revision log follow.

Each definition's versions are rebuilt from its revision log, newest first: the newest is the live
row; each earlier one is the version after it with the update's ``before`` values. The upgrade
stops if an update's ``after`` disagrees with the version it made, or if an answer was graded with
a version the log can't place.

Revision ID: 0027
Revises: 0026
"""

from __future__ import annotations

import json
from typing import Any

from alembic import op
from sqlalchemy.util import await_only

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

# Frozen copy of the definition columns a version holds, as of this revision.
CONTENT_COLUMNS = (
    "scope", "label", "description", "source", "primitive", "implementation", "instructions", "criteria", "score_map",
    "role", "axis", "applies_when", "needs_correctness", "weight", "display_order",
)
# The correctness question's revisions use the admin API's names for two columns.
DIRECTIVE_NAMES = {"correctness_weight": "weight", "correctness_source": "source"}
CONTENT_CHANGES = ("update", "revert")


def _decode(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _content(row: Any) -> dict[str, Any]:
    content = {column: row[column] for column in CONTENT_COLUMNS}
    content["criteria"] = _decode(content["criteria"])
    content["score_map"] = _decode(content["score_map"]) or {}
    return content


def _named(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """A revision snapshot's content columns, under their column names."""
    named = {DIRECTIVE_NAMES.get(key, key): value for key, value in (snapshot or {}).items()}
    return {column: named[column] for column in CONTENT_COLUMNS if column in named}


def _same(left: Any, right: Any) -> bool:
    if isinstance(left, (int, float)) and isinstance(right, (int, float)) and not isinstance(left, bool):
        return abs(float(left) - float(right)) < 1e-9
    if isinstance(right, str) and isinstance(left, (int, float)) and not isinstance(left, bool):
        try:
            return abs(float(left) - float(right)) < 1e-9
        except ValueError:
            return False
    return left == right or ((left in (None, {}, [])) and (right in (None, {}, [])))


def _versions(row: Any, revisions: list[Any]) -> tuple[list[dict[str, Any]], dict[int, int]]:
    """The definition's versions, oldest first, and a map from old version numbers to new ones."""
    subject = f"{row['modality']}:{row['key']}"
    updates = [revision for revision in revisions if revision["action"] in CONTENT_CHANGES]
    # Content, newest first: the live row, then each update's "before" laid over the version after it.
    contents = [_content(row)]
    for update in reversed(updates):
        after, before = _named(_decode(update["after"])), _named(_decode(update["before"]))
        mismatched = [column for column, value in after.items() if not _same(value, contents[0][column])]
        if mismatched:
            raise RuntimeError(
                f"{subject}: revision {update['id']} says it made {', '.join(mismatched)} different from the next version; "
                "the revision log no longer matches the definition."
            )
        contents.insert(0, {**contents[0], **before})
    first = revisions[0] if revisions else None
    versions = [{
        "version": 1,
        "content": contents[0],
        "action": "create" if first is not None and first["action"] == "create" else "seed",
        "created_at": first["created_at"] if first is not None else row["created_at"],
    }]
    for number, (update, content) in enumerate(zip(updates, contents[1:]), start=2):
        versions.append({"version": number, "content": content, "action": update["action"], "created_at": update["created_at"]})

    # Old numbers: every revision recorded the version it left the row at.
    current, mapping = 1, {1: 1}
    for revision in revisions:
        if revision["action"] in CONTENT_CHANGES:
            current += 1
        recorded = (_decode(revision["after"]) or {}).get("version")
        if isinstance(recorded, int):
            mapping[recorded] = current
    if row["version"] not in mapping:
        raise RuntimeError(f"{subject} is at version {row['version']}, which its revision log doesn't reach.")
    if mapping[row["version"]] != len(versions):
        raise RuntimeError(f"{subject}: the revision log places version {row['version']} as {mapping[row['version']]}, not {len(versions)}.")
    return versions, mapping


async def _migrate(connection) -> None:
    await connection.execute(
        """
        CREATE TABLE IF NOT EXISTS signal_definition_version (
            definition_id BIGINT NOT NULL REFERENCES signal_definition(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            content JSONB NOT NULL,
            action VARCHAR(20) NOT NULL CHECK (action IN ('seed', 'create', 'update', 'revert')),
            restored_from INTEGER,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (definition_id, version)
        )
        """
    )
    # The revision log gains "revert": restoring an older version.
    await connection.execute(
        """
        ALTER TABLE signal_definition_revision DROP CONSTRAINT IF EXISTS signal_definition_revision_action_check;
        ALTER TABLE signal_definition_revision ADD CONSTRAINT signal_definition_revision_action_check
            CHECK (action IN ('seed', 'create', 'update', 'archive', 'restore', 'revert'));
        """
    )
    if await connection.fetchval("SELECT EXISTS (SELECT 1 FROM signal_definition_version)"):
        return  # already backfilled
    columns = ", ".join(CONTENT_COLUMNS)
    definitions = await connection.fetch(
        f"SELECT id, key, modality, version, created_at, {columns} FROM signal_definition ORDER BY id"
    )
    for row in definitions:
        subject = f"{row['modality']}:{row['key']}"
        revisions = await connection.fetch(
            "SELECT id, action, before, after, created_at FROM signal_definition_revision WHERE subject = $1 ORDER BY id",
            subject,
        )
        versions, mapping = _versions(row, list(revisions))
        graded = [
            value for (value,) in await connection.fetch(
                "SELECT DISTINCT definition_version FROM submission_signal WHERE signal_definition_id = $1", row["id"]
            )
        ]
        unplaced = sorted(value for value in graded if value not in mapping)
        if unplaced:
            raise RuntimeError(f"{subject}: answers were graded with version(s) {unplaced}, which its revision log doesn't place.")
        await connection.executemany(
            """
            INSERT INTO signal_definition_version (definition_id, version, content, action, created_at)
            VALUES ($1, $2, $3::jsonb, $4, $5)
            """,
            [(row["id"], v["version"], json.dumps(v["content"]), v["action"], v["created_at"]) for v in versions],
        )
        renumbered = {old: new for old, new in mapping.items() if old != new}
        if not renumbered:
            continue
        olds, news = list(renumbered), list(renumbered.values())
        await connection.execute(
            "UPDATE signal_definition SET version = $2 WHERE id = $1", row["id"], mapping[row["version"]]
        )
        await connection.execute(
            """
            UPDATE submission_signal ss SET definition_version = m.new
            FROM unnest($2::int[], $3::int[]) AS m(old, new)
            WHERE ss.signal_definition_id = $1 AND ss.definition_version = m.old
            """,
            row["id"], olds, news,
        )
        for side in ("before", "after"):
            await connection.execute(
                f"""
                UPDATE signal_definition_revision r
                SET {side} = jsonb_set(r.{side}, '{{version}}', to_jsonb(m.new))
                FROM unnest($2::int[], $3::int[]) AS m(old, new)
                WHERE r.subject = $1 AND jsonb_typeof(r.{side}->'version') = 'number'
                  AND (r.{side}->>'version')::int = m.old
                """,
                subject, olds, news,
            )


def upgrade() -> None:
    connection = op.get_bind().connection.driver_connection
    await_only(_migrate(connection))


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0027 is forward-only: restore from a backup taken before upgrading.")
