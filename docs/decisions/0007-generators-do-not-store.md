---
status: accepted
date: 2026-12-18
---

# Generators don't store questions; services do

## Context and Problem Statement

Core code can't import repositories; the import rules forbid it. MCQ and recall generation got around that by taking a "persist" callback and calling it in the middle of generating, so storage failures, response models and HTTP-flavoured errors all lived in core. Microdrills and ladder rungs already returned a draft that their service stored.

## Decision Drivers

- A generator can be run and tested without a database or stubs for one
- The same division of work for every question type

## Considered Options

- The generator returns the question, and the service stores it
- Pass a persist callback into the generator

## Decision Outcome

Chosen: **the service stores it**. A generator returns `Generated(question, provider, trace)`. Each question type has a service that checks availability, calls the generator, stores the question (with its trace, where the table has a column for one), and serves the stored copy, because answers are graded against what was stored. The callback kept the import rule in letter only: core still decided when to write and what to do when a write failed.

### Consequences

- Good: generators can be sampled from a script without touching the database, which is how prompt changes are compared.
- Good: each service reads top to bottom as guard, generate, store, respond.
- Bad: a service that shows questions as they arrive has to store each one as it consumes the results.

### Confirmation

Import-linter keeps repositories out of `app.core`. No generator takes a callback for storage; review new ones for this.

## More Information

[`services/multiple_choice_service.py`](../../backend/app/services/multiple_choice_service.py), [`services/recall_service.py`](../../backend/app/services/recall_service.py), [`services/micro_drill_service.py`](../../backend/app/services/micro_drill_service.py)
