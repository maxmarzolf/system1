---
status: accepted
date: 2026-12-18
---

# One model call makes one question

## Context and Problem Statement

MCQ generation had two paths: one call per question, and an optional "chain" that wrote a whole set in one call with each question building on the last. The chain ran only when an Admin setting (off by default) was on, yet it needed a second prompt, reply shape and token budget. Recall went further and always asked for a whole deck in one reply. That made it all or nothing: in a live test on 2026-12-18, a five-card deck took 29 seconds and was then thrown away because one card was unusable.

## Decision Drivers

- One bad reply should cost one question, not the set
- Every generator should have the same output: one question
- The first question should appear quickly

## Considered Options

- One call per question, several at a time
- One call per set
- Let each generator choose

## Decision Outcome

Chosen: **one call per question**. `QuestionGenerator.generate` returns one question, and `generate_many` runs up to six calls at once and yields results in order. Because the calls can't see each other, whatever keeps a set varied is put in each payload: MCQs get different angles, and recall cards have different subjects.

The MCQ chain and the Admin "MCQ order" setting were removed. Letting each generator choose would have kept two kinds of output, and two ways to fail, in the base class.

### Consequences

- Good: a bad reply is retried alone.
- Good: a set takes about as long as its slowest questions, and can be shown as it arrives.
- Bad: questions in a set can't build on each other. The adaptive flow covers progression by choosing each next question from the learner's results.
- Bad: the prompt is sent once per question, so a set uses more input tokens.

### Confirmation

`generate_many`'s order, concurrency limit and failure handling are tested in `backend/tests/test_question_generators.py`.

## More Information

[`core/generator/base.py`](../../backend/app/core/generator/base.py). Related: [0002](0002-question-generator-base-class.md)
