from __future__ import annotations

import asyncio
import json
from uuid import uuid4

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core.jev import JevResponse
from app.main import create_app
from app.models import SubmissionModality
from app.services import signal_registry_service
from app.services import jev_gateway
from app.services.evaluation import pipeline



class CapturingGateway:
    """Records every Jev call and answers each question plausibly."""

    def __init__(self) -> None:
        self.calls: list[tuple[dict, dict]] = []

    async def system_one(self, state, questions):
        self.calls.append((dict(state), dict(questions)))
        answers = {}
        for key, question in questions.items():
            if question["type"] == "choice":
                label = "1" if key == "correctness" else next(iter(question["criteria"]))
                answers[key] = {"type": "choice", "choice": label, "confidence": 0.9, "probabilities": {}}
            elif question["type"] == "score":
                answers[key] = {"type": "score", "score": 1.0, "confidence": 0.8}
            else:
                answers[key] = {"type": "noul", "noul": 0.75}
        return JevResponse(model="jev-itest", answers=answers, request_id="req-itest")


async def _snapshot() -> dict:
    conn = await asyncpg.connect(settings.database_url)
    try:
        return {
            # Every definition, correctness questions included (they are definition rows now).
            "definitions": await conn.fetchval("SELECT COALESCE(jsonb_agg(to_jsonb(s)), '[]') FROM signal_definition s"),
            "revision": await conn.fetchval("SELECT COALESCE(MAX(id), 0) FROM signal_definition_revision"),
        }
    finally:
        await conn.close()


async def _restore(snapshot: dict) -> None:
    conn = await asyncpg.connect(settings.database_url)
    try:
        async with conn.transaction():
            # Stored signals point at definitions, so rows are put back in place rather than
            # deleted and re-inserted; only definitions the test created are removed.
            columns = [
                row["column_name"] for row in await conn.fetch(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = 'signal_definition' "
                    "AND column_name NOT IN ('id', 'modality', 'key') ORDER BY ordinal_position"
                )
            ]
            await conn.execute(
                "INSERT INTO signal_definition SELECT * FROM jsonb_populate_recordset(NULL::signal_definition, $1::jsonb) "
                "ON CONFLICT (modality, key) DO UPDATE SET "
                + ", ".join(f"{column} = EXCLUDED.{column}" for column in columns),
                snapshot["definitions"],
            )
            created = (
                "SELECT d.id FROM signal_definition d WHERE NOT EXISTS ("
                "SELECT 1 FROM jsonb_to_recordset($1::jsonb) AS k(modality text, key text) "
                "WHERE k.modality = d.modality AND k.key = d.key)"
            )
            await conn.execute(f"DELETE FROM submission_signal WHERE signal_definition_id IN ({created})", snapshot["definitions"])
            await conn.execute(f"DELETE FROM signal_definition WHERE id IN ({created})", snapshot["definitions"])
            await conn.execute("DELETE FROM signal_definition_revision WHERE id > $1", snapshot["revision"])
            # Versions the test made (each definition is back at its snapshot version).
            await conn.execute(
                "DELETE FROM signal_definition_version v USING signal_definition d WHERE d.id = v.definition_id AND v.version > d.version"
            )
    finally:
        await conn.close()


async def _seed_problem(problem_id: str) -> None:
    conn = await asyncpg.connect(settings.database_url)
    try:
        await conn.execute(
            """
            INSERT INTO mcq_question (id, question_text, choices, correct_choice_id, fingerprint)
            VALUES ($1, 'Which heap keeps the kth largest at the root?', '[{"id": "A", "text": "Min-heap of size k"}, {"id": "B", "text": "Max-heap of size k"}, {"id": "C", "text": "Min-heap of all n"}, {"id": "D", "text": "A sorted list"}]'::jsonb, 'A', $1)
            """,
            problem_id,
        )
    finally:
        await conn.close()


async def _cleanup_problem(problem_id: str) -> None:
    conn = await asyncpg.connect(settings.database_url)
    try:
        await conn.execute("DELETE FROM submission WHERE mcq_question_id = $1", problem_id)
        await conn.execute("DELETE FROM mcq_question WHERE id = $1", problem_id)
    finally:
        await conn.close()


