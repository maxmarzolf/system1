---
status: accepted
date: 2026-12-18
---

# A prompt is three fixed sections; what varies goes in the payload

## Context and Problem Statement

Each generator's prompt was assembled from 8 to 20 named pieces, such as `role`, `shape.single`, `phase.challenge` and `angle`, chosen by code and filled with placeholders. The names mixed several purposes, so it was hard to tell what a piece was for or what the model would finally see. Prompts are also due to move into the database, and a prompt that only exists once code has picked its pieces is hard to store or edit.

## Decision Drivers

- You can read a prompt and know what each part is for
- The same structure in every generator
- Easy to store as data and edit without knowing the code

## Considered Options

- Three fixed sections of plain text, with everything that varies in the payload
- Keep named pieces and agree on a standard set of names
- Three sections that still contain placeholders and variants

## Decision Outcome

Chosen: **three fixed sections**: how to build the question, how to use the context, and how to build the output. The text is the same on every call. Values that change (the MCQ angle, the rung's contract, the learner's phase) are sent in the payload, and the prompt says how to read them: "when `learner.phase` is challenge or mastered, …". The microdrill prompt already handled phases this way.

Placeholders were rejected because each one ties stored text to code that must fill it: an edited prompt that drops or misspells one breaks at run time.

Every payload has the same parts. `task` is our settings and is to be followed. `subject` and `learner` can contain text people typed, and the prompt tells the model to treat them as data. Rules shared by all generators (the payload guide, the code style, the retry note) are added by the renderer, so they are worded once.

### Consequences

- Good: storing a prompt takes three text columns, and a generator already accepts a prompt as a constructor argument.
- Good: our settings are kept apart from text that could contain instructions.
- Bad: the model sees rules for cases that don't apply to this call, which costs some tokens.
- Bad: small wording changes have large effects. While moving the microdrill, one version was usable first time in 1 of 10 live replies; adding "never a bare operator" to the output rules made it 10 of 10. Sample live replies before shipping a prompt change.

### Confirmation

`backend/tests/test_question_generators.py` checks that every prompt renders as exactly these sections, and that the text refers only to fields the payload and reply have.

## More Information

[`core/generator/prompt.py`](../../backend/app/core/generator/prompt.py), [`core/generator/inputs.py`](../../backend/app/core/generator/inputs.py)
