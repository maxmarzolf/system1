"""Stored generated exercises (microdrills, ladder rungs): what was asked and the server's answer.

Each modality has its own table (``microdrill_question``, ``ladder_question``)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, TypedDict
from uuid import uuid4

from app.repositories.base import acquire_connection

TABLES = {"microdrill": "microdrill_question", "ladder": "ladder_question"}


def _table(modality: str) -> str:
    try:
        return TABLES[modality]
    except KeyError:
        raise ValueError(f"{modality!r} has no exercise table") from None


def _question_column(modality: str) -> str:
    _table(modality)
    return "question" if modality == "microdrill" else "prompt"


def _columns(modality: str) -> str:
    return f"id, algorithm_slug, {_question_column(modality)} AS prompt, reference, metadata, generation_trace, created_at"


class StoredExercise(TypedDict):
    id: str
    modality: str
    algorithmSlug: str | None
    prompt: str
    reference: str
    metadata: dict[str, Any]
    generationTrace: list[dict[str, Any]]
    createdAt: str


def _decode(value: Any, default: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return default
    return value if value is not None else default


def stored_exercise(row: Any, modality: str) -> StoredExercise:
    record = dict(row)
    created = record.get("created_at")
    return {
        "id": str(record["id"]),
        "modality": modality,
        "algorithmSlug": record.get("algorithm_slug"),
        "prompt": str(record["prompt"]),
        "reference": str(record["reference"]),
        "metadata": _decode(record.get("metadata"), {}),
        "generationTrace": _decode(record.get("generation_trace"), []),
        "createdAt": created.isoformat() if isinstance(created, datetime) else str(created or ""),
    }


async def insert_exercise_row(
    conn: Any,
    *,
    modality: str,
    prompt: str,
    reference: str,
    metadata: dict[str, Any],
    generation_trace: list[dict[str, Any]],
    algorithm_slug: str | None = None,
) -> StoredExercise:
    """Store a generated item on ``conn``; an algorithm slug not in ``algorithm`` is stored as NULL."""
    item_id = f"{modality}-{datetime.now(tz=timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:8]}"
    row = await conn.fetchrow(
        f"""
        INSERT INTO {_table(modality)} (id, algorithm_slug, {_question_column(modality)}, reference, metadata, generation_trace)
        VALUES ($1, (SELECT slug FROM algorithm WHERE slug = $2), $3, $4, $5::text::jsonb, $6::text::jsonb)
        RETURNING {_columns(modality)}
        """,
        item_id,
        algorithm_slug,
        prompt,
        reference,
        json.dumps(metadata),
        json.dumps(generation_trace, default=str),
    )
    return stored_exercise(row, modality)


async def insert_exercise(
    *,
    modality: str,
    prompt: str,
    reference: str,
    metadata: dict[str, Any],
    generation_trace: list[dict[str, Any]],
    algorithm_slug: str | None = None,
) -> StoredExercise:
    """Store a generated item; an algorithm slug not in ``algorithm`` is stored as NULL."""
    async with acquire_connection() as conn:
        return await insert_exercise_row(
            conn,
            modality=modality,
            prompt=prompt,
            reference=reference,
            metadata=metadata,
            generation_trace=generation_trace,
            algorithm_slug=algorithm_slug,
        )


async def fetch_exercise(item_id: str, modality: str) -> StoredExercise | None:
    async with acquire_connection() as conn:
        row = await conn.fetchrow(f"SELECT {_columns(modality)} FROM {_table(modality)} WHERE id = $1", item_id)
    return stored_exercise(row, modality) if row else None


async def fetch_recent_exercises(modality: str, limit: int = 25) -> list[StoredExercise]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(f"SELECT {_columns(modality)} FROM {_table(modality)} ORDER BY created_at DESC LIMIT $1", limit)
    return [stored_exercise(row, modality) for row in rows]
