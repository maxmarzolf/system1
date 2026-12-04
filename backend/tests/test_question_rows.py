"""How a submission's tags split between its question and itself, and how questions are identified."""

from __future__ import annotations

import pytest

from app.contracts.question_rows import (
    CodeQuestion,
    card_tags,
    code_question,
    context_tags,
    question_tags,
    target_kind,
)
from app.contracts.submission import SubmissionRecord
from app.repositories import question_repository

CARD = {"id": "core-algorithm-x", "title": "X", "prompt": "Recall X.", "tags": ["skill-map", "core-algorithm", "heap"]}


def test_the_cards_tags_are_the_questions_when_filed_first() -> None:
    filed = [*CARD["tags"], "template-algorithm", "target-algorithm"]
    own = question_tags(filed, card_tags(CARD))
    assert own == CARD["tags"]
    assert context_tags(filed, own) == ["template-algorithm", "target-algorithm"]
    assert own + context_tags(filed, own) == filed


def test_otherwise_the_question_takes_the_tags_before_the_first_context_tag() -> None:
    filed = ["skill-map", "graphs", "bfs", "template-full", "mode-flow"]
    own = question_tags(filed, ["skill-map", "dfs-bfs"])
    assert own == ["skill-map", "graphs", "bfs"]
    assert own + context_tags(filed, own) == filed
    assert question_tags(["skill-map"], []) == ["skill-map"]
    assert question_tags(["mode-flow"], []) == []


def test_context_tags_remove_each_question_tag_once_when_they_are_not_first() -> None:
    assert context_tags(["mode-flow", "heap", "skill-map", "heap"], ["skill-map", "heap"]) == ["mode-flow", "heap"]
    assert context_tags(["a", "b"], []) == ["a", "b"]


def test_target_kind_comes_from_the_template_tag() -> None:
    assert target_kind(["skill-map", "template-pseudo", "template-full"]) == "pseudo"
    assert target_kind(["skill-map", "template-"]) is None
    assert target_kind([]) is None


def test_card_tags_ignore_cards_without_a_tag_list() -> None:
    assert card_tags(None) == [] and card_tags({"tags": "heap"}) == [] and card_tags({"tags": ["a", 1]}) == ["a", "1"]


def test_a_code_question_is_what_the_screen_showed() -> None:
    question = code_question(
        target="def x(): ...", category_tags=[*CARD["tags"], "template-full"], card=CARD, prompt="", title="ignored",
        problem_slug="x",
    )
    assert (question.title, question.prompt, question.tags, question.target_kind) == ("X", "Recall X.", tuple(CARD["tags"]), "full")
    assert question.card == CARD and question.card is not CARD  # a copy

    without_card = code_question(target="t", category_tags=["skill-map"], card=None, prompt="Asked.", title="Typed")
    assert (without_card.title, without_card.prompt, without_card.card, without_card.tags) == ("Typed", "Asked.", None, ("skill-map",))


def test_the_content_hash_names_a_question_by_everything_shown() -> None:
    question = CodeQuestion(target="t", problem_slug="x", title="X", prompt="p", tags=("a",), target_kind="full", card=CARD)
    same = CodeQuestion(target="t", problem_slug="x", title="X", prompt="p", tags=("a",), target_kind="full", card=dict(CARD))
    assert question.content_hash() == same.content_hash() and len(question.content_hash()) == 64
    assert question.content_hash() != CodeQuestion(target="t2", problem_slug="x", title="X", prompt="p", tags=("a",),
                                                   target_kind="full", card=CARD).content_hash()
    assert question.content_hash() != CodeQuestion(target="t", problem_slug="x", title="X", prompt="p", tags=("a",),
                                                   target_kind="full", card={**CARD, "hint": "h"}).content_hash()


# ── question_repository.link_question: what each modality must carry ──

class _NoConnection:
    async def fetchval(self, *_args):  # pragma: no cover - every case below fails before a query
        raise AssertionError("no query expected")


@pytest.mark.asyncio
@pytest.mark.parametrize(("modality", "message"), [
    ("essay", "Unknown modality"),
    ("total-recall", "needs the question it answered"),
    ("microdrill", "needs its exercise"),
    ("mcq", "needs its stored question"),
])
async def test_a_submission_without_its_question_is_refused(modality: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        await question_repository.link_question(
            _NoConnection(), modality=modality, category_tags=[], record=SubmissionRecord(user_answer="a"),
        )
    with pytest.raises(ValueError):
        await question_repository.code_question_id(_NoConnection(), "mcq", CodeQuestion(target="t"))
