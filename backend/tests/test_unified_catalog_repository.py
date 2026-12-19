from __future__ import annotations

import asyncio
import json

from app.repositories import unified_catalog_repository as repository
from app.services import catalog_service


class FakeTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False


class FakeConnection:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.fetch_calls: list[tuple[str, tuple[object, ...]]] = []
        self.execute_calls: list[tuple[str, tuple[object, ...]]] = []
        self.executemany_calls: list[tuple[str, list[tuple[object, ...]]]] = []

    async def fetch(self, query, *args):
        self.fetch_calls.append((query, args))
        return self.rows

    async def execute(self, query, *args):
        self.execute_calls.append((query, args))
        return "OK"

    async def executemany(self, query, rows):
        self.executemany_calls.append((query, list(rows)))

    def transaction(self):
        return FakeTransaction()


class FakeConnectionContext:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *_args):
        return False


def test_fetch_static_playlist_drills_uses_problem_order_projection(monkeypatch):
    connection = FakeConnection([{"id": "p-1", "title": "One"}])
    monkeypatch.setattr(repository, "acquire_connection", lambda: FakeConnectionContext(connection))

    rows = asyncio.run(repository.fetch_static_playlist_drills("google", "mastery"))

    assert rows == [{"id": "p-1", "title": "One"}]
    assert connection.fetch_calls[0][1] == ("google", "mastery")
    assert "playlist_problem_order" in connection.fetch_calls[0][0]
    assert "practice_item" not in connection.fetch_calls[0][0]


def test_delete_static_playlist_aliases_only_removes_static_alias_rows(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(repository, "acquire_connection", lambda: FakeConnectionContext(connection))

    asyncio.run(repository.delete_static_playlist_aliases(["google-skeletons"]))

    assert len(connection.execute_calls) == 1
    query, args = connection.execute_calls[0]
    assert "DELETE FROM playlist" in query
    assert "static_deck = TRUE" in query
    assert args == (["google-skeletons"],)


def test_upsert_generated_recall_question_writes_catalog_row(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(repository, "acquire_connection", lambda: FakeConnectionContext(connection))

    asyncio.run(repository.upsert_generated_recall_question(
        card_id="generated-1",
        question_type="skill-map",
        title="Generated",
        difficulty="Med.",
        prompt="Recall this",
        solution="def solution(): pass",
        missing="# missing",
        hint="Think in states",
        tags=["skill-map", "sliding-window"],
        generation_context_json=json.dumps({"llmUsed": True}),
    ))

    assert len(connection.execute_calls) == 1
    query, args = connection.execute_calls[0]
    assert "INSERT INTO recall_question" in query
    assert "generated_skill_map_cards" not in query
    assert "question" in query and "target" in query
    assert args[0] == "generated-1"


def test_catalog_service_groups_problem_backed_playlist_rows(monkeypatch):
    async def _rows():
        return [
            {
                "slug": "google",
                "title": "Google",
                "description": "Deck",
                "show_on_skill_map": True,
                "static_deck": True,
                "item_title": "1. Two Sum",
                "item_metadata": json.dumps({
                    "coreShape": "Arrays / Hash Maps",
                    "methods": ["pair lookup"],
                }),
            }
        ]

    monkeypatch.setattr(catalog_service, "fetch_playlist_catalog_rows", _rows)
    payload = asyncio.run(catalog_service.get_playlist_catalog())

    assert payload["playlists"][0]["slug"] == "google"
    assert payload["playlists"][0]["questions"] == [{
        "title": "1. Two Sum",
        "coreShape": "Arrays / Hash Maps",
        "methods": ["pair lookup"],
    }]


def test_seed_static_playlist_batches_problems_and_orderings(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr(repository, "acquire_connection", lambda: FakeConnectionContext(connection))
    items = [
        {
            "id": item_id, "title": item_id.title(), "difficulty": "Easy", "prompt": "p",
            "solution": "s", "missing": "m", "hint": "h", "tags": ["t"], "family": "two-pointers",
            "tier": "tier-1", "playlistMetadata": {"tier": "tier-1"},
            "metadata": {"plainEnglishPromptDetail": {"leetcodeExamples": ["1. Two Sum"]}},
        }
        for item_id in ("a", "b")
    ]

    asyncio.run(repository.seed_static_playlist(
        slug="google", title="Google", description="d", show_on_skill_map=True,
        items=items, orderings={"curated": ["a", "b"], "reverse": ["b", "a"]},
    ))

    assert len(connection.execute_calls) == 2  # playlist upsert + clear its order rows
    (problem_sql, problem_rows), (order_sql, order_rows) = connection.executemany_calls
    assert "INSERT INTO recall_question" in problem_sql
    assert [row[0] for row in problem_rows] == ["a", "b"]
    assert json.loads(problem_rows[0][5])["generationContext"]["templatePrompts"] == {}
    assert "INSERT INTO playlist_problem_order" in order_sql
    assert [(row[1], row[2], row[3]) for row in order_rows] == [
        ("curated", "a", 0), ("curated", "b", 1), ("reverse", "b", 0), ("reverse", "a", 1),
    ]
    assert json.loads(order_rows[0][4]) == {"tier": "tier-1"}
    assert "tier, family" not in order_sql
