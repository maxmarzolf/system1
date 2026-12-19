---
status: accepted
date: 2026-12-18
---

# Integrate Competency into the 3D hologram as a floating HUD and remove the separate Journey card

## Context and Problem Statement

After retiring the 2D **Daily Work History** card ([0011](0011-retire-2d-daily-work-history-card.md)), Journey still required scrolling down from the full-viewport 3D hologram to reach the separate **Competency** card (`CompetencySection.tsx`) and still carried section-snapping scroll handlers (`snapPause.ts`, wheel snap animation, and `navSolid` scroll listeners).

## Decision Drivers

- Turn Journey (`/`) into a single, uncluttered, full-viewport 3D holographic deck with zero stacked cards below
- Keep every Competency capability immediately accessible: live overall score and trend, free-fall `!` alerts, weakest-first rankings, 30-day sparklines, expandable history graphs, clickable heat strips, strongest/weakest signals, and `Practise` links
- Connect Competency directly to the 3D terrain via inline algorithm filtering and one-click day inspection

## Considered Options

- Replace the separate `CompetencySection` card with a live `CompetencyPill` in the hologram's bottom-left dock and a frosted `CompetencyHud` drawer sharing the right-side HUD slot with `TerrainInspector` (shifting the 3D camera left when open), and remove Journey's scroll-snap machinery
- Keep `CompetencySection` as a second scrollable section below the 3D hologram
- Build a second standalone 3D WebGL scene for Competency below Daily Work

## Decision Outcome

Chosen: **integrate Competency into the hologram as a floating HUD**. The bottom-left dock now surfaces overall competency, trend, and free-fall alerts at a glance (`CompetencyPill`); clicking it smoothly glides the 3D calendar left and opens `CompetencyHud` on the right with compact HUD rows, per-algorithm 3D filter toggles, expandable `CompetencyDetail` graphs/signals, and `Practise` buttons. Clicking any practised day on an algorithm's heat strip transitions seamlessly into the tethered `TerrainInspector` HUD for that day and algorithm. With only one full-viewport section left, `CompetencySection.tsx`, `snapPause.ts`, and Journey's wheel-snapping logic are removed.

### Consequences

- Good: `/` is a cohesive, zero-scroll full-viewport 3D instrument with consistent frosted HUD drawers for both Competency and Submission Telemetry.
- Good: filtering the 3D terrain straight from a Competency row lets you see practice volume beside competency decay in real time.
- Good: removes scroll-snapping and `snapPause` complexity from Journey.
- Bad: `CompetencyHud` and `TerrainInspector` share the right-side HUD slot, so only one drawer is visible at a time.

### Confirmation

`src/features/journey/competency/CompetencyHud.test.tsx` tests `CompetencyPill` and every feature of `CompetencyHud`; `src/features/journey/JourneyPage.test.tsx` verifies that Journey renders a single full-viewport section and transitions cleanly from Competency HUD to the tethered Submission HUD.

## More Information

[`CompetencyHud.tsx`](../../src/features/journey/competency/CompetencyHud.tsx), [`CompetencyStanding.tsx`](../../src/features/journey/competency/CompetencyStanding.tsx), [`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), [`JourneyPage.tsx`](../../src/features/journey/JourneyPage.tsx), and [0011](0011-retire-2d-daily-work-history-card.md).
