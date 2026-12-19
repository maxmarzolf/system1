"""Persistence for per-card verified learner target variants."""

from __future__ import annotations

import json
from typing import Any

from app.repositories.base import acquire_connection


def _row_to_dict(row: Any) -> dict[str, Any]:
    raw_map = row["naming_map"]
    if isinstance(raw_map, str):
        try:
            naming_map = json.loads(raw_map)
        except json.JSONDecodeError:
            naming_map = {}
    elif isinstance(raw_map, dict):
        naming_map = dict(raw_map)
    else:
        naming_map = {}
    return {
        "card_id": str(row["card_id"]),
        "adapted_target": str(row["adapted_target"]),
        "source": str(row["source"]),
        "naming_map": {str(k): str(v) for k, v in naming_map.items()},
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def fetch_variant(card_id: str) -> dict[str, Any] | None:
    normalized = (card_id or "").strip()
    if not normalized:
        return None
    async with acquire_connection() as conn:
        row = await conn.fetchrow(
            """
            SELECT card_id, adapted_target, source, naming_map, created_at, updated_at
            FROM card_learner_variant
            WHERE card_id = $1
            """,
            normalized,
        )
    return _row_to_dict(row) if row else None


async def fetch_variants_for_cards(card_ids: list[str]) -> dict[str, dict[str, Any]]:
    normalized = [cid.strip() for cid in card_ids if isinstance(cid, str) and cid.strip()]
    if not normalized:
        return {}
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            """
            SELECT card_id, adapted_target, source, naming_map, created_at, updated_at
            FROM card_learner_variant
            WHERE card_id = ANY($1::varchar[])
            """,
            normalized,
        )
    return {str(row["card_id"]): _row_to_dict(row) for row in rows}


async def upsert_variant(
    *,
    card_id: str,
    adapted_target: str,
    source: str,
    naming_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    async with acquire_connection() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO card_learner_variant (card_id, adapted_target, source, naming_map, updated_at)
            VALUES ($1, $2, $3, $4::jsonb, NOW())
            ON CONFLICT (card_id) DO UPDATE
            SET adapted_target = EXCLUDED.adapted_target,
                source = EXCLUDED.source,
                naming_map = EXCLUDED.naming_map,
                updated_at = NOW()
            RETURNING card_id, adapted_target, source, naming_map, created_at, updated_at
            """,
            card_id.strip(),
            adapted_target,
            source,
            json.dumps(naming_map or {}),
        )
    return _row_to_dict(row)


async def delete_variant(card_id: str) -> bool:
    normalized = (card_id or "").strip()
    if not normalized:
        return False
    async with acquire_connection() as conn:
        status = await conn.execute(
            "DELETE FROM card_learner_variant WHERE card_id = $1",
            normalized,
        )
    return status != "DELETE 0"
