---
status: accepted
date: 2026-12-18
---

# Every question generator extends one base class

## Context and Problem Statement

Recall, MCQ, microdrill and ladder generation do the same job: take a subject and what we know about the learner, ask a model, check the reply, return a question. They had grown four different structures. One was a class with a runtime object, one an async function with ten keyword arguments, and two were sets of module functions. Retries, provider fallback and error types differed with no reason behind the difference: a microdrill tried one provider while an MCQ tried three. Reading one generator taught you nothing about the next.

## Decision Drivers

- Adding a question type should mean writing only what is particular to it
- Retries, provider fallback, tracing and errors should behave the same everywhere
- Inputs and outputs should be typed and predictable

## Considered Options

- An abstract base class, `QuestionGenerator[Subject, Reply, Question]`, that owns the run
- A shared set of function names that each module implements (what we had for two of the four)
- One generic function configured with a data object per type

## Decision Outcome

Chosen: **an abstract base class**. `generate` is written once, and a subclass supplies a prompt, a reply model, call settings and `build`. Python won't instantiate a subclass without `build`, whereas matching function names are only a convention, which is how the four drifted apart. A configuration object would work too, but `build` is real logic (syntax checks, shuffling choices), and a method is a more natural home for it than a callback.

Subclasses don't override `generate`. A new need that all generators share goes in the base; one that a single generator has goes in its `build`.

### Consequences

- Good: a new question type is one module with no control flow.
- Good: every generator retries a rejected reply with a note and then tries the next provider.
- Good: every generator raises the same `GenerationError`, mapped to a 503 in one place.
- Bad: a type that really needs a different run, such as a multi-turn conversation, won't fit and would need its own design.

### Confirmation

`backend/tests/test_question_generators.py` runs the same tests against every subclass, and fails if a subclass isn't covered.

## More Information

[`core/generator/base.py`](../../backend/app/core/generator/base.py). Related: [0003](0003-three-section-prompts.md), [0004](0004-reply-model-defines-output.md), [0005](0005-stub-user-context.md)
