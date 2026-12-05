"""Questions as they were asked.

A submission points at exactly one question row (``mcq_question``, ``recall_question``,
``ghost_question``, ``microdrill_question`` or ``ladder_question``). Recall and ghost questions
are built from the card the learner saw (a *variant* of a ``problem``: a template target, the
code with its blank filled, or a subset of lines), so each row keeps the card exactly as shown
and the exact text graded against. Rows never change; the same question asked twice reuses one
row (``content_hash``).

Every question row names the algorithm it practises (``algorithm_slug``). That is the algorithm
an answer counts toward everywhere (Journey, Competency, the coach); tags are never stored.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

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
    algorithm_slug: str | None = None
    title: str = ""
    prompt: str = ""
    target_kind: str | None = None
    card: Mapping[str, Any] | None = field(default=None, compare=False, hash=False)

    def content_hash(self) -> str:
        payload = {
            "problem_slug": self.problem_slug,
            "algorithm_slug": self.algorithm_slug,
            "title": self.title,
            "prompt": self.prompt,
            "target": self.target,
            "target_kind": self.target_kind,
            "card": self.card,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def code_question(
    *,
    target: str,
    card: Any,
    prompt: str = "",
    title: str = "",
    problem_slug: str | None = None,
    algorithm_slug: str | None = None,
    target_kind: str | None = None,
) -> CodeQuestion:
    """The recall or ghost question an answer was given to, from what the practice screen sent."""
    snapshot = dict(card) if isinstance(card, Mapping) else None
    return CodeQuestion(
        target=target,
        problem_slug=problem_slug,
        algorithm_slug=algorithm_slug or None,
        title=str((snapshot or {}).get("title") or title or ""),
        prompt=str(prompt or (snapshot or {}).get("prompt") or ""),
        target_kind=target_kind,
        card=snapshot,
    )
