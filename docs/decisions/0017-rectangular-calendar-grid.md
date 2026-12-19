---
status: superseded by 0018
date: 2026-12-19
---

# Return the daily work terrain to the rectangular weeks-by-weekdays calendar grid

## Context and Problem Statement

[0013](0013-square-day-grid.md) reshaped Journey's 3D terrain into a near-square grid of consecutive days (19 per row for a year) to make the overview columns larger. In practice, the square shape loses the familiar horizontal calendar silhouette and weekday rhythm of [0009](0009-daily-work-3d-terrain.md) without improving inspection once [0014](0014-score-sections.md) and [0016](0016-selected-section-click-closes.md) added zoomed-in score sections, smooth camera glides, and click-to-zoom-out.

## Decision Drivers

- Preserve the original rectangular weeks-across by Sunday–Saturday-deep calendar shape, month labels, and weekday ticks
- Keep the inspection improvements built on top of 0013: score-coloured submission sections, section tooltips and clicks, smooth camera glides, and zooming back out on clicking the selected section
- Keep days anchored to their weekday row and month column instead of shifting positions each day

## Considered Options

- Return to the rectangular weeks × weekdays calendar layout from 0009 while keeping 0014 and 0016
- Keep the near-square consecutive-day grid from 0013
- Offer a layout toggle between square and rectangular grids

## Decision Outcome

Chosen: **return to the rectangular weeks × weekdays calendar layout from 0009 while keeping 0014 and 0016**. `activityGrid.ts` and `terrainLayout.ts` again pad the window to full Sunday–Saturday weeks (`activityWeeks`, `monthLabels`, `WEEKDAY_ROWS = 7`), and `DailyWorkTerrain.tsx` frames the terrain from the original angled front-right elevation with month labels along the front edge, `Mon`/`Wed`/`Fri` weekday labels on the left, and subdued out-of-range boundary slots.

Everything added after 0013 stays unchanged: splitting the inspected column into score-coloured sections (`0014`), selecting a submission by clicking its section, smooth camera glides without rebuilding the scene, single-submission section tooltips, and zooming back out when clicking the already-selected section (`0016`). A layout toggle was rejected to avoid carrying two framing paths and two mental models for the same view.

### Consequences

- Good: the terrain reads immediately as a year-long calendar with weeks across and weekdays down, and weekday habits line up across rows.
- Good: columns stay visually defined and easy to inspect once clicked because the camera glides in close to the split score sections.
- Bad: at the overview zoom level, the full-year strip is wider and shorter on screen than a square grid.

### Confirmation

`src/features/journey/activityGrid.test.ts` checks Sunday–Saturday week padding and month labels; `src/features/journey/terrain/terrainLayout.test.ts` checks the weeks × weekdays grid alongside `scoreBucket`, `sectionAt`, and `sectionFraction`; `src/features/journey/terrain/DailyWorkTerrain.test.tsx` checks the 52-week framing, weekday labels, out-of-range slots, score sections, smooth camera glide, section clicks, and zoom-out behaviour.

## More Information

[`activityGrid.ts`](../../src/features/journey/activityGrid.ts), [`terrainLayout.ts`](../../src/features/journey/terrain/terrainLayout.ts), [`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), [0009](0009-daily-work-3d-terrain.md), [0013](0013-square-day-grid.md), [0014](0014-score-sections.md) and [0016](0016-selected-section-click-closes.md).
