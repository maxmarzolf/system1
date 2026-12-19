---
status: accepted
date: 2026-12-18
---

# Inspect 3D daily work submissions via a 3D-tethered HUD drawer

## Context and Problem Statement

Clicking a column in Journey's 3D daily work terrain selected the day for **Daily Work History** below, but reading a day's textual submission details (prompts, code answers, expected solutions, signal tables, and model-call traces) required scrolling down out of the hologram. Rendering long, selectable, scrollable code and evaluation tables as WebGL canvas textures or 3D sprites would be blurry, slow to reflow, and inaccessible.

## Decision Drivers

- Keep code, prompts, signals, and traces razor-sharp, selectable, scrollable, and accessible
- Preserve a fluid, spatial connection between the clicked 3D column and the textual details
- Reuse existing `/api/history/submissions` TanStack Query caching and submission rendering components without duplicating fetch or evaluation logic

## Considered Options

- Hybrid 3D + spatial HUD: click a column to glide the camera into focus, lock a 3D horizontal scan-ring beacon onto the column, draw a real-time 3D-to-2D projected SVG leader line (tether) updated directly via refs in the render loop, and show a frosted floating glass inspector drawer with tabbed `Summary`, `Signals`, and `Model calls` views
- Render submission text directly onto Three.js canvas sprites or `CSS3DRenderer` planes inside the 3D scene
- Scroll down to the existing **Submission Detail** card whenever a column is clicked

## Decision Outcome

Chosen: **hybrid 3D + spatial HUD**. Three.js owns spatial focus (camera glide, column scan-ring beacon moving vertically as the user steps through that day's submissions, and frame-accurate 3D-to-2D anchor projection), while a lightweight frosted DOM drawer (`TerrainInspector`) renders the actual text using `useHistorySubmissions`, `EvaluationResult`, `QuestionText`, `SubmissionAnswer`, `SubmissionSignalDetails`, and `ModelCallDetails`. The drawer stays closed until a column is explicitly clicked (or activated via keyboard), keeping the initial hero terrain unobstructed.

### Consequences

- Good: submission text stays crisp, selectable, and keyboard-accessible while feeling physically tethered to the 3D column even as you orbit or zoom.
- Good: zero React re-renders per animation frame because the SVG tether updates directly via DOM refs.
- Good: shares the exact TanStack Query cache with **Daily Work History** below.
- Bad: the tether is hidden on narrow viewports (`<= 820px`), where the drawer docks as a bottom sheet.

### Confirmation

`src/features/journey/terrain/TerrainInspector.test.tsx` tests the tabbed submission HUD and slice fractions; `src/features/journey/terrain/DailyWorkTerrain.test.tsx` verifies opening on column click, 3D focus beacon movement, SVG tether projection, and Escape dismissal.

## More Information

[`TerrainInspector.tsx`](../../src/features/journey/terrain/TerrainInspector.tsx), [`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), and [0009](0009-daily-work-3d-terrain.md).
