"""Migration 0026: ``submission`` drops ``modality_context`` and ``card_id``; the card moves onto the question.

Each test builds a throwaway database at 0025 with answers shaped like the live data (recall and
ghost questions with and without a card snapshot, a drill, an MCQ, client missed-line counts),
upgrades, and checks the card and missed-line counts read back and stored evaluations don't change.
"""

from __future__ import annotations

import json

import asyncpg
import pytest

from app.repositories.submission_signal_repository import definition_refs, fetch_evaluations, insert_evaluation
from tests.test_question_tables_migration import _run, _upgrade

# The card key as readers built it before 0026 (frozen).
_OLD_CARD_KEY = "COALESCE(s.card_id, s.mcq_question_id, s.microdrill_question_id, s.ladder_question_id)"
# The card key as of 0026 (frozen; the app's reader may move on).
_CARD_KEY_AT_0026 = """COALESCE(
    (SELECT q.card_id FROM recall_question q WHERE q.id = s.recall_question_id),
    (SELECT q.card_id FROM ghost_question q WHERE q.id = s.ghost_question_id),
    (SELECT q.card_id FROM microdrill_question q WHERE q.id = s.microdrill_question_id),
    (SELECT q.card_id FROM ladder_question q WHERE q.id = s.ladder_question_id),
    s.mcq_question_id, s.microdrill_question_id, s.ladder_question_id
)"""
EVALUATION = {"verdict": "sound", "signalResults": {
    "structure": {"key": "structure", "label": "Structure", "role": "dimension", "status": "scored", "raw": None, "score": 80.0},
}}


async def _seed(url: str, *, conflict: bool = False, legacy: bool = False) -> dict[str, int]:
    await _upgrade(url, "0025")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(
            """INSERT INTO signal_definition (key, modality, label, source, primitive, instructions, role, weight)
               VALUES ('structure', 'total-recall', 'Structure', 'jev', 'noul', 'Structured?', 'dimension', 0.2)"""
        )
        recall = await conn.fetchval(
            """INSERT INTO recall_question (target, content_hash, card) VALUES ('a\nb', repeat('a', 64), '{"id": "card-recall"}')
               RETURNING id"""
        )
        ghost = await conn.fetchval("INSERT INTO ghost_question (target, content_hash) VALUES ('t', repeat('b', 64)) RETURNING id")
        await conn.execute("INSERT INTO microdrill_question (id, prompt, reference) VALUES ('fx-drill', 'p', 'r')")
        await conn.execute("INSERT INTO mcq_question (id, question_text, fingerprint) VALUES ('fx-mcq', 'q', 'fx-mcq')")

        async def answer(column: str, question, card, context: dict) -> int:
            return await conn.fetchval(
                f"INSERT INTO submission (answer, {column}, card_id, modality_context) VALUES ('a', $1, $2, $3::text::jsonb) RETURNING id",
                question, card, json.dumps(context),
            )

        ids = {
            "recall": await answer("recall_question_id", recall, "card-recall", {"kind": "total-recall", "missedLineCount": 2}),
            "recall_again": await answer(
                "recall_question_id", recall, "other-card" if conflict else "card-recall", {"kind": "total-recall"}
            ),
            # An older ghost question with no card snapshot: only the answer knew its card.
            "ghost": await answer("ghost_question_id", ghost, "card-ghost", {"kind": "ghost-rep", "missedLineCount": 0}),
            "drill": await answer("microdrill_question_id", "fx-drill", "card-drill", {"kind": "microdrill", "blankCount": 2}),
            "mcq": await answer("mcq_question_id", "fx-mcq", None, {"kind": "mcq", "selectedChoiceId": "B"}),
        }
        if legacy:
            ids["mcq_again"] = await answer("mcq_question_id", "fx-mcq", None, {"kind": "mcq"})
            await conn.execute(
                "UPDATE submission SET modality_context = modality_context || $1::text::jsonb WHERE id = $2",
                json.dumps({"legacyCard": None, "legacyCorrectAnswer": "A. original answer"}), ids["mcq"],
            )
            await conn.execute(
                "UPDATE submission SET modality_context = modality_context || $1::text::jsonb WHERE id = $2",
                json.dumps({"legacyCard": {"title": "Other card"}, "legacyCorrectAnswer": "B. other answer"}),
                ids["mcq_again"],
            )
            await conn.execute(
                "UPDATE submission SET modality_context = modality_context || $1::text::jsonb WHERE id = $2",
                json.dumps({"legacyProblemSlug": "original-source"}), ids["drill"],
            )
        await insert_evaluation(conn, ids["recall"], EVALUATION, await definition_refs(conn, "total-recall"))
        return ids
    finally:
        await conn.close()


