from __future__ import annotations

import asyncio
import json

from fastapi import WebSocketDisconnect

from app.services import live_coach_service as service


class FakeBrowser:
    def __init__(self) -> None:
        self.incoming: asyncio.Queue[str | None] = asyncio.Queue()
        self.sent: list[dict] = []
        self.closed_code: int | None = None

    async def accept(self) -> None:
        pass

    async def receive_text(self) -> str:
        message = await self.incoming.get()
        if message is None:
            raise WebSocketDisconnect()
        return message

    async def send_json(self, message: dict) -> None:
        self.sent.append(message)

    async def close(self, code: int = 1000) -> None:
        self.closed_code = code


class FakeModel:
    def __init__(self) -> None:
        self.incoming: asyncio.Queue[str] = asyncio.Queue()
        self.sent: list[dict] = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))

    async def recv(self) -> str:
        return await self.incoming.get()

    async def close(self) -> None:
        pass


async def wait_for(condition) -> None:
    for _ in range(100):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Timed out waiting for WebSocket event")


def observation(sequence: int, code: str) -> str:
    return json.dumps({
        "sequence": sequence,
        "cardId": "bfs",
        "cardTitle": "BFS",
        "prompt": "Write a breadth first search.",
        "referenceAnswer": "def bfs(): ...",
        "code": code,
        "language": "python",
        "phase": "typing",
        "feedback": {"primaryFocus": "visited set"},
        "recentAttempts": [{"exact": False}],
    })


def test_live_coach_steers_to_newest_observation(monkeypatch) -> None:
    async def run() -> None:
        browser = FakeBrowser()
        model = FakeModel()

        async def connect(*_args, **_kwargs):
            return model

        monkeypatch.setattr(service.settings, "coach_llm_provider", "openai")
        monkeypatch.setattr(service.settings, "coach_gemma_api_key", "")
        monkeypatch.setattr(service.settings, "coach_openai_api_key", "test-key")
        monkeypatch.setattr(service.websockets, "connect", connect)
        task = asyncio.create_task(service.live_coach(browser))
        try:
            await browser.incoming.put(observation(1, "visited = {}"))
            await wait_for(lambda: len(model.sent) == 1)
            assert model.sent[0]["type"] == "response.create"
            assert model.sent[0]["store"] is False
            assert model.sent[0]["model"] == service.settings.coach_live_model

            await model.incoming.put(json.dumps({"type": "response.created", "response": {"id": "resp_1"}}))
            await browser.incoming.put(observation(2, "visited = set()"))
            await wait_for(lambda: len(model.sent) == 2)
            assert model.sent[1]["type"] == "response.steer"
            assert model.sent[1]["previous_response_id"] == "resp_1"
            assert "visited = set()" in model.sent[1]["input"]

            await model.incoming.put(json.dumps({"type": "response.output_text.delta", "delta": "Stale hint"}))
            await model.incoming.put(json.dumps({"type": "response.incomplete", "response": {"id": "resp_1"}}))
            await model.incoming.put(json.dumps({"type": "response.created", "response": {"id": "resp_2"}}))
            await model.incoming.put(json.dumps({"type": "response.output_text.delta", "delta": "Good self-correction. Decide when to mark a node visited."}))
            await model.incoming.put(json.dumps({"type": "response.completed", "response": {"id": "resp_2"}}))
            await wait_for(lambda: len(browser.sent) == 1)
            assert browser.sent == [{"type": "feedback", "sequence": 2,
                                     "message": "Good self-correction. Decide when to mark a node visited."}]
        finally:
            await browser.incoming.put(None)
            await task

    asyncio.run(run())


def test_live_coach_reports_missing_key(monkeypatch) -> None:
    async def run() -> None:
        browser = FakeBrowser()
        monkeypatch.setattr(service.settings, "coach_openai_api_key", "")
        monkeypatch.setattr(service.settings, "coach_gemma_api_key", "")
        await service.live_coach(browser)
        assert browser.sent == [{"type": "error", "message": "Configure a Gemini or OpenAI API key for live coaching."}]

    asyncio.run(run())


