"""What every question generator is given: a subject, the settings for this question, and the learner."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field

from app.contracts.coaching import MultipleChoiceSpecimenFocusLine

SubjectT = TypeVar("SubjectT", bound=BaseModel)


class CardSubject(BaseModel):
    """The practice card a question is written from."""

    title: str = ""
    prompt: str = ""
    target: str = ""
    algorithm: str = ""
    skills: list[str] = Field(default_factory=list)


class LearnerAttempt(BaseModel):
    """One recent attempt, in any modality."""

    modality: str
    successful: bool
    score: float | None = None
    strength: str = ""
    weakness: str = ""
    question: str = ""


class UserContext(BaseModel):
    """What we know about the learner.

    A stub: it holds only what requests already send, and nothing is looked up to fill it. A real
    user context can fill it differently without any generator changing
    (docs/decisions/0005-stub-user-context.md).
    """

    phase: Literal["establish", "remediate", "consolidate", "challenge", "mastered"] = "establish"
    proficiency: int | None = None
    focusSummary: str = ""
    weaknessSummary: str = ""
    missedLines: list[MultipleChoiceSpecimenFocusLine] = Field(default_factory=list)
    recentAttempts: list[LearnerAttempt] = Field(default_factory=list)

    def payload(self) -> dict[str, Any]:
        """The fields we know; unknown and empty ones are left out."""
        return {key: value for key, value in self.model_dump(exclude_none=True).items() if value not in ("", [])}


@dataclass(frozen=True)
class GenerationInput(Generic[SubjectT]):
    subject: SubjectT
    task: Mapping[str, Any] = field(default_factory=dict)
    user: UserContext = field(default_factory=UserContext)

    def payload(self) -> dict[str, Any]:
        return {"task": dict(self.task), "subject": self.subject.model_dump(), "learner": self.user.payload()}
