---
status: accepted
date: 2026-12-18
---

# The server derives what it can instead of asking the model

## Context and Problem Statement

The recall prompt asked the model for a card in its stored form: the code with a `{{missing}}` placeholder, the same code again as algorithm, inline-note and core-shape versions, a prompt for each version, tags, and the title we had just sent it. The versions could disagree with each other, models often sent the full solution without the placeholder (which made the card unusable), and nothing in the app read the core shape.

## Decision Drivers

- Fewer ways for a reply to be wrong
- Shorter replies, which are faster and cheaper
- The same card looks the same whoever wrote it

## Considered Options

- Ask only for what needs a model, and derive the rest
- Ask for the stored form, and repair it
- Ask for the stored form, and reject anything inconsistent

## Decision Outcome

Chosen: **ask only for what needs a model**. For recall that is a title, difficulty, prompt, the whole solution, the one line to hide, and a hint. `build` puts the placeholder on that line, applies the code style from Admin, and derives the inline notes, tags and prompt detail. A playlist card always takes its problem's title. Repairing the stored form was already happening, and needed more code than deriving it.

The same rule applies to the other generators: a microdrill's solution is its template with the answers filled in, and an MCQ's choices are shuffled by the server.

### Consequences

- Good: a card has one copy of its code to get right, and `build` can check that it is valid Python.
- Good: fields nobody reads (`coreShape`, `templatePrompts`, a separate explanation) are gone.
- Bad: inline notes come from rules, so they are plainer than a model's could be.
- Bad: a card whose hidden line appears twice in the solution is rejected, because the server can't tell which one was meant.

### Confirmation

`backend/tests/test_recall_generation.py` checks what is derived and which replies are rejected.

## More Information

[`core/generator/recall.py`](../../backend/app/core/generator/recall.py). Related: [0004](0004-reply-model-defines-output.md)
