# Design decisions

Why the code is designed the way it is. Each file is an Architecture Decision Record (ADR) in the [MADR](https://adr.github.io/madr/) format: one decision, the problem behind it, the options we considered, and what we accepted by choosing one.

The other docs describe *what* the system does now. Read these before changing a design, so a choice isn't undone without knowing its reason. Design changes from before these records are in [history.md](../history.md).

| # | Decision | Status |
|---|---|---|
| [0001](0001-record-design-decisions.md) | Record design decisions as ADRs | accepted |
| [0002](0002-question-generator-base-class.md) | Every question generator extends one base class | accepted |
| [0003](0003-three-section-prompts.md) | A prompt is three fixed sections; what varies goes in the payload | accepted |
| [0004](0004-reply-model-defines-output.md) | One reply model defines the output shape, for the prompt and the check | accepted |
| [0005](0005-stub-user-context.md) | The user context is a typed stub that looks nothing up | accepted |
| [0006](0006-one-call-per-question.md) | One model call makes one question | accepted |
| [0007](0007-generators-do-not-store.md) | Generators don't store questions; services do | accepted |
| [0008](0008-server-derives-what-it-can.md) | The server derives what it can instead of asking the model | accepted |
| [0009](0009-daily-work-3d-terrain.md) | Journey's 3D terrain shows daily work instead of competency | superseded by 0013 |
| [0010](0010-hologram-hud-submission-inspector.md) | Inspect 3D daily work submissions via a 3D-tethered HUD drawer | accepted |
| [0011](0011-retire-2d-daily-work-history-card.md) | Retire the 2D Daily Work History card once the 3D hologram covers its workflows | accepted |
| [0012](0012-competency-hologram-hud.md) | Integrate Competency into the 3D hologram as a floating HUD and remove the separate Journey card | accepted |
| [0013](0013-square-day-grid.md) | Lay the daily work terrain out as a square of consecutive days | superseded by 0017 |
| [0014](0014-score-sections.md) | Split the inspected column into sections coloured by score | accepted |
| [0015](0015-section-click-selects.md) | Clicking a section of the inspected column selects its submission | superseded by 0016 |
| [0016](0016-selected-section-click-closes.md) | Clicking a section selects its submission, and clicking the selected one zooms back out | accepted |
| [0017](0017-rectangular-calendar-grid.md) | Return the daily work terrain to the rectangular weeks-by-weekdays calendar grid | superseded by 0018 |
| [0018](0018-configurable-terrain-shape.md) | Make Journey's terrain shape (rectangular or square) an Admin setting | accepted |
| [0019](0019-always-start-practice-flow.md) | Always start an adaptive Flow on Practice and keep modality switches inside it | accepted |

## Rules

- **Every change includes this step, in the same commit as the code.** If it makes a design decision, add a record. If it changes an earlier decision, add a record that supersedes the old one. A change with no design decision (a typo, a small bug fix) adds none.
- **What counts:** a choice someone could reasonably have made differently and that later code has to live with. Module boundaries, data shapes, removed features and rules other code must follow all count.
- **Don't rewrite the reasoning of an accepted record.** Set its status to `superseded by NNNN` and write a new one. Fixing links and typos is fine.
- **Name files** `NNNN-short-title.md`, numbered in order, and add a row to the table above. `backend/tests/test_decision_records.py` checks the format, the index and the links.

## Template

```markdown
---
status: accepted
date: YYYY-MM-DD
---

# The decision, as a short sentence

## Context and Problem Statement

What was wrong or missing, with evidence.

## Decision Drivers

- What the choice had to satisfy

## Considered Options

- The chosen option
- Each real alternative

## Decision Outcome

Chosen: **the option**, because …

### Consequences

- Good: …
- Bad: …

### Confirmation

The test, lint rule or review step that shows the decision is being followed.

## More Information

Links to the code and related records.
```
