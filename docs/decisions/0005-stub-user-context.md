---
status: accepted
date: 2026-12-18
---

# The user context is a typed stub that looks nothing up

## Context and Problem Statement

Generators should take what we know about the learner as one input. Today each request carries its own selection: missed lines for an MCQ, recent attempts for a microdrill, strengths and weaknesses per rung for the ladder. A proper user context, built on the server from history, is planned but out of scope for now.

## Decision Drivers

- Generators shouldn't change when the real user context arrives
- Adaptive questions shouldn't get worse in the meantime

## Considered Options

- A typed `UserContext`, filled from what requests already send
- An empty placeholder until the real one is built
- Build the real user context now

## Decision Outcome

Chosen: **a typed stub filled from requests**. An empty placeholder would have dropped the missed lines and recent attempts that make adaptive questions useful. Each generator module has one function that turns its request into a `GenerationInput`; that function is the only place that knows where learner data comes from, and so the only place the real context has to change.

Fields we don't know are left out of the payload, so the model isn't told that an unknown proficiency is zero.

### Consequences

- Good: every generator already reads the learner the same way.
- Good: all fields are optional, so a generator works with nothing known.
- Bad: the learner data is still only what the browser sends, so it can be thin or stale.
- Bad: the fields are a guess at what the real context will hold, and may change.

### Confirmation

`backend/tests/test_question_generators.py` runs every generator with an empty `UserContext`.

## More Information

`UserContext` in [`core/generator/inputs.py`](../../backend/app/core/generator/inputs.py)
