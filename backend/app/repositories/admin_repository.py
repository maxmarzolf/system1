from __future__ import annotations

from app.repositories.base import acquire_connection

PRACTICE_HISTORY_TABLES = [
    "submission",
    "submission_evaluation",
    "submission_signal",
    "recall_question",
    "ghost_question",
    "generated problem rows",
]


async def count_practice_history_rows() -> dict[str, int]:
    async with acquire_connection() as conn:
        row = await conn.fetchrow(
            """
            SELECT
                (SELECT COUNT(*)::int FROM submission) AS submission,
                (SELECT COUNT(*)::int FROM submission_evaluation) AS submission_evaluation,
                (SELECT COUNT(*)::int FROM submission_signal) AS submission_signal,
                (SELECT COUNT(*)::int FROM recall_question WHERE target_kind IS DISTINCT FROM 'catalog') AS recall_question,
                (SELECT COUNT(*)::int FROM ghost_question) AS ghost_question,
                (SELECT COUNT(*)::int FROM recall_question WHERE target_kind = 'catalog' AND card->>'sourceType' = 'generated-llm') AS generated_problems
            """
        )

    if not row:
        return {table: 0 for table in PRACTICE_HISTORY_TABLES}

    return {
        "submission": int(row["submission"] or 0),
        "submission_evaluation": int(row.get("submission_evaluation") or 0),
        "submission_signal": int(row.get("submission_signal") or 0),
        "recall_question": int(row.get("recall_question") or 0),
        "ghost_question": int(row.get("ghost_question") or 0),
        "generated_problems": int(row["generated_problems"] or 0),
    }


async def truncate_practice_history_tables() -> None:
    async with acquire_connection() as conn:
        async with conn.transaction():
            # Keep catalog questions, including core and playlist rows.
            await conn.execute(
                "TRUNCATE TABLE submission_legacy_question_context, submission_signal, submission_evaluation, submission, ghost_question RESTART IDENTITY"
            )
            await conn.execute("DELETE FROM recall_question WHERE target_kind IS DISTINCT FROM 'catalog'")
            await conn.execute("DELETE FROM recall_question WHERE target_kind = 'catalog' AND card->>'sourceType' = 'generated-llm'")
