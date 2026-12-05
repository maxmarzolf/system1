from __future__ import annotations

import asyncio
import json

import asyncpg
import pytest

from app.config import settings
from app.repositories.question_repository import SUBMISSION_WITH_QUESTION, answers_for_card_sql


async def _connect_db() -> asyncpg.Connection:
    return await asyncpg.connect(settings.database_url)


async def _seed_performance_fixture(conn: asyncpg.Connection) -> None:
    await conn.execute(
        """
        INSERT INTO mcq_question (id, question_text, fingerprint)
        VALUES ('mcq-fx-perf-q', 'Performance fixture question', 'fx-perf-fingerprint-q')
        ON CONFLICT (id) DO NOTHING
        """
    )
    # One recall question per card (the target card plus 17 others); the card lives on the question.
    await conn.execute(
        """
        INSERT INTO recall_question (target, content_hash, card_id)
        SELECT 'fx-perf-target-' || c::text, md5('fx-perf-' || c::text) || md5('fx-perf-salt-' || c::text),
               CASE WHEN c = 0 THEN 'fx-perf-card-target' ELSE 'fx-perf-card-' || c::text END
        FROM generate_series(0, 17) AS c
        ON CONFLICT (content_hash) DO NOTHING
        """
    )
    await conn.execute(
        """
        INSERT INTO submission (id, recall_question_id, answer, successful, live_coach_used, created_at)
        SELECT
            920000 + s,
            (SELECT q.id FROM recall_question q
             WHERE q.card_id = CASE WHEN s % 5 = 0 THEN 'fx-perf-card-target' ELSE 'fx-perf-card-' || (s % 17 + 1)::text END),
            'user-answer-' || s::text,
            s % 5 = 0,
            FALSE,
            NOW() - ((s % 720)::text || ' minutes')::interval
        FROM generate_series(1, 800) AS s
        ON CONFLICT (id) DO NOTHING
        """
    )
async def _cleanup_performance_fixture(conn: asyncpg.Connection) -> None:
    await conn.execute("DELETE FROM submission WHERE id BETWEEN 920001 AND 920800")
    await conn.execute("DELETE FROM recall_question WHERE target LIKE 'fx-perf-target-%'")
    await conn.execute("DELETE FROM mcq_question WHERE id = 'mcq-fx-perf-q'")


async def _fetch_index_names(conn: asyncpg.Connection, table_name: str) -> set[str]:
    rows = await conn.fetch(
        """
        SELECT indexname
        FROM pg_indexes
        WHERE schemaname = 'public' AND tablename = $1
        """,
        table_name,
    )
    return {str(row["indexname"]) for row in rows}


async def _explain_json(conn: asyncpg.Connection, sql: str, *args) -> dict:
    async with conn.transaction():
        await conn.execute("SET LOCAL enable_seqscan = off")
        row = await conn.fetchrow(f"EXPLAIN (FORMAT JSON) {sql}", *args)

    if not row:
        raise AssertionError("EXPLAIN returned no rows")

    payload = row[0]
    if isinstance(payload, str):
        parsed = json.loads(payload)
    else:
        parsed = payload

    if not isinstance(parsed, list) or not parsed or not isinstance(parsed[0], dict):
        raise AssertionError("Unexpected EXPLAIN JSON payload")
    return parsed[0]


def _collect_node_types(node: dict) -> list[str]:
    node_type = str(node.get("Node Type") or "")
    children = node.get("Plans") or []
    values = [node_type] if node_type else []
    for child in children:
        if isinstance(child, dict):
            values.extend(_collect_node_types(child))
    return values


def _collect_index_names(node: dict) -> list[str]:
    values: list[str] = []
    index_name = node.get("Index Name")
    if isinstance(index_name, str) and index_name:
        values.append(index_name)
    for child in node.get("Plans") or []:
        if isinstance(child, dict):
            values.extend(_collect_index_names(child))
    return values


@pytest.mark.integration
def test_performance_guard_required_indexes_exist() -> None:
    async def _run() -> None:
        conn = await _connect_db()
        try:
            submission_indexes = await _fetch_index_names(conn, "submission")
            assert "idx_submission_question_type_created_at" not in submission_indexes
            # Answers are looked up by card through their questions (answers_for_card_sql).
            assert "idx_submission_card_id_created_at" not in submission_indexes
            for table in ("recall_question", "ghost_question", "microdrill_question", "ladder_question"):
                assert f"idx_{table}_card_id" in await _fetch_index_names(conn, table), table
            # Tags are not stored; answers count toward their question's algorithm.
            assert "idx_submission_category_tags" not in submission_indexes
            for table in ("recall_question", "ghost_question", "mcq_question"):
                assert any("algorithm" in name for name in await _fetch_index_names(conn, table)), table
            assert "idx_submission_created_at" in submission_indexes
            for question in ("mcq", "recall", "ghost", "microdrill", "ladder"):
                assert f"idx_submission_{question}_question" in submission_indexes
            assert "idx_submission_flow_context_anchor_created_at" in submission_indexes
        finally:
            await conn.close()

    try:
        asyncio.run(_run())
    except (OSError, asyncpg.PostgresError) as exc:
        pytest.skip(f"Postgres not available for integration test: {exc}")


@pytest.mark.integration
def test_performance_guard_history_and_overview_queries_avoid_seq_scan() -> None:
    async def _run() -> None:
        conn = await _connect_db()
        try:
            await _seed_performance_fixture(conn)

            history_explain = await _explain_json(
                conn,
                # The coach's lookup by card, through the reader join.
                f"""
                SELECT a.id
                FROM {SUBMISSION_WITH_QUESTION} a
                WHERE {answers_for_card_sql("$1")}
                ORDER BY a.created_at DESC
                LIMIT $2
                """,
                "fx-perf-card-target",
                25,
            )
            history_plan = history_explain["Plan"]
            history_nodes = _collect_node_types(history_plan)
            history_index_names = _collect_index_names(history_plan)

            assert "Seq Scan" not in history_nodes
            assert any("Index" in name or "idx_submission_" in name for name in history_index_names)

            overview_explain = await _explain_json(
                conn,
                """
                SELECT a.created_at
                FROM submission a
                ORDER BY a.created_at DESC
                LIMIT 100
                """,
            )
            overview_plan = overview_explain["Plan"]
            overview_nodes = _collect_node_types(overview_plan)
            overview_index_names = _collect_index_names(overview_plan)

            assert "Limit" in overview_nodes
            assert "Seq Scan" not in overview_nodes
            assert any(name.startswith("idx_submission_") for name in overview_index_names)
        finally:
            try:
                await _cleanup_performance_fixture(conn)
            finally:
                await conn.close()

    try:
        asyncio.run(_run())
    except (OSError, asyncpg.PostgresError) as exc:
        pytest.skip(f"Postgres not available for integration test: {exc}")
