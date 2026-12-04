"""How questions are identified, and what each modality's submission must carry."""

from __future__ import annotations

import pytest

from app.contracts.question_rows import CodeQuestion, code_question, target_kind
from app.contracts.submission import SubmissionRecord
from app.repositories import question_repository

CARD = {"id": "core-algorithm-x", "title": "X", "prompt": "Recall X.", "tags": ["skill-map", "core-algorithm", "heap"]}


def test_target_kind_comes_from_the_template_tag() -> None:
    assert target_kind(["skill-map", "template-pseudo", "template-full"]) == "pseudo"
    assert target_kind(["skill-map", "template-"]) is None
    assert target_kind([]) is None


def test_a_code_question_is_what_the_screen_showed() -> None:
    question = code_question(
        target="def x(): ...", card=CARD, prompt="", title="ignored", problem_slug="x", algorithm_slug="heap",
        target_kind="full",
    )
    assert (question.title, question.prompt, question.algorithm_slug, question.target_kind) == ("X", "Recall X.", "heap", "full")
    assert question.card == CARD and question.card is not CARD  # a copy

    without_card = code_question(target="t", card=None, prompt="Asked.", title="Typed", algorithm_slug="")
    assert (without_card.title, without_card.prompt, without_card.card, without_card.algorithm_slug) == ("Typed", "Asked.", None, None)


def test_the_content_hash_names_a_question_by_everything_shown() -> None:
    def make(**changes):
        fields = {"target": "t", "problem_slug": "x", "algorithm_slug": "heap", "title": "X", "prompt": "p",
                  "target_kind": "full", "card": CARD, **changes}
        return CodeQuestion(**fields)

    question = make()
    assert question.content_hash() == make(card=dict(CARD)).content_hash() and len(question.content_hash()) == 64
    assert question.content_hash() != make(target="t2").content_hash()
    assert question.content_hash() != make(card={**CARD, "hint": "h"}).content_hash()
    assert question.content_hash() != make(algorithm_slug="graphs").content_hash()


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
        await question_repository.link_question(_NoConnection(), modality=modality, record=SubmissionRecord(user_answer="a"))
    with pytest.raises(ValueError):
        await question_repository.code_question_id(_NoConnection(), "mcq", CodeQuestion(target="t"))
