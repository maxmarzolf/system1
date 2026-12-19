"""The base class of every question generator (docs/decisions/0002-question-generator-base-class.md).

A generator turns one :class:`GenerationInput` into one question. A subclass declares its prompt,
the shape of the model's reply and its call settings, and implements :meth:`QuestionGenerator.build`,
the checks a schema can't make. Everything else happens here: building the prompt and payload,
validating the reply, retrying, moving to the next provider and recording the exchanges.

Generators don't store anything and don't know about HTTP; services do that.
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, ValidationError

from app.contracts.errors import GenerationError
from app.core.generator.inputs import GenerationInput, SubjectT
from app.core.generator.prompt import RETRY_NOTE, GeneratorPrompt, render
from app.core.llm import CallJson, LlmCall, call_llm_json_with, capture_llm_exchanges, complete_json_with_fallback

logger = logging.getLogger(__name__)

ReplyT = TypeVar("ReplyT", bound=BaseModel)
QuestionT = TypeVar("QuestionT")

# How many questions of one set are generated at the same time.
MAX_CONCURRENT_CALLS = 6


@dataclass(frozen=True)
class Generated(Generic[QuestionT]):
    question: QuestionT
    provider: str
    # Every model call made for this question, rejected replies included.
    trace: list[dict[str, Any]]


class QuestionGenerator(ABC, Generic[SubjectT, ReplyT, QuestionT]):
    label: ClassVar[str]  # names the question in messages, e.g. "microdrill"
    prompt: GeneratorPrompt
    reply_model: type[ReplyT]
    call: ClassVar[LlmCall]
    retry_delays_seconds: ClassVar[tuple[float, ...]] = (0.4, 0.8)

    def __init__(self, prompt: GeneratorPrompt | None = None):
        # A stored prompt can be passed in; the class's own text is the default.
        if prompt is not None:
            self.prompt = prompt

    @abstractmethod
    def build(self, reply: ReplyT, source: GenerationInput[SubjectT]) -> QuestionT | None:
        """The question made from a well-formed reply, or ``None`` if it can't be used."""

    def system_prompt(self) -> str:
        return render(self.prompt, self.reply_model)

    def parse(self, reply: Any, source: GenerationInput[SubjectT]) -> QuestionT | None:
        """A raw reply checked against the output shape, then built; ``None`` if either rejects it."""
        try:
            return self.build(self.reply_model.model_validate(reply), source)
        except ValidationError as error:
            logger.info("%s reply didn't match its shape: %s", self.label, error.errors(include_input=False, include_url=False))
            return None

    async def generate(
        self,
        source: GenerationInput[SubjectT],
        providers: Sequence[str],
        *,
        call: LlmCall | None = None,
        call_json: CallJson | None = None,
    ) -> Generated[QuestionT]:
        """One question, retrying and then trying the next provider; :class:`GenerationError` if none is usable."""
        # Opened inside this coroutine, so questions generated together keep their own exchanges.
        with capture_llm_exchanges() as exchanges:
            try:
                outcome = await complete_json_with_fallback(
                    self.system_prompt(),
                    source.payload(),
                    providers,
                    call or self.call,
                    lambda reply: self.parse(reply, source),
                    call_json=call_json or call_llm_json_with,
                    retry_delays_seconds=self.retry_delays_seconds,
                    retry_note=RETRY_NOTE,
                    label=f"{self.label} generation",
                )
            except Exception as error:
                logger.exception("%s generation failed.", self.label)
                raise GenerationError(f"Generating the {self.label} failed. Try again.") from error
        if outcome is None:
            raise GenerationError(f"The generated {self.label} was incomplete. Try again.")
        question, provider = outcome
        return Generated(question, provider, list(exchanges))

    async def generate_many(
        self,
        sources: Sequence[GenerationInput[SubjectT]],
        providers: Sequence[str],
        *,
        call: LlmCall | None = None,
        call_json: CallJson | None = None,
    ) -> AsyncIterator[Generated[QuestionT] | GenerationError]:
        """One result per source, in order, each as soon as it and those before it are ready.

        A question that can't be generated gives its error instead of ending the set. Calls still
        running when the caller stops early are cancelled."""
        slots = asyncio.Semaphore(MAX_CONCURRENT_CALLS)

        async def one(source: GenerationInput[SubjectT]) -> Generated[QuestionT] | GenerationError:
            async with slots:
                try:
                    return await self.generate(source, providers, call=call, call_json=call_json)
                except GenerationError as error:
                    return error

        tasks = [asyncio.create_task(one(source)) for source in sources]
        try:
            for task in tasks:
                yield await task
        finally:
            for task in tasks:
                task.cancel()