async def _columns(conn) -> set[str]:
    return {row["column_name"] for row in await conn.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'submission'")}


async def _migrate_and_read(url: str, *, legacy: bool = False) -> dict:
    ids = await _seed(url, legacy=legacy)
    conn = await asyncpg.connect(url)
    try:
        before = {
            "keys": {row["id"]: row["key"] for row in await conn.fetch(f"SELECT s.id, {_OLD_CARD_KEY} AS key FROM submission s")},
            "evaluations": await fetch_evaluations(conn, ids.values()),
            "legacy_context": {row["id"]: json.loads(row["modality_context"]) for row in await conn.fetch(
                "SELECT id, modality_context FROM submission WHERE modality_context ?| ARRAY['legacyCard', 'legacyCorrectAnswer', 'legacyProblemSlug']"
            )},
        }
    finally:
        await conn.close()
    await _upgrade(url, "0026")
    conn = await asyncpg.connect(url)
    try:
        return {
            "ids": ids,
            "before": before,
            "keys": {row["id"]: row["key"] for row in await conn.fetch(f"SELECT s.id, {_CARD_KEY_AT_0026} AS key FROM submission s")},
            "evaluations": await fetch_evaluations(conn, ids.values()),
            "columns": await _columns(conn),
            "missed": {row["submission_id"]: dict(row) for row in await conn.fetch(
                """SELECT ss.submission_id, ss.value_number, ss.status, ss.in_results, ss.score, d.role, d.weight
                   FROM submission_signal ss JOIN signal_definition d ON d.id = ss.signal_definition_id
                   WHERE d.key = 'missedLines'""")},
            "drill_card": await conn.fetchval("SELECT card_id FROM microdrill_question WHERE id = 'fx-drill'"),
            "legacy_context": {row["submission_id"]: json.loads(row["context"]) for row in await conn.fetch(
                "SELECT submission_id, context FROM submission_legacy_question_context"
            )},
        }
    finally:
        await conn.close()


@pytest.mark.integration
def test_cards_move_to_questions_and_missed_lines_become_signal_rows() -> None:
    result = _run(_migrate_and_read)
    ids, missed = result["ids"], result["missed"]

    assert not {"modality_context", "card_id"} & result["columns"]
    assert result["keys"] == result["before"]["keys"]  # every answer is filed under the same card
    assert result["keys"][ids["ghost"]] == "card-ghost" and result["drill_card"] == "card-drill"
    assert result["evaluations"] == result["before"]["evaluations"]

    assert set(missed) == {ids["recall"], ids["ghost"]}  # only answers that carried a count
    assert missed[ids["recall"]]["value_number"] == 2 and missed[ids["ghost"]]["value_number"] == 0
    row = missed[ids["recall"]]
    assert (row["status"], row["in_results"], row["score"]) == ("not_applicable", False, None)
    assert (row["role"], row["weight"]) == ("diagnostic", 0)


@pytest.mark.integration
def test_0026_archives_distinct_legacy_copies_for_each_submission() -> None:
    result = _run(lambda url: _migrate_and_read(url, legacy=True))
    ids = result["ids"]
    assert result["legacy_context"] == result["before"]["legacy_context"]
    assert set(result["legacy_context"]) == {ids["mcq"], ids["mcq_again"], ids["drill"]}
    assert result["legacy_context"][ids["mcq"]]["legacyCard"] is None
    assert result["legacy_context"][ids["mcq_again"]]["legacyCard"] == {"title": "Other card"}
    assert result["keys"] == result["before"]["keys"]


async def _stops(url: str, **seed) -> dict:
    await _seed(url, **seed)
    with pytest.raises(RuntimeError) as error:
        await _upgrade(url, "0026")
    conn = await asyncpg.connect(url)
    try:
        return {"message": str(error.value), "columns": await _columns(conn)}
    finally:
        await conn.close()


@pytest.mark.integration
def test_0026_stops_on_conflicting_cards() -> None:
    result = _run(lambda url: _stops(url, conflict=True))
    assert "answered from different cards" in result["message"]
    assert {"modality_context", "card_id"} <= result["columns"]  # nothing was dropped
