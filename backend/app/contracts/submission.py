"""What an evaluator hands back for a submission, independent of how it graded it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.contracts.evaluation import Evaluation
from app.contracts.question_rows import CodeQuestion


@dataclass(frozen=True)
class ExerciseCopy:
    """A microdrill or ladder rung known only from the browser's copy (no stored exercise)."""

    prompt: str
    reference: str
    algorithm_slug: str | None = None


@dataclass(frozen=True)
class SubmissionRecord:
    """Server-trusted values to persist in place of what the client sent: the answer, and the
    question it answered (exactly one, by modality; see ``app.contracts.question_rows``)."""

    user_answer: str
    # MCQ: the stored ``mcq_question``.
    mcq_question_id: str | None = None
    # Total recall, ghost rep: the question as asked (stored as a ``recall_question`` / ``ghost_question`` row).
    code_question: CodeQuestion | None = None
    # Microdrill, ladder: the stored exercise, or the browser's copy when there is none.
    exercise_id: str | None = None
    exercise_copy: ExerciseCopy | None = None


@dataclass(frozen=True)
class EvaluationOutcome:
    successful: bool
    evaluation: Evaluation
    feedback_unavailable: dict[str, Any] | None = None
    record: SubmissionRecord | None = None
