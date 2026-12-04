"""Questions as they were asked, and how a submission's tags split between question and context.

A submission points at exactly one question row (``mcq_question``, ``recall_question``,
``ghost_question``, ``microdrill_question`` or ``ladder_question``). Recall and ghost questions
are built from the card the learner saw (a *variant* of a ``problem``: a template target, the
code with its blank filled, or a subset of lines), so each row keeps the card exactly as shown
and the exact text graded against. Rows never change; the same question asked twice reuses one
row (``content_hash``).

The practice screen files an answer under ``categoryTags``: the card's own tags first, then the
tags it adds for how the answer was given (``template-*``, ``target-*``, ``mode-*``, ``flow-*``,
``source-*``, ``difficulty-*``, ``inline-*``). The card's tags belong to the question; the rest
are the submission's ``context_tags``. ``question_tags + context_tags`` is the original list.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

# Tags the practice screen adds about how an answer was given (never a tag a card carries).
CONTEXT_TAG = re.compile(r"^(source|flow|mode|template|target|inline|difficulty)-")
TEMPLATE_TAG_PREFIX = "template-"

# The question table and the submission column that points at it, per modality.
QUESTION_TABLES: dict[str, str] = {
    "mcq": "mcq_question",
    "total-recall": "recall_question",
    "ghost-rep": "ghost_question",
    "microdrill": "microdrill_question",
    "ladder": "ladder_question",
}
QUESTION_COLUMNS: dict[str, str] = {
    "mcq": "mcq_question_id",
    "total-recall": "recall_question_id",
    "ghost-rep": "ghost_question_id",
    "microdrill": "microdrill_question_id",
    "ladder": "ladder_question_id",
}
CODE_MODALITIES = frozenset({"total-recall", "ghost-rep"})
EXERCISE_MODALITIES = frozenset({"microdrill", "ladder"})


def _strings(value: Any) -> list[str]:
    return [str(item) for item in value] if isinstance(value, (list, tuple)) else []


def card_tags(card: Any) -> list[str]:
    """The tags a card snapshot carries (none when it has no ``tags`` list)."""
    return _strings(card.get("tags")) if isinstance(card, Mapping) else []


def question_tags(category_tags: Sequence[str], tags_of_card: Sequence[str]) -> list[str]:
    """The question's own tags: the card's tags when the answer was filed under them first (the
    practice screen always does this), otherwise every tag before the first context tag."""
    tags, own = list(category_tags), list(tags_of_card)
    if own and tags[: len(own)] == own:
        return own
    first_context = next((index for index, tag in enumerate(tags) if CONTEXT_TAG.match(tag)), len(tags))
    return tags[:first_context]


def context_tags(category_tags: Sequence[str], tags_of_question: Sequence[str]) -> list[str]:
    """``category_tags`` without the question's tags. Exact (``question + context`` gives the
    original) when the question's tags come first; otherwise each question tag is removed once."""
    tags, own = list(category_tags), list(tags_of_question)
    if tags[: len(own)] == own:
        return tags[len(own):]
    remaining, context = list(own), []
    for tag in tags:
        if tag in remaining:
            remaining.remove(tag)
        else:
            context.append(tag)
    return context


def target_kind(category_tags: Sequence[str]) -> str | None:
    """Which version of the problem the card asked for (``template-algorithm`` → ``algorithm``)."""
    for tag in category_tags:
        if tag.startswith(TEMPLATE_TAG_PREFIX) and len(tag) > len(TEMPLATE_TAG_PREFIX):
            return tag[len(TEMPLATE_TAG_PREFIX):]
    return None


@dataclass(frozen=True)
class CodeQuestion:
    """A total recall or ghost rep question exactly as asked."""

    target: str
    problem_slug: str | None = None
    title: str = ""
    prompt: str = ""
    tags: tuple[str, ...] = ()
    target_kind: str | None = None
    card: Mapping[str, Any] | None = field(default=None, compare=False, hash=False)

    def content_hash(self) -> str:
        payload = {
            "problem_slug": self.problem_slug,
            "title": self.title,
            "prompt": self.prompt,
            "target": self.target,
            "tags": list(self.tags),
            "target_kind": self.target_kind,
            "card": self.card,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def code_question(
    *,
    target: str,
    category_tags: Sequence[str],
    card: Any,
    prompt: str = "",
    title: str = "",
    problem_slug: str | None = None,
) -> CodeQuestion:
    """The recall or ghost question an answer was given to, from what the practice screen sent."""
    snapshot = dict(card) if isinstance(card, Mapping) else None
    return CodeQuestion(
        target=target,
        problem_slug=problem_slug,
        title=str((snapshot or {}).get("title") or title or ""),
        prompt=str(prompt or (snapshot or {}).get("prompt") or ""),
        tags=tuple(question_tags(category_tags, card_tags(snapshot))),
        target_kind=target_kind(category_tags),
        card=snapshot,
    )