def test_live_coach_gemini_supersedes_stale_observation_and_keeps_history(monkeypatch) -> None:
    async def run() -> None:
        browser = FakeBrowser()
        seen_turns: list[list[dict[str, str]]] = []
        first_started = asyncio.Event()
        release_first = asyncio.Event()
        loop = asyncio.get_running_loop()

        def fake_chat(_instructions, turns, **_kwargs):
            seen_turns.append(list(turns))
            if len(seen_turns) == 1:
                loop.call_soon_threadsafe(first_started.set)
                future = asyncio.run_coroutine_threadsafe(release_first.wait(), loop)
                future.result(timeout=5)
                return "Stale hint"
            return "Mark nodes visited when enqueuing." if len(seen_turns) == 2 else "Now loop while queue is nonempty."

        monkeypatch.setattr(service.settings, "coach_llm_provider", "gemma")
        monkeypatch.setattr(service.settings, "coach_gemma_api_key", "gk")
        monkeypatch.setattr(service.settings, "coach_openai_api_key", "")
        monkeypatch.setattr(service, "complete_gemini_chat", fake_chat)

        task = asyncio.create_task(service.live_coach(browser))
        try:
            await browser.incoming.put(observation(1, "visited = {}"))
            await first_started.wait()
            await browser.incoming.put(observation(2, "visited = set()"))
            await wait_for(lambda: browser.incoming.empty())
            release_first.set()

            await wait_for(lambda: len(browser.sent) == 1)
            assert browser.sent == [{"type": "feedback", "sequence": 2, "message": "Mark nodes visited when enqueuing."}]

            await browser.incoming.put(observation(3, "visited = set([start])\nqueue = deque([start])"))
            await wait_for(lambda: sum(m.get("type") == "feedback" for m in browser.sent) == 2)
            feedbacks = [m for m in browser.sent if m.get("type") == "feedback"]
            assert feedbacks[1] == {"type": "feedback", "sequence": 3, "message": "Now loop while queue is nonempty."}
            assert [turn["role"] for turn in seen_turns[2]] == ["user", "model", "user"]
            assert seen_turns[2][1]["text"] == "Mark nodes visited when enqueuing."
        finally:
            await browser.incoming.put(None)
            await task

    asyncio.run(run())


def test_live_coach_gemini_model_error_closes_session(monkeypatch) -> None:
    async def run() -> None:
        browser = FakeBrowser()

        def fail_chat(*_args, **_kwargs):
            raise RuntimeError("boom")

        monkeypatch.setattr(service.settings, "coach_llm_provider", "gemma")
        monkeypatch.setattr(service.settings, "coach_gemma_api_key", "gk")
        monkeypatch.setattr(service.settings, "coach_openai_api_key", "")
        monkeypatch.setattr(service, "complete_gemini_chat", fail_chat)

        task = asyncio.create_task(service.live_coach(browser))
        await browser.incoming.put(observation(1, "visited = set()"))
        await task
        assert browser.sent == [{"type": "error", "message": "The live coach hit a model error. Reconnecting…"}]
        assert browser.closed_code == 1011

    asyncio.run(run())