@pytest.fixture
def admin(monkeypatch):
    """A TestClient with a capturing Jev gateway, and signal tables restored afterwards."""
    try:
        snapshot = asyncio.run(_snapshot())
    except (OSError, asyncpg.PostgresError) as exc:  # pragma: no cover - environment-dependent integration guard
        pytest.skip(f"Postgres not available for integration test: {exc}")
    gateway = CapturingGateway()
    monkeypatch.setattr(jev_gateway, "default_jev_gateway", lambda: gateway)
    monkeypatch.setattr(pipeline, 'jev_gateway_factory', lambda: gateway)
    problem_id = f"mcq-itest-admin-{uuid4().hex[:12]}"
    with TestClient(create_app()) as client:
        asyncio.run(_seed_problem(problem_id))
        try:
            yield client, gateway, problem_id
        finally:
            asyncio.run(_cleanup_problem(problem_id))
            asyncio.run(_restore(snapshot))


def _signals(client: TestClient) -> dict:
    response = client.get("/api/admin/signals/mcq")
    assert response.status_code == 200, response.text
    return response.json()


def _signal(body: dict, key: str) -> dict:
    return next(signal for signal in body["signals"] if signal["key"] == key)


def _submit(client: TestClient, problem_id: str, tag: str, choice: str = "B"):
    response = client.post(
        "/api/attempts",
        json={
            "cardId": problem_id,
            "generatedCardId": problem_id,
            "multipleChoiceProblemId": problem_id,
            "selectedChoiceId": choice,
            "questionType": "skill-map-mcq:card:random",
            "categoryTags": ["skill-map", "skill-map-mcq", tag],
            "mode": "main-recall",
            "modality": "mcq",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.integration
def test_listing_shows_seeded_signals_directive_and_jev_payloads(admin) -> None:
    client, _gateway, _problem_id = admin

    body = _signals(client)

    assert body["directive"]["labels"] == ["1", "0"]
    assert {"conceptRecognition", "nearMiss", "distractorMisconception", "completionTime"} <= {
        signal["key"] for signal in body["signals"]
    }
    concept = _signal(body, "conceptRecognition")
    assert concept["jevQuestion"]["type"] == "noul"
    assert 0 < concept["effectiveShare"] < 1
    assert _signal(body, "completionTime")["jevQuestion"] is None
    assert any(algorithm["slug"] == "heap" for algorithm in body["algorithms"])
    implementations = {implementation["name"] for implementation in body["implementations"]}
    assert {"completionTime", "codeCompletionTime", "syntaxValid", "structuralMatch", "blankAccuracy"} <= implementations


@pytest.mark.integration
def test_writes_validate_every_field(admin) -> None:
    client, _gateway, _problem_id = admin

    invalid = client.post(
        "/api/admin/signals/mcq",
        json={"key": "Bad Key", "label": "", "primitive": "score", "criteria": ["one"], "appliesWhen": "never"},
    )
    assert invalid.status_code == 422
    assert {"key", "label", "instructions", "criteria", "appliesWhen"} <= set(invalid.json()["detail"]["errors"])


@pytest.mark.integration
def test_edits_apply_to_the_very_next_jev_payload(admin) -> None:
    client, gateway, problem_id = admin
    body = _signals(client)
    concept = _signal(body, "conceptRecognition")
    near_miss = _signal(body, "nearMiss")

    reworded = {**concept, "instructions": "ITEST: did they recognize the invariant?"}
    assert client.put(f"/api/admin/signals/mcq/{concept['key']}", json=reworded).status_code == 200
    archived = client.post(
        f"/api/admin/signals/mcq/{near_miss['key']}/archive", json={"version": near_miss["version"]}
    )
    assert archived.status_code == 200 and archived.json()["status"] == "archived"
    created = client.post(
        "/api/admin/signals/mcq",
        json={
            "key": "itestHeapInvariant",
            "label": "Heap invariant",
            "scope": "heap",
            "primitive": "choice",
            "instructions": "Which heap invariant does submittedAnswer apply?",
            "criteria": {"min_heap_k": "Min-heap of size k", "other": None},
            "scoreMap": {"min_heap_k": 100, "other": 0},
            "weight": 0.2,
        },
    )
    assert created.status_code == 201, created.text
    directive = body["directive"]
    assert client.put(
        "/api/admin/signals/mcq/directive",
        json={**directive, "instructions": "ITEST: is submittedAnswer correctAnswer?"},
    ).status_code == 200

    heap_result = _submit(client, problem_id, "heap-priority-queue")
    _state, heap_questions = gateway.calls[-1]
    window_result = _submit(client, problem_id, "sliding-window")
    _state, window_questions = gateway.calls[-1]

    assert heap_questions["conceptRecognition"]["instructions"] == "ITEST: did they recognize the invariant?"
    assert heap_questions["correctness"]["instructions"] == "ITEST: is submittedAnswer correctAnswer?"
    assert "nearMiss" not in heap_questions
    assert "itestHeapInvariant" in heap_questions
    assert "itestHeapInvariant" not in window_questions
    assert heap_result["evaluation"]["signalSpec"]["algorithm"] == "heap"
    assert heap_result["evaluation"]["signalSpec"]["hash"] != window_result["evaluation"]["signalSpec"]["hash"]
    assert heap_result["evaluation"]["signalResults"]["itestHeapInvariant"]["score"] == 100.0
    assert list(heap_questions["itestHeapInvariant"]["criteria"]) == ["min_heap_k", "other"]


@pytest.mark.integration
def test_stale_versions_conflict_and_every_change_is_recorded(admin) -> None:
    client, _gateway, _problem_id = admin
    concept = _signal(_signals(client), "conceptRecognition")

    first = client.put("/api/admin/signals/mcq/conceptRecognition", json={**concept, "weight": 0.3})
    stale = client.put("/api/admin/signals/mcq/conceptRecognition", json={**concept, "weight": 0.4})
    archived = client.post(
        "/api/admin/signals/mcq/conceptRecognition/archive", json={"version": first.json()["version"]}
    )
    restored = client.post(
        "/api/admin/signals/mcq/conceptRecognition/restore", json={"version": archived.json()["version"]}
    )
    duplicate = client.post("/api/admin/signals/mcq", json={**concept, "version": None})
    revisions = client.get("/api/admin/signals/mcq/revisions/conceptRecognition").json()

    assert first.status_code == 200 and first.json()["version"] == concept["version"] + 1
    assert stale.status_code == 409
    # Archive and restore are logged but change no content, so the version stays.
    assert archived.json()["version"] == restored.json()["version"] == first.json()["version"]
    assert restored.status_code == 200 and restored.json()["status"] == "active"
    assert duplicate.status_code == 409
    assert [revision["action"] for revision in revisions[:3]] == ["restore", "archive", "update"]
    assert revisions[2]["before"]["weight"] == concept["weight"]
    assert revisions[2]["after"]["weight"] == 0.3


@pytest.mark.integration
def test_versions_count_content_changes_and_restore_as_a_new_version(admin) -> None:
    client, _gateway, _problem_id = admin
    concept = _signal(_signals(client), "conceptRecognition")
    start = concept["version"]

    unchanged = client.put("/api/admin/signals/mcq/conceptRecognition", json=concept)
    edited = client.put("/api/admin/signals/mcq/conceptRecognition", json={**concept, "weight": 0.31, "label": "Edited"})
    archived = client.post("/api/admin/signals/mcq/conceptRecognition/archive", json={"version": edited.json()["version"]})
    versions = client.get("/api/admin/signals/mcq/conceptRecognition/versions").json()
    stale = client.post(f"/api/admin/signals/mcq/conceptRecognition/versions/{start}/restore", json={"version": start})
    restored = client.post(
        f"/api/admin/signals/mcq/conceptRecognition/versions/{start}/restore", json={"version": edited.json()["version"]}
    )
    again = client.post(
        f"/api/admin/signals/mcq/conceptRecognition/versions/{start}/restore", json={"version": start + 2}
    )
    missing = client.post("/api/admin/signals/mcq/conceptRecognition/versions/99/restore", json={"version": start + 2})
    after = _signal(_signals(client), "conceptRecognition")
    history = client.get("/api/admin/signals/mcq/conceptRecognition/versions").json()
    revisions = client.get("/api/admin/signals/mcq/revisions/conceptRecognition").json()

    assert unchanged.json()["version"] == start  # a save that changes nothing makes no version
    assert edited.json()["version"] == start + 1 and archived.json()["version"] == start + 1
    assert [version["version"] for version in versions][:2] == [start + 1, start]
    assert versions[0]["content"]["label"] == "Edited" and versions[0]["action"] == "update"
    assert stale.status_code == 409
    assert restored.status_code == 200 and restored.json() == {"version": start + 2, "restoredFrom": start}
    assert again.json() == {"version": start + 2, "restoredFrom": start}  # already current: no new version
    assert missing.status_code == 404
    # The old content is back as the newest version; the status (archived) is kept.
    assert (after["version"], after["label"], after["weight"], after["status"]) == (start + 2, concept["label"], concept["weight"], "archived")
    assert (history[0]["action"], history[0]["restoredFrom"]) == ("revert", start)
    assert revisions[0]["action"] == "revert" and revisions[0]["after"]["restoredFrom"] == start


@pytest.mark.integration
def test_the_correctness_question_has_versions_too(admin) -> None:
    client, _gateway, _problem_id = admin
    directive = _signals(client)["directive"]
    body = {
        "instructions": directive["instructions"], "criteria": directive["criteria"],
        "correctnessWeight": directive["correctnessWeight"], "correctnessSource": directive["correctnessSource"],
    }
    same = client.put("/api/admin/signals/mcq/directive", json={**body, "version": directive["version"]})
    edited = client.put("/api/admin/signals/mcq/directive", json={**body, "instructions": "Edited?", "version": directive["version"]})
    restored = client.post(
        f"/api/admin/signals/mcq/directive/versions/{directive['version']}/restore", json={"version": edited.json()["version"]}
    )
    versions = client.get("/api/admin/signals/mcq/directive/versions").json()

    assert same.json()["version"] == directive["version"]
    assert edited.json()["version"] == directive["version"] + 1
    assert restored.json()["version"] == directive["version"] + 2
    assert _signals(client)["directive"]["instructions"] == directive["instructions"]
    assert [version["action"] for version in versions[:2]] == ["revert", "update"]


@pytest.mark.integration
def test_seeding_never_overwrites_edits(admin) -> None:
    client, _gateway, _problem_id = admin
    concept = _signal(_signals(client), "conceptRecognition")
    client.put("/api/admin/signals/mcq/conceptRecognition", json={**concept, "label": "Edited label"})

    inserted = client.portal.call(signal_registry_service.seed_signal_definitions)

    assert inserted == 0
    assert _signal(_signals(client), "conceptRecognition")["label"] == "Edited label"


@pytest.mark.integration
def test_try_runs_a_draft_against_a_stored_question_without_saving(admin) -> None:
    client, gateway, problem_id = admin
    draft = {
        "label": "Draft",
        "primitive": "score",
        "instructions": "How close is submittedAnswer?",
        "criteria": ["far", "close", "same idea"],
        "appliesWhen": "incorrect",
        "needsCorrectness": True,
    }

    response = client.post(
        "/api/admin/signals/mcq/try",
        json={"draft": draft, "sampleId": problem_id, "answer": "B"},
    )
    samples = client.get("/api/admin/signals/mcq/samples").json()

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answeredCorrectly"] is False
    assert body["applies"] is True
    assert body["state"]["answeredCorrectly"] == 0
    assert body["result"]["score"] == 50.0
    state, questions = gateway.calls[-1]
    assert list(questions) == ["draftSignal"]
    assert state["submittedAnswer"]["id"] == "B"
    assert "draftSignal" not in {signal["key"] for signal in _signals(client)["signals"]}
    assert any(sample["id"] == problem_id for sample in samples)
    assert json.dumps(samples)  # serializable for the picker


@pytest.mark.integration
def test_descriptions_are_for_admins_only(admin) -> None:
    client, gateway, problem_id = admin
    concept = _signal(_signals(client), "conceptRecognition")
    assert concept["description"]  # seeded signals come with a description

    before = _submit(client, problem_id, "sliding-window")["evaluation"]["signalSpec"]["hash"]
    updated = client.put(
        "/api/admin/signals/mcq/conceptRecognition",
        json={**concept, "description": "ITEST: admin-only note"},
    )
    after_result = _submit(client, problem_id, "sliding-window")
    _state, questions = gateway.calls[-1]

    assert updated.status_code == 200 and updated.json()["description"] == "ITEST: admin-only note"
    assert "ITEST" not in json.dumps(questions)
    assert after_result["evaluation"]["signalSpec"]["hash"] == before
    too_long = client.put(
        "/api/admin/signals/mcq/conceptRecognition",
        json={**updated.json(), "description": "x" * 2001},
    )
    assert too_long.status_code == 422 and "description" in too_long.json()["detail"]["errors"]
