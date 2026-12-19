---
status: accepted
date: 2026-12-18
---

# Retire the 2D Daily Work History card once the 3D hologram covers its workflows

## Context and Problem Statement

With algorithm filtering and the 3D-tethered `TerrainInspector` HUD drawer inside Journey's 3D daily work terrain, the separate 2D **Daily Work History** card below (`DailyWorkHistory.tsx`, `SubmissionDetail.tsx`, and `04-daily-work.css`) duplicated the exact same weekly calendar, algorithm filter, and submission list.

## Decision Drivers

- Keep Journey focused and free of redundant visualizations of the same daily work dataset
- Preserve direct navigation from **Competency**'s per-algorithm heat strips into any practised day's submissions
- Remove dead styles, tests, and state synchronization (`selectedDate` vs `inspectedDate`, decorative filler weeks)

## Considered Options

- Remove `DailyWorkHistory`, `SubmissionDetail`, and `04-daily-work.css`, leaving Journey with two sections (the 3D daily work terrain and the **Competency** section) and routing **Competency** day clicks straight into the 3D hologram HUD
- Keep the 2D Daily Work History card below as a fallback alongside the 3D hologram

## Decision Outcome

Chosen: **remove the 2D Daily Work History card**. Journey now renders the 3D daily work terrain (with algorithm filtering and the floating submission inspector) followed by the **Competency** section. Shared activity types live in `activityGrid.ts`, shared question/answer blocks live in `SubmissionContent.tsx`, and clicking a practised day inside an expanded **Competency** row filters the 3D hologram to that algorithm, opens its tethered HUD inspector on that day, and smoothly scrolls back to the top.

### Consequences

- Good: Journey drops an entire duplicate section, its dedicated stylesheet (`04-daily-work.css`), and two-way date synchronization state.
- Good: **Competency** day clicks flow seamlessly back into the 3D hologram HUD instead of scrolling down to a separate card.
- Bad: browsing all submissions for an algorithm across the entire year without choosing a day is no longer listed in one flat vertical list (you filter the 3D terrain by algorithm and inspect any matching column).

### Confirmation

`src/features/journey/JourneyPage.test.tsx` verifies that no `Daily work history` section is rendered and that clicking a practised day in **Competency** opens the 3D hologram HUD inspector and scrolls to top.

## More Information

[`JourneyPage.tsx`](../../src/features/journey/JourneyPage.tsx), [`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), [`TerrainInspector.tsx`](../../src/features/journey/terrain/TerrainInspector.tsx), [`SubmissionContent.tsx`](../../src/features/journey/SubmissionContent.tsx), [0009](0009-daily-work-3d-terrain.md), and [0010](0010-hologram-hud-submission-inspector.md).
