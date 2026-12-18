"""Persistence for live coach sessions and trajectory signals."""

from __future__ import annotations

import json
from typing import Any

from app.repositories.base import acquire_connection


async def create_session(
    *,
    card_id: str,
    card_title: str = "",
    algorithm_slug: str | None = None,
    modality: str = "total-recall",
    provider: str = "",
    model: str = "",
) -> int:
    async with acquire_connection() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO live_coach_session (card_id, card_title, algorithm_slug, modality, provider, model)
            VALUES ($1, $2, (SELECT slug FROM algorithm WHERE slug = $3), $4, $5, $6)
            RETURNING id
            """,
            card_id,
            card_title,
            algorithm_slug,
            modality,
            provider,
            model,
        )
    return int(row["id"])


async def append_signal(
    *,
    session_id: int,
    sequence: int,
    kind: str,
    elapsed_ms: int = 0,
    frontier_line: int | None = None,
    code_snapshot: str | None = None,
    message: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    async with acquire_connection() as conn:
        await conn.execute(
            """
            INSERT INTO live_coach_signal
                (session_id, sequence, kind, elapsed_ms, frontier_line, code_snapshot, message, metadata)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb)
            """,
            session_id,
            sequence,
            kind,
            max(0, int(elapsed_ms)),
            frontier_line,
            code_snapshot,
            message,
            json.dumps(metadata or {}, default=str),
        )


async def update_session_summary(
    *,
    session_id: int,
    stuck_detected: bool,
    stuck_line_number: int | None,
    stuck_line_text: str | None,
    stuck_reason: str | None,
    self_correction_count: int,
    coach_turn_count: int,
    max_progress_line: int,
    outcome: str | None = None,
    pivot_target: str | None = None,
    close_session: bool = False,
) -> None:
    async with acquire_connection() as conn:
        await conn.execute(
            """
            UPDATE live_coach_session
            SET
                stuck_detected = stuck_detected OR $2,
                stuck_line_number = COALESCE($3, stuck_line_number),
                stuck_line_text = COALESCE($4, stuck_line_text),
                stuck_reason = COALESCE($5, stuck_reason),
                self_correction_count = GREATEST(self_correction_count, $6),
                coach_turn_count = GREATEST(coach_turn_count, $7),
                max_progress_line = GREATEST(max_progress_line, $8),
                outcome = CASE
                    WHEN outcome = 'submitted' THEN outcome
                    WHEN $9::varchar IS NOT NULL THEN $9::varchar
                    ELSE outcome
                END,
                pivot_target = COALESCE($10, pivot_target),
                ended_at = CASE WHEN $11 THEN COALESCE(ended_at, NOW()) ELSE ended_at END
            WHERE id = $1
            """,
            session_id,
            stuck_detected,
            stuck_line_number,
            stuck_line_text,
            stuck_reason,
            max(0, int(self_correction_count)),
            max(0, int(coach_turn_count)),
            max(0, int(max_progress_line)),
            outcome,
            pivot_target,
            close_session,
        )


async def link_submission(session_id: int, submission_id: int) -> None:
    async with acquire_connection() as conn:
        await conn.execute(
            """
            UPDATE live_coach_session
            SET submission_id = $2,
                outcome = 'submitted',
                ended_at = COALESCE(ended_at, NOW())
            WHERE id = $1
            """,
            session_id,
            submission_id,
        )


async def fetch_recent_sessions_for_card(card_id: str, limit: int = 8) -> list[dict[str, Any]]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            """
            SELECT
                id,
                card_id,
                card_title,
                algorithm_slug,
                modality,
                provider,
                model,
                submission_id,
                outcome,
                pivot_target,
                stuck_detected,
                stuck_line_number,
                stuck_line_text,
                stuck_reason,
                self_correction_count,
                coach_turn_count,
                max_progress_line,
                started_at,
                ended_at
            FROM live_coach_session
            WHERE card_id = $1
            ORDER BY started_at DESC, id DESC
            LIMIT $2
            """,
            card_id,
            limit,
        )
    return [dict(row) for row in rows]
