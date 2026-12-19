"""Migration 0025: ``submission`` drops ``modality``, ``session_id`` and ``interaction_id``.

Each test builds a throwaway database at 0024 with one answer per modality, upgrades, and checks
the reader derives the same modality from the question FK.
"""

from __future__ import annotations

import asyncpg
import pytest

from tests.test_question_tables_migration import _run, _upgrade

QUESTIONS = (
    ("mcq", "mcq_question_id", "INSERT INTO mcq_question (id, question_text, fingerprint) VALUES ('fx-q', 'q', 'fx-q') RETURNING id"),
    ("total-recall", "recall_question_id",
     "INSERT INTO recall_question (target, content_hash) VALUES ('t', repeat('a', 64)) RETURNING id"),
    ("ghost-rep", "ghost_question_id", "INSERT INTO ghost_question (target, content_hash) VALUES ('t', repeat('b', 64)) RETURNING id"),
    ("microdrill", "microdrill_question_id",
     "INSERT INTO microdrill_question (id, prompt, reference) VALUES ('fx-drill', 'p', 'r') RETURNING id"),
    ("ladder", "ladder_question_id", "INSERT INTO ladder_question (id, prompt, reference) VALUES ('fx-rung', 'p', 'r') RETURNING id"),
)
# The reader's derived modality as of 0025 (the app's reader has moved on with later revisions).
_READER_MODALITY_AT_0025 = """CASE
    WHEN s.mcq_question_id IS NOT NULL THEN 'mcq'
    WHEN s.recall_question_id IS NOT NULL THEN 'total-recall'
    WHEN s.ghost_question_id IS NOT NULL THEN 'ghost-rep'
    WHEN s.microdrill_question_id IS NOT NULL THEN 'microdrill'
    ELSE 'ladder'
END"""
DROPPED = {"modality", "session_id", "interaction_id"}


async def _seed(url: str) -> dict[int, str]:
    await _upgrade(url, "0024")
    conn = await asyncpg.connect(url)
    try:
        modalities = {}
        for modality, column, insert in QUESTIONS:
            question_id = await conn.fetchval(insert)
            submission_id = await conn.fetchval(
                f"INSERT INTO submission (answer, modality, session_id, interaction_id, {column}) "
                "VALUES ('a', $1, 'run-1', $2, $3) RETURNING id",
                modality, f"interaction-{modality}", question_id,
            )
            modalities[submission_id] = modality
        return modalities
    finally:
        await conn.close()


async def _schema(conn) -> tuple[set[str], set[str]]:
    columns = {row["column_name"] for row in await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'submission'")}
    constraints = {row["conname"] for row in await conn.fetch(
        "SELECT conname FROM pg_constraint WHERE conrelid = 'submission'::regclass")}
    return columns, constraints


async def _migrate_and_read(url: str) -> dict:
    before = await _seed(url)
    await _upgrade(url, "0025")
    conn = await asyncpg.connect(url)
    try:
        columns, constraints = await _schema(conn)
        after = {row["id"]: row["modality"] for row in await conn.fetch(f"SELECT s.id, {_READER_MODALITY_AT_0025} AS modality FROM submission s")}
        return {"before": before, "after": after, "columns": columns, "constraints": constraints}
    finally:
        await conn.close()


@pytest.mark.integration
def test_modality_is_derived_from_the_question_and_the_columns_are_dropped() -> None:
    result = _run(_migrate_and_read)

    assert result["after"] == result["before"]
    assert set(result["before"].values()) == {modality for modality, _column, _insert in QUESTIONS}
    assert not DROPPED & result["columns"]
    assert "submission_one_question_check" in result["constraints"]
    assert not {"submission_modality_check", "submission_question_modality_check"} & result["constraints"]


async def _tampered(url: str) -> set[str]:
    ids = await _seed(url)
    conn = await asyncpg.connect(url)
    try:
        await conn.execute("ALTER TABLE submission DROP CONSTRAINT submission_question_modality_check")
        mcq_id = next(submission_id for submission_id, modality in ids.items() if modality == "mcq")
        await conn.execute("UPDATE submission SET modality = 'ladder' WHERE id = $1", mcq_id)
    finally:
        await conn.close()
    with pytest.raises(RuntimeError, match="doesn't match their question"):
        await _upgrade(url, "0025")
    conn = await asyncpg.connect(url)
    try:
        return (await _schema(conn))[0]
    finally:
        await conn.close()


@pytest.mark.integration
def test_0025_stops_when_a_modality_disagrees_with_its_question() -> None:
    assert DROPPED <= _run(_tampered)  # nothing was dropped
