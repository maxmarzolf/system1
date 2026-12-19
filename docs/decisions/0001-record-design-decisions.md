---
status: accepted
date: 2026-12-18
---

# Record design decisions as ADRs

## Context and Problem Statement

The docs describe the current design, and `history.md` describes what each change replaced. Neither reliably says why one design was chosen over another. Much of this code is written with AI assistance, and each session starts without the reasoning of the last one, so a deliberate choice can look like an accident and get undone.

## Decision Drivers

- The reasons must be findable from the repository alone
- Writing one must be cheap enough to do with every change
- One place to look, not two

## Considered Options

- Architecture Decision Records in `docs/decisions/`, in the MADR format
- Keep adding entries to `docs/history.md`
- Rely on commit messages

## Decision Outcome

Chosen: **ADRs in the MADR format**. It is a widely used standard, so people and tools recognise it, and its fixed sections ask for the parts that usually get lost: the alternatives and the costs. A `history.md` entry is a single narrative with no place for either. Commit messages aren't read before changing a design.

`history.md` stops at entry 17 and stays as the record of earlier changes. `CLAUDE.md` tells coding sessions to read and add records.

### Consequences

- Good: a reader can tell a deliberate choice from an accident.
- Good: a reversed decision keeps its history, because the old record stays.
- Bad: each design change carries a little more writing.
- Bad: reasons for older designs are still only in `history.md`, in less detail.

### Confirmation

`backend/tests/test_decision_records.py` checks each record's format, its row in the index and its links. Whether a change needed a record is a review question; no test can decide it.

## More Information

[MADR](https://adr.github.io/madr/), [the rules and template](README.md)
