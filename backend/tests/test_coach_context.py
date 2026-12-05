"""The coach's history summaries count each answer toward its question's algorithm."""

from __future__ import annotations

from types import SimpleNamespace

from app.domain.coach_context import summarize_attempt_history, summarize_skill_map_progress


def _answer(algorithm: str | None, successful: bool, question: str = "q") -> dict:
    return {"algorithmSlug": algorithm, "successful": successful, "question": question, "signals": {}}


def test_the_weakest_algorithm_is_the_one_answered_worst() -> None:
    history = [_answer("heap", False), _answer("heap", True), _answer("graphs", True), _answer(None, False)]
    summary = summarize_attempt_history(history)
    assert summary["attemptCount"] == 4
    assert summary["weakestAlgorithm"] == "heap"
    assert summarize_attempt_history([])["weakestAlgorithm"] == ""


def test_skill_map_progress_matches_patterns_by_algorithm_aliases_included() -> None:
    skill_map = [SimpleNamespace(algorithm="Heap / Priority Queue"), SimpleNamespace(algorithm="Graphs"), SimpleNamespace(algorithm="")]
    history = [
        _answer("heap", False, "Which heap?"),
        _answer("heap", True),
        _answer("graphs", True),
        _answer("trees", False),
    ]
    progress = summarize_skill_map_progress(skill_map, history)
    # The pattern keeps its own slug; "heap-priority-queue" names the heap algorithm.
    heap = progress["patterns"]["heap-priority-queue"]
    assert (heap["attemptCount"], heap["successRate"], heap["latestQuestion"]) == (2, 50.0, "Which heap?")
    assert progress["patterns"]["graphs"]["attemptCount"] == 1
    assert progress["overall"]["attemptCount"] == 4
    assert progress["overall"]["weakPatterns"] == ["heap-priority-queue"]
