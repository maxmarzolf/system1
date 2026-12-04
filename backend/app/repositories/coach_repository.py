from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from typing import Any, cast

from app.repositories.base import acquire_connection
from app.repositories.multiple_choice_repository import (
    MULTIPLE_CHOICE_PROBLEM_COLUMNS,
    StoredMultipleChoiceProblem,
    stored_multiple_choice_problem,
)
from app.repositories.question_repository import SUBMISSION_WITH_QUESTION
from app.repositories.submission_signal_repository import attach_signals
from app.repositories.types import PracticeHistoryEntry, PracticeHistoryRow

_PRACTICE_HISTORY_SELECT = f"""
    SELECT
        a.id AS "attemptId",
        COALESCE(a.session_id, '') AS "sessionId",
        COALESCE(a.interaction_id, '') AS "interactionId",
        a.card_key AS "cardId",
        COALESCE(a.card_title, q.question_text, a.multiple_choice_problem_id) AS "cardTitle",
        COALESCE(q.question_text, NULLIF(a.generated_card->>'prompt', ''), '') AS question,
        a.correct_answer AS "correctAnswer",
        a.answer AS "userAnswer",
        a.successful,
        a.id,
        a.elapsed_ms,
        a.flow_context,
        a.modality_context,
        a.modality,
        a.live_coach_used AS "liveCoachUsed",
        a.category_tags AS "categoryTags",
        a.generated_card AS "generatedCard",
        a.created_at
    FROM {SUBMISSION_WITH_QUESTION} a
    LEFT JOIN mcq_question q ON q.id = a.multiple_choice_problem_id
"""


async def fetch_practice_history_rows(
    card_id: str,
    skill_tags: list[str],
    limit: int = 20,
) -> list[PracticeHistoryRow]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            f"""
            {_PRACTICE_HISTORY_SELECT}
            WHERE a.card_key = $1
               OR a.flow_context->>'anchorCardId' = $1
               OR a.category_tags && $2::text[]
            ORDER BY a.created_at DESC, a.id DESC
            LIMIT $3
            """,
            card_id,
            skill_tags,
            limit,
        )
        # ``signals`` (elapsed time, evaluation, flow, modality) is put back together from the new tables.
        records = await attach_signals(conn, [dict(row) for row in rows])

    return [cast(PracticeHistoryRow, record) for record in records]


def _parse_json_field(value: Any, default_value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except ValueError:
            return default_value
        return parsed if isinstance(parsed, type(default_value)) else default_value
    return default_value


def _normalize_question_fingerprint_text(value: str) -> str:
    text = str(value or "").replace("\r\n", "\n").strip()
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(lines).strip()


def _multiple_choice_question_fingerprint(question: dict[str, Any]) -> str:
    question_text = _normalize_question_fingerprint_text(str(question.get("question") or ""))
    normalized_choices = sorted(
        _normalize_question_fingerprint_text(str(choice.get("text") or ""))
        for choice in question.get("choices", [])
        if isinstance(choice, dict)
    )
    normalized_correct_text = _normalize_question_fingerprint_text(
        next(
            (
                str(choice.get("text") or "")
                for choice in question.get("choices", [])
                if isinstance(choice, dict) and str(choice.get("id") or "") == str(question.get("correctChoiceId") or "")
            ),
            "",
        )
    )
    payload = json.dumps(
        {
            "kind": "mcq",
            "question": question_text,
            "choices": normalized_choices,
            "correctText": normalized_correct_text,
        },
        separators=(",", ":"),
        ensure_ascii=True,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def fetch_practice_history_entries(
    card_id: str,
    skill_tags: list[str],
    limit: int = 20,
) -> list[PracticeHistoryEntry]:
    rows = await fetch_practice_history_rows(card_id, skill_tags, limit)
    history: list[PracticeHistoryEntry] = []
    for row in rows:
        stored_signals = _parse_json_field(row["signals"], {})
        evaluation = _parse_json_field(stored_signals.get("evaluation"), {})
        history.append({
            "attemptId": int(row["attemptId"]),
            "sessionId": str(row["sessionId"] or ""),
            "interactionId": str(row["interactionId"] or ""),
            "cardId": row["cardId"],
            "cardTitle": row["cardTitle"],
            "question": row["question"] or "",
            "correctAnswer": row["correctAnswer"] or "",
            "userAnswer": row["userAnswer"] or "",
            "successful": bool(row["successful"]),
            "signals": {
                "elapsedMs": int(stored_signals.get("elapsed_ms") or 0),
                "evaluation": evaluation or None,
                "flow": _parse_json_field(stored_signals.get("flow"), {}),
                "modality": _parse_json_field(stored_signals.get("modality"), {}),
            },
            "modality": str(row["modality"] or "total-recall"),
            "liveCoachUsed": bool(row["liveCoachUsed"]),
            "categoryTags": list(row["categoryTags"] or []),
            "generatedCard": _parse_json_field(row["generatedCard"], {}),
            "createdAt": row["created_at"].isoformat() if row["created_at"] else "",
        })
    return history


async def insert_generated_multiple_choice_question_rows(
    *,
    questions: list[dict[str, Any]],
    algorithm_slugs: list[str | None],
    created_at: datetime,
    generation_traces: list[list[dict[str, Any]]] | None = None,
) -> list[StoredMultipleChoiceProblem | None]:
    """Upsert generated questions; rows are immutable once stored.

    Returns one entry per input question (``None`` when it was skipped). A
    question that matches an existing fingerprint returns the *stored* row, so
    callers serve the stored id and choice order that submissions grade against.
    ``algorithm_slugs`` runs parallel to ``questions``; a slug not in ``algorithm`` is stored as NULL.
    ``generation_traces`` (also parallel) are the LLM exchanges that made each question; a
    question that matches a stored one keeps the stored row's trace.
    """
    traces = generation_traces if generation_traces is not None else [[] for _ in questions]
    stored: list[StoredMultipleChoiceProblem | None] = []
    async with acquire_connection() as conn:
        for question, algorithm_slug, trace in zip(questions, algorithm_slugs, traces, strict=True):
            choices = [choice for choice in question.get("choices", []) if isinstance(choice, dict)]
            if len(choices) < 4:
                stored.append(None)
                continue

            choices_json = json.dumps(
                [{"id": str(choice.get("id") or ""), "text": str(choice.get("text") or "")} for choice in choices[:4]]
            )
            fingerprint = _multiple_choice_question_fingerprint(question)
            row = await conn.fetchrow(
                f"""
                INSERT INTO mcq_question
                    (id, question_text, explanation, choices, correct_choice_id, algorithm_slug, fingerprint, created_at,
                     generation_trace, tags)
                VALUES ($1, $2, $3, $4::jsonb, $5, (SELECT slug FROM algorithm WHERE slug = $6), $7, $8, $9::jsonb, $10)
                -- Stored rows never change, except that a row stored before questions had tags takes them.
                ON CONFLICT (fingerprint) DO UPDATE
                    SET tags = CASE WHEN cardinality(mcq_question.tags) = 0 THEN EXCLUDED.tags ELSE mcq_question.tags END
                RETURNING {MULTIPLE_CHOICE_PROBLEM_COLUMNS}
                """,
                str(question.get("id") or ""),
                str(question.get("question") or ""),
                str(question.get("explanation") or ""),
                choices_json,
                str(question.get("correctChoiceId") or ""),
                algorithm_slug,
                fingerprint,
                created_at,
                json.dumps(trace, default=str),
                [str(tag) for tag in question.get("tags") or []],
            )
            stored.append(stored_multiple_choice_problem(dict(row)) if row else None)
    return stored
