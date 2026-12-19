---
status: accepted
date: 2026-12-19
---

# Always start an adaptive Flow on Practice and keep modality switches inside it

## Context and Problem Statement

Previously, `/practice` ran in two separate modes depending on how you reached it: **Jump to Practice** (`Mod+Enter`) and Tune's **Start Flow** passed `{ state: { startFlow: true } }` to begin an adaptive Flow, whereas TopNav's Practice link, `Mod+A`/`Mod+D`, Journey's Competency HUD **Practise** buttons (`/practice?focusPattern=...`), and direct URLs opened standalone Total Recall where `Mod+Enter` (**Continue practice**) did nothing. Modality switching was split the same way: `Mod+← ←` (Microdrill) started a Flow while `↑ ↑`, `→ →`, and `↓ ↓` stayed standalone unless a Flow was already running. Inside a Flow, `resolvePrimaryAction` also returned `'flow-next'` on any submitted Ghost or Recall card, preventing `Mod+Shift+Enter` from repeating a Ghost rep before advancing.

## Decision Drivers

- Make every entry point into `/practice` consistent: always start Coach's adaptive Flow anchored on the loaded deck
- Ensure `Mod+Enter` (**Continue practice**) works predictably on every Practice session
- Keep all double-arrow modality switches (`↑ ↑`, `← ←`, `→ →`, `↓ ↓`) inside the active Flow
- Let the learner submit as many Ghost reps as they choose (or revise a missed Recall) with `Mod+Shift+Enter`, while advancing the Flow with `Mod+Enter` whenever ready

## Considered Options

- Always auto-start Flow on `/practice`, remove the standalone Practice path, and separate submit/repeat/revise (`Mod+Shift+Enter`) from Flow advance (`Mod+Enter`)
- Pass `{ state: { startFlow: true } }` from Competency HUD **Practise** only, leaving TopNav / `Mod+A`/`Mod+D` / direct URLs standalone
- Keep both standalone and Flow modes and add a manual Flow toggle on `/practice`

## Decision Outcome

Chosen: **always auto-start Flow on `/practice`, remove the standalone Practice path, and separate submit/repeat/revise (`Mod+Shift+Enter`) from Flow advance (`Mod+Enter`)**.

- `PracticePage` starts `flowControls.start()` once the recall deck and practice settings are ready for any URL (`/practice`, `?focusPattern=`, `?focusTag=`, `?playlist=`), removing the `location.state.startFlow` flag from `usePageHotkeys` and `TunePage`.
- Every `Cmd/Ctrl` + double-arrow shortcut calls `flowControls.activateStage(stage)`, so switching modalities always stays inside the active Flow.
- `primaryAction.ts` splits `resolvePrimaryAction` (`Mod+Shift+Enter`: submit, repeat submitted Ghost rep, revise missed Recall) from `canContinueFlow` (`Mod+Enter`: advance the Flow once the current stage has been submitted, tracked by `stageSubmitted` on `useRecallAttempt` so even starting an extra Ghost rep never traps the learner).
- Entering Ghost with no targeted missed lines (for instance after a sound Recall) starts with an empty editor against the full target instead of pre-filling the solution.

### Consequences

- Good: one mental model for Practice regardless of how you arrive, and `Mod+Enter` always advances after submission.
- Good: learners can run multiple Ghost reps in a row with `Mod+Shift+Enter` and hand control back to Coach with `Mod+Enter`, with no control-flow contradiction.
- Good: removes dead standalone MCQ/session wiring and `SessionSummary.tsx` from `PracticePage.tsx`.
- Bad: there is no longer a non-Flow standalone Practice mode or per-session `SessionSummary` card on `/practice`.

### Confirmation

`src/features/practice/lib/primaryAction.test.ts` checks `resolvePrimaryAction` and `canContinueFlow` across all four stages and repeated Ghost reps; `src/features/practice/PracticePage.flow.test.tsx` verifies auto-starting Flow on plain `/practice`, repeating Ghost reps via `Mod+Shift+Enter`, and advancing via `Mod+Enter`; `src/features/practice/PracticePage.test.tsx` and `PracticePage.details.test.tsx` cover `?focusPattern=` Flow starts, modality switching, revision, disabled stages, and MCQ Flow advancement.

## More Information

[`PracticePage.tsx`](../../src/features/practice/PracticePage.tsx), [`primaryAction.ts`](../../src/features/practice/lib/primaryAction.ts), [`useRecallAttempt.ts`](../../src/features/practice/modalities/recall/useRecallAttempt.ts), [`usePageHotkeys.ts`](../../src/app/usePageHotkeys.ts), [`TunePage.tsx`](../../src/features/tune/TunePage.tsx).
