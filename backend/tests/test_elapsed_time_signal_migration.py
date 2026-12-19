"""Migration 0024: elapsed time moves from ``submission.elapsed_ms`` into the timing signal row.

Each test builds a throwaway database at 0023 with one answer of every shape the live data has (a
timing row that holds the time, a rubric-only timing row with no value, no timing row, never
measured), upgrades, and checks every time reads back and every stored evaluation is unchanged.
"""

from __future__ import annotations

import asyncpg
import pytest

from app.repositories.submission_signal_repository import definition_refs, fetch_evaluations, insert_evaluation
from tests.test_question_tables_migration import _run, _upgrade

# The reader's elapsed time as of 0024 (the app's reader has moved on with later revisions).
_READER_ELAPSED_AT_0024 = """COALESCE((
    SELECT round(ss.value_number)::int FROM submission_signal ss
    JOIN signal_definition sd ON sd.id = ss.signal_definition_id
    WHERE ss.submission_id = s.id AND sd.key = 'completionTime' AND ss.value_number IS NOT NULL LIMIT 1
), 0)"""

SPEED = {"key": "completionTime", "label": "Speed and fluency", "role": "modifier"}
CONCEPT = {"key": "conceptRecognition", "label": "Concept", "role": "dimension"}

# name: (elapsed_ms, evaluation or None)
ANSWERS = {
    # Graded by the timing signal: its row holds the time.
    "timed": (1500, {"verdict": "sound", "signalResults": {
        "completionTime": {**SPEED, "status": "scored", "raw": 1500, "score": 100.0},
    }}),
    # An LLM-grader rubric entry: a timing row with no value, outside the results.
    "rubric_only": (2500, {"verdict": "sound", "modifiers": {
        "completionTime": {"key": "completionTime", "label": "Speed and fluency", "status": "strong", "score": 90.0,
                           "evidence": [], "missing": []},
    }}),
    # Graded before the timing signal existed: no timing row.
    "untimed_row": (3500, {"verdict": "sound", "signalResults": {
        "conceptRecognition": {**CONCEPT, "status": "scored", "raw": None, "score": 80.0},
    }}),
    # Never measured.
    "unmeasured": (0, None),
}


async def _seed(url: str, *, timed_value: float = 1500) -> dict[str, int]:
    await _upgrade(url, "0023")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute("INSERT INTO mcq_question (id, question_text, fingerprint) VALUES ('fx-mcq', 'q', 'fx-mcq')")
        await conn.execute(
            """INSERT INTO signal_definition
                   (key, modality, label, source, implementation, primitive, instructions, role, weight, status, version, archived_at)
               VALUES ('completionTime', 'mcq', 'Speed and fluency', 'deterministic', 'completionTime', NULL, '', 'modifier', 0.05,
                       'archived', 2, now()),
                      ('conceptRecognition', 'mcq', 'Concept', 'jev', NULL, 'noul', 'Named it?', 'dimension', 0.2, 'active', 1, NULL)"""
        )
        definitions = await definition_refs(conn, "mcq")
        ids = {}
        for name, (elapsed_ms, evaluation) in ANSWERS.items():
            ids[name] = await conn.fetchval(
                "INSERT INTO submission (answer, mcq_question_id, elapsed_ms, modality) VALUES ('a', 'fx-mcq', $1, 'mcq') RETURNING id",
                elapsed_ms,
            )
            if evaluation is not None:
                await insert_evaluation(conn, ids[name], evaluation, definitions)
        await conn.execute("UPDATE submission_signal SET source = 'llm-grader' WHERE submission_id = $1", ids["rubric_only"])
        if timed_value != 1500:
            await conn.execute("UPDATE submission_signal SET value_number = $2 WHERE submission_id = $1", ids["timed"], timed_value)
        return ids
    finally:
        await conn.close()


async def _columns(conn) -> set[str]:
    return {row["column_name"] for row in await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'submission'")}


async def _migrate_and_read(url: str) -> dict:
    ids = await _seed(url)
    conn = await asyncpg.connect(url)
    try:
        before = await fetch_evaluations(conn, ids.values())
    finally:
        await conn.close()
    await _upgrade(url, "0024")
    conn = await asyncpg.connect(url)
    try:
        return {
            "ids": ids,
            "before": before,
            "after": await fetch_evaluations(conn, ids.values()),
            "columns": await _columns(conn),
            "elapsed": {row["id"]: row["elapsed_ms"] for row in await conn.fetch(
                f"SELECT s.id, {_READER_ELAPSED_AT_0024} AS elapsed_ms FROM submission s")},
            "timing_rows": {row["submission_id"]: dict(row) for row in await conn.fetch(
                """SELECT ss.* FROM submission_signal ss JOIN signal_definition d ON d.id = ss.signal_definition_id
                   WHERE d.key = 'completionTime'""")},
            "definition": dict(await conn.fetchrow(
                "SELECT status, archived_at, id, version FROM signal_definition WHERE key = 'completionTime'")),
        }
    finally:
        await conn.close()


@pytest.mark.integration
def test_every_measured_time_moves_to_the_signal_row_and_the_column_is_dropped() -> None:
    result = _run(_migrate_and_read)
    ids, elapsed, rows = result["ids"], result["elapsed"], result["timing_rows"]

    assert "elapsed_ms" not in result["columns"]
    assert {name: elapsed[ids[name]] for name in ANSWERS} == {name: answer[0] for name, answer in ANSWERS.items()}
    assert result["after"] == result["before"]  # every stored evaluation reads back unchanged
    assert result["definition"]["status"] == "active" and result["definition"]["archived_at"] is None

    assert (rows[ids["rubric_only"]]["value_kind"], rows[ids["rubric_only"]]["value_number"]) == ("integer", 2500)
    backfilled = rows[ids["untimed_row"]]
    assert backfilled["status"] == "not_applicable" and backfilled["in_results"] is False
    assert backfilled["score"] is None and backfilled["rubric_placement"] is None
    assert (backfilled["value_kind"], backfilled["value_number"], backfilled["source"]) == ("integer", 3500, "deterministic")
    assert backfilled["definition_version"] == result["definition"]["version"]
    assert ids["unmeasured"] not in rows


async def _mismatch(url: str) -> set[str]:
    await _seed(url, timed_value=999)
    with pytest.raises(RuntimeError, match="different time"):
        await _upgrade(url, "0024")
    conn = await asyncpg.connect(url)
    try:
        return await _columns(conn)
    finally:
        await conn.close()


@pytest.mark.integration
def test_0024_stops_when_a_timing_row_disagrees_with_elapsed_ms() -> None:
    assert "elapsed_ms" in _run(_mismatch)  # nothing was dropped
