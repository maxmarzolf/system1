---
status: superseded by 0013
date: 2026-12-18
---

# Journey's 3D terrain shows daily work instead of competency

## Context and Problem Statement

Journey opened with a 3D wireframe terrain of competency per algorithm per day (`GET /api/history/competency`), paired with a left-side picker that morphed the scene into a flat 2D overhead calendar of daily work (`GET /api/skill-map-overview`). Competency is already read more clearly in the ranked **Competency** section immediately below (with overall trend, standings, sparklines, and expandable history graphs), while daily work is the more coherent dataset for the top-of-page calendar visualization — it only lacked a third dimension for submission volume.

## Decision Drivers

- Keep the top-of-page 3D visualization coherent with the underlying practice data
- Preserve direct click/hover inspection of individual days and submission counts
- Avoid duplicating the 2D flat calendar hologram when **Daily Work History** below already provides the 2D grid

## Considered Options

- Replace the competency terrain and view picker with a single 3D daily work column terrain (weeks × weekdays on the floor, extruded column height = submission count on a gently damped square-root curve)
- Keep the Terrain / Daily work view picker, morphing between 3D daily work and flat 2D overhead daily work
- Render daily work as a continuous smooth wireframe mesh rather than discrete extruded columns

## Decision Outcome

Chosen: **replace the competency terrain and view picker with a single 3D daily work column terrain**. Each practised day extrudes vertically from its weekly calendar square using a square-root height curve (`columnHeight` in `terrainLayout.ts`) and the existing submission-count color spectrum, so 1–2 submission days remain clearly raised while peak days stand out without flattening smaller days. Removing the picker leaves one unified 3D view at the top of Journey, while the **Competency** section continues to read `GET /api/history/competency` and **Daily Work History** continues to render the 2D filterable grid.

### Consequences

- Good: the hero 3D scene reads directly as a year-long calendar of practice volume, matching the **Daily Work History** section below and reusing the same `/api/skill-map-overview` response.
- Good: clicking any practised column (or navigating with arrow keys and Enter) selects that day in **Submission Detail** without switching modes.
- Good: dropping the morphing 2D hologram mode and view picker removes hundreds of lines of scene/transition state and CSS.
- Bad: competency no longer has a 3D surface overview (it lives solely in the ranked **Competency** section and its expandable per-algorithm graphs).

### Confirmation

`src/features/journey/terrain/terrainLayout.test.ts` checks the calendar layout and square-root height curve; `src/features/journey/terrain/DailyWorkTerrain.test.tsx` verifies extruded columns, color shading, raycasting, hover/click/keyboard selection, and the absence of the view picker.

## More Information

[`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), [`terrainLayout.ts`](../../src/features/journey/terrain/terrainLayout.ts), and [`JourneyPage.tsx`](../../src/features/journey/JourneyPage.tsx).