def test_live_coach_persists_session_emits_stuck_on_idle_and_records_pivot(monkeypatch) -> None:
    async def run() -> None:
        browser = FakeBrowser()
        events: list[dict] = []
        summaries: list[dict] = []

        async def fake_create_session(**_kwargs) -> int:
            return 77

        async def fake_append_event(**kwargs) -> None:
            events.append(kwargs)

        async def fake_update_summary(**kwargs) -> None:
            summaries.append(kwargs)

        monkeypatch.setattr(service.settings, "coach_llm_provider", "gemma")
        monkeypatch.setattr(service.settings, "coach_gemma_api_key", "gk")
        monkeypatch.setattr(service.settings, "coach_openai_api_key", "")
        monkeypatch.setattr(service, "complete_gemini_chat", lambda *_a, **_kw: "Return whether node equals remaining target.")
        monkeypatch.setattr(service.live_coach_session_repository, "create_session", fake_create_session)
        monkeypatch.setattr(service.live_coach_session_repository, "append_signal", fake_append_event)
        monkeypatch.setattr(service.live_coach_session_repository, "update_session_summary", fake_update_summary)

        ref = "def path_sum(root, target):\n    if not root:\n        return False\n    return root.val == target\n"
        partial = "def path_sum(root, target):\n    if not root:\n        return False\n"
        obs = json.dumps({
            "sequence": 1,
            "cardId": "path-sum",
            "cardTitle": "Path Sum",
            "prompt": "Check root to leaf sum.",
            "referenceAnswer": ref,
            "code": partial,
            "language": "python",
            "phase": "typing",
            "tags": ["trees"],
        })

        task = asyncio.create_task(service.live_coach(browser))
        try:
            await browser.incoming.put(obs)
            await wait_for(lambda: any(msg.get("type") == "feedback" for msg in browser.sent))
            assert {"type": "session", "sessionId": 77} in browser.sent

            await browser.incoming.put(json.dumps({"type": "idle", "sequence": 1, "idleMs": 20000}))
            await wait_for(lambda: any(msg.get("type") == "stuck" for msg in browser.sent))
            stuck_msg = next(msg for msg in browser.sent if msg.get("type") == "stuck")
            assert stuck_msg["frontierLine"] == 4
            assert stuck_msg["reason"] == "idle_after_hint"

            await browser.incoming.put(json.dumps({"type": "pivot", "target": "ghost", "frontierLine": 4}))
            await wait_for(lambda: any(ev["kind"] == "pivot" for ev in events))
        finally:
            await browser.incoming.put(None)
            await task

        assert any(ev["kind"] == "observation" for ev in events)
        assert any(ev["kind"] == "coach_reply" for ev in events)
        assert any(ev["kind"] == "stuck" for ev in events)
        assert any(ev["kind"] == "pivot" and ev["metadata"]["target"] == "ghost" for ev in events)
        assert summaries[-1]["outcome"] == "pivoted"
        assert summaries[-1]["pivot_target"] == "ghost"
        assert summaries[-1]["stuck_line_number"] == 4

    asyncio.run(run())


def test_model_error_closes_session_even_with_pending_edit(monkeypatch) -> None:
    async def run() -> None:
        browser = FakeBrowser()
        model = FakeModel()

        async def connect(*_args, **_kwargs):
            return model

        monkeypatch.setattr(service.settings, "coach_llm_provider", "openai")
        monkeypatch.setattr(service.settings, "coach_gemma_api_key", "")
        monkeypatch.setattr(service.settings, "coach_openai_api_key", "test-key")
        monkeypatch.setattr(service.websockets, "connect", connect)
        task = asyncio.create_task(service.live_coach(browser))
        await browser.incoming.put(observation(1, "visited = {}"))
        await wait_for(lambda: len(model.sent) == 1)
        await model.incoming.put(json.dumps({"type": "response.created", "response": {"id": "resp_1"}}))
        await browser.incoming.put(observation(2, "visited = set()"))
        await wait_for(lambda: len(model.sent) == 2)
        await browser.incoming.put(observation(3, "visited = set()\nqueue = [start]"))
        await wait_for(lambda: browser.incoming.empty())
        await model.incoming.put(json.dumps({"type": "error", "error": {"code": "internal_error"}}))
        await task

        assert browser.sent == [{"type": "error", "message": "The live coach hit a model error. Reconnecting…"}]
        assert browser.closed_code == 1011
        assert len(model.sent) == 2

    asyncio.run(run())
