---
status: accepted
date: 2026-12-18
---

# One reply model defines the output shape, for the prompt and the check

## Context and Problem Statement

What the model should return was written at least twice: as prose in the prompt ("Return strict JSON with prompt, language, template…") and as hand-written `isinstance` checks on the reply. Recall wrote it a third time, in a `schema` block in its payload. Nothing kept them in step.

## Decision Drivers

- The prompt and the check can't disagree
- Typed replies, so later code doesn't handle `Any`

## Considered Options

- A pydantic model per question type, used to write the prompt's schema and to validate the reply
- Prose in the prompt and hand-written checks
- The providers' own structured-output features

## Decision Outcome

Chosen: **a pydantic reply model**. The renderer puts its JSON schema in the output section, and the base class validates the reply with the same class. Rules a schema can't express, such as "filling the blanks gives working code", are stated in the output text and checked in the generator's `build`.

Providers' structured-output features differ between the three we support, so using them would mean separate handling per provider in `core/llm.py`. The reply models would be the right input if we add that later.

### Consequences

- Good: changing a field changes the prompt and the check together.
- Good: a malformed reply is retried instead of being patched up. The old MCQ check treated an unrecognisable `correctChoiceId` as "A", which could mark a wrong answer as right.
- Bad: JSON schema is wordier than a sentence of prose.

### Confirmation

`backend/tests/test_question_generators.py` checks that each prompt contains its reply model's schema, and that output rules name only fields the model has.

## More Information

[`core/generator/prompt.py`](../../backend/app/core/generator/prompt.py) (`reply_schema`), `QuestionGenerator.parse` in [`core/generator/base.py`](../../backend/app/core/generator/base.py)
