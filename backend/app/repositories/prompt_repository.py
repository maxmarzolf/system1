"""Versioned learner-facing questions, keyed by card and modality.

The original modality question tables remain answer snapshots. This repository owns the
question shown on the next practice card and its edit history.
"""

from __future__ import annotations

import json
from typing import Any

from app.repositories.base import acquire_connection

_COLUMNS = "id, card_id, card_title, modality, question, version, created_at, updated_at"
_MODALITIES = frozenset({"total-recall", "ghost-rep", "mcq", "microdrill"})


class PromptVersionConflict(RuntimeError):
    pass


def _decode(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _row(value: Any) -> dict[str, Any]:
    record = dict(value)
    return {
        "id": int(record["id"]),
        "cardId": record["card_id"],
        "cardTitle": record["card_title"],
        "modality": record["modality"],
        "question": record["question"],
        "version": int(record["version"]),
        "createdAt": record["created_at"].isoformat(),
        "updatedAt": record["updated_at"].isoformat(),
    }


def _modality(value: str) -> str:
    if value not in _MODALITIES:
        raise ValueError(f"Unsupported prompt modality {value!r}.")
    return value


async def fetch(card_id: str, modality: str) -> dict[str, Any] | None:
    async with acquire_connection() as conn:
        row = await conn.fetchrow(
            f"SELECT {_COLUMNS} FROM prompt_questions WHERE card_id = $1 AND modality = $2",
            card_id, _modality(modality),
        )
    return _row(row) if row else None


async def list_questions(modality: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    if modality is not None:
        _modality(modality)
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            f"SELECT {_COLUMNS} FROM prompt_questions WHERE ($1::varchar IS NULL OR modality = $1) "
            "ORDER BY updated_at DESC, id DESC LIMIT $2",
            modality, limit,
        )
    return [_row(row) for row in rows]


async def create_if_absent(
    *, card_id: str, card_title: str, modality: str, question: str,
    action: str = "generate", generation_trace: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Store the first question atomically. Concurrent generation keeps the first committed result."""
    _modality(modality)
    if action not in {"generate", "create"}:
        raise ValueError(f"Invalid first-question action {action!r}.")
    async with acquire_connection() as conn, conn.transaction():
        row = await conn.fetchrow(
            f"""INSERT INTO prompt_questions (card_id, card_title, modality, question)
                VALUES ($1, $2, $3, $4) ON CONFLICT (card_id, modality) DO NOTHING
                RETURNING {_COLUMNS}""",
            card_id, card_title, modality, question.strip(),
        )
        if row is None:
            row = await conn.fetchrow(
                f"SELECT {_COLUMNS} FROM prompt_questions WHERE card_id = $1 AND modality = $2",
                card_id, modality,
            )
            return _row(row)
        created = _row(row)
        await _record(conn, created, action, None, None, generation_trace)
        return created


async def _record(
    conn: Any, current: dict[str, Any], action: str, before: dict[str, Any] | None,
    restored_from: int | None, generation_trace: list[dict[str, Any]] | None,
) -> None:
    await conn.execute(
        """INSERT INTO prompt_version
            (prompt_question_id, version, question, action, restored_from, generation_trace)
            VALUES ($1, $2, $3, $4, $5, $6::jsonb)""",
        current["id"], current["version"], current["question"], action, restored_from,
        json.dumps(generation_trace or [], default=str),
    )
    await conn.execute(
        """INSERT INTO prompt_revision (prompt_question_id, action, before, after)
            VALUES ($1, $2, $3::jsonb, $4::jsonb)""",
        current["id"], action, json.dumps(before) if before else None, json.dumps(current),
    )


async def update(
    card_id: str, modality: str, question: str, expected_version: int,
    *, action: str = "edit", generation_trace: list[dict[str, Any]] | None = None,
    restored_from: int | None = None,
) -> dict[str, Any] | None:
    """Make a content change the next version; an unchanged save is a no-op."""
    _modality(modality)
    if action not in {"edit", "regenerate", "revert"}:
        raise ValueError(f"Invalid question action {action!r}.")
    async with acquire_connection() as conn, conn.transaction():
        before_row = await conn.fetchrow(
            f"SELECT {_COLUMNS} FROM prompt_questions WHERE card_id = $1 AND modality = $2 FOR UPDATE",
            card_id, modality,
        )
        if before_row is None:
            return None
        before = _row(before_row)
        if before["version"] != expected_version:
            raise PromptVersionConflict(f"Question changed since it was loaded (version {before['version']}).")
        text = question.strip()
        if before["question"] == text:
            return before
        row = await conn.fetchrow(
            f"""UPDATE prompt_questions SET question = $3, version = version + 1, updated_at = NOW()
                WHERE card_id = $1 AND modality = $2 RETURNING {_COLUMNS}""",
            card_id, modality, text,
        )
        current = _row(row)
        await _record(conn, current, action, before, restored_from, generation_trace)
        return current


async def versions(card_id: str, modality: str) -> list[dict[str, Any]] | None:
    _modality(modality)
    async with acquire_connection() as conn:
        question_id = await conn.fetchval(
            "SELECT id FROM prompt_questions WHERE card_id = $1 AND modality = $2", card_id, modality
        )
        if question_id is None:
            return None
        rows = await conn.fetch(
            """SELECT version, question, action, restored_from, generation_trace, created_at
               FROM prompt_version WHERE prompt_question_id = $1 ORDER BY version DESC""",
            question_id,
        )
    return [{
        "version": int(row["version"]), "question": row["question"], "action": row["action"],
        "restoredFrom": row["restored_from"], "generationTrace": _decode(row["generation_trace"]),
        "createdAt": row["created_at"].isoformat(),
    } for row in rows]


async def revisions(card_id: str, modality: str) -> list[dict[str, Any]] | None:
    _modality(modality)
    async with acquire_connection() as conn:
        question_id = await conn.fetchval(
            "SELECT id FROM prompt_questions WHERE card_id = $1 AND modality = $2", card_id, modality
        )
        if question_id is None:
            return None
        rows = await conn.fetch(
            """SELECT id, action, before, after, created_at FROM prompt_revision
               WHERE prompt_question_id = $1 ORDER BY id DESC""",
            question_id,
        )
    return [{
        "id": int(row["id"]), "action": row["action"], "before": _decode(row["before"]),
        "after": _decode(row["after"]), "createdAt": row["created_at"].isoformat(),
    } for row in rows]


async def restore(card_id: str, modality: str, version: int, expected_version: int) -> dict[str, Any] | None:
    _modality(modality)
    async with acquire_connection() as conn:
        old = await conn.fetchval(
            """SELECT v.question FROM prompt_version v JOIN prompt_questions p ON p.id = v.prompt_question_id
               WHERE p.card_id = $1 AND p.modality = $2 AND v.version = $3""",
            card_id, modality, version,
        )
    if old is None:
        return None
    return await update(card_id, modality, old, expected_version, action="revert", restored_from=version)
