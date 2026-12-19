"""Migration 0027: signal versions count content changes, and each version's content is stored.

Each test builds a throwaway database at 0026 with two definitions shaped like the live data: one
edited twice (versions 1, 2, 3), one archived and restored with no content change (numbered 1, 2,
3 before; 1 after), both with graded answers.
"""

from __future__ import annotations

import json

import asyncpg
import pytest

from tests.test_question_tables_migration import _run, _upgrade

NEAR_MISS = {"label": "Near miss", "instructions": "How close?", "weight": 0.1}


async def _definition(conn, key: str, version: int, weight: float, status: str = "active") -> int:
    return await conn.fetchval(
        """
        INSERT INTO signal_definition (key, modality, label, source, primitive, instructions, role, weight, version, status, criteria)
        VALUES ($1, 'mcq', $2, 'jev', 'score', 'How close?', 'dimension', $3, $4, $5, '["Far", "Near"]')
        RETURNING id
        """,
        key, NEAR_MISS["label"], weight, version, status,
    )


async def _revision(conn, subject: str, action: str, before: dict | None, after: dict | None) -> None:
    await conn.execute(
        "INSERT INTO signal_definition_revision (subject, action, before, after) VALUES ($1, $2, $3::jsonb, $4::jsonb)",
        subject, action, json.dumps(before) if before else None, json.dumps(after) if after else None,
    )


async def _graded(conn, definition_id: int, version: int) -> None:
    submission = await conn.fetchval("INSERT INTO submission (answer, recall_question_id) VALUES ('a', (SELECT min(id) FROM recall_question)) RETURNING id")
    await conn.execute(
        """
        INSERT INTO submission_signal (submission_id, signal_definition_id, definition_version, role, weight, label, status, source, position)
        VALUES ($1, $2, $3, 'dimension', 0.1, 'Near miss', 'scored', 'jev', 0)
        """,
        submission, definition_id, version,
    )


async def _seed(url: str, *, drift: bool = False) -> None:
    await _upgrade(url, "0026")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute("INSERT INTO recall_question (target, content_hash) VALUES ('t', repeat('a', 64))")
        edited = await _definition(conn, "nearMiss", 3, 0.99 if drift else 0.1)
        await _revision(conn, "mcq:nearMiss", "seed", None, {"key": "nearMiss", "weight": 0.1})
        await _revision(conn, "mcq:nearMiss", "update", {"weight": 0.1, "version": 1}, {"weight": 0.15, "version": 2})
        await _revision(conn, "mcq:nearMiss", "update", {"weight": 0.15, "version": 2}, {"weight": 0.1, "version": 3})
        await _graded(conn, edited, 2)
        await _graded(conn, edited, 3)

        toggled = await _definition(conn, "completionTime", 3, 0.05)
        await _revision(conn, "mcq:completionTime", "seed", None, {"key": "completionTime"})
        await _revision(conn, "mcq:completionTime", "archive", {"status": "active", "version": 1}, {"status": "archived", "version": 2})
        await _revision(conn, "mcq:completionTime", "restore", {"status": "archived", "version": 2}, {"status": "active", "version": 3})
        await _graded(conn, toggled, 1)
        await _graded(conn, toggled, 3)
    finally:
        await conn.close()


async def _migrate_and_read(url: str) -> dict:
    await _seed(url)
    await _upgrade(url, "0027")
    conn = await asyncpg.connect(url)
    try:
        definitions = {row["key"]: row["version"] for row in await conn.fetch("SELECT key, version FROM signal_definition")}
        versions = {}
        for row in await conn.fetch(
            "SELECT d.key, v.version, v.action, v.content FROM signal_definition_version v "
            "JOIN signal_definition d ON d.id = v.definition_id ORDER BY d.key, v.version"
        ):
            versions.setdefault(row["key"], []).append((row["version"], row["action"], json.loads(row["content"])["weight"]))
        graded = {}
        for row in await conn.fetch(
            "SELECT d.key, ss.definition_version FROM submission_signal ss JOIN signal_definition d ON d.id = ss.signal_definition_id "
            "ORDER BY d.key, ss.definition_version"
        ):
            graded.setdefault(row["key"], []).append(row["definition_version"])
        revisions = [
            (row["subject"], row["action"], row["b"], row["a"]) for row in await conn.fetch(
                "SELECT subject, action, (before->>'version')::int b, (after->>'version')::int a FROM signal_definition_revision "
                "WHERE action <> 'seed' ORDER BY id"
            )
        ]
        check = await conn.fetchval(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'signal_definition_revision_action_check'"
        )
        return {"definitions": definitions, "versions": versions, "graded": graded, "revisions": revisions, "check": check}
    finally:
        await conn.close()


@pytest.mark.integration
def test_versions_are_stored_and_renumbered_to_count_content_changes() -> None:
    result = _run(_migrate_and_read)

    assert result["definitions"] == {"nearMiss": 3, "completionTime": 1}
    assert result["versions"]["nearMiss"] == [(1, "seed", 0.1), (2, "update", 0.15), (3, "update", 0.1)]
    assert result["versions"]["completionTime"] == [(1, "seed", 0.05)]
    assert result["graded"] == {"completionTime": [1, 1], "nearMiss": [2, 3]}
    assert result["revisions"] == [
        ("mcq:nearMiss", "update", 1, 2), ("mcq:nearMiss", "update", 2, 3),
        ("mcq:completionTime", "archive", 1, 1), ("mcq:completionTime", "restore", 1, 1),
    ]
    assert "revert" in result["check"]


async def _drifted(url: str) -> dict:
    await _seed(url, drift=True)
    with pytest.raises(RuntimeError) as error:
        await _upgrade(url, "0027")
    conn = await asyncpg.connect(url)
    try:
        exists = await conn.fetchval("SELECT to_regclass('signal_definition_version') IS NOT NULL")
        version = await conn.fetchval("SELECT version FROM signal_definition WHERE key = 'completionTime'")
        return {"message": str(error.value), "table": exists, "version": version}
    finally:
        await conn.close()


@pytest.mark.integration
def test_0027_stops_when_the_revision_log_disagrees_with_the_definition() -> None:
    result = _run(_drifted)
    assert "no longer matches the definition" in result["message"]
    # Nothing was renumbered.
    assert result["version"] == 3
