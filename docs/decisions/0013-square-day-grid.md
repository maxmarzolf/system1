---
status: superseded by 0017
date: 2026-12-19
---

# Lay the daily work terrain out as a square of consecutive days

## Context and Problem Statement

[0009](0009-daily-work-3d-terrain.md) put Journey's terrain on a calendar grid: 53 weeks across, seven weekdays deep. At the top of a full-viewport page that is a thin strip, more than seven times as wide as it is deep. The camera has to back away until the width fits, so the columns are small and most of the screen is empty.

## Decision Drivers

- Fill and centre the screen, so columns are large enough to read and click
- Keep the days in an order that can be followed without a calendar
- Keep what 0009 chose for the columns: one per practised day, with its height and colour from the submission count

## Considered Options

- Consecutive days in rows of 15 to 20, using the length closest to a square
- Keep weeks by weekdays, and zoom or pan along the strip
- Separate blocks of days for each month

## Decision Outcome

Chosen: **consecutive days in rows of 15 to 20**. The oldest day is at the top left and the latest is last. Nothing is skipped at a week or month boundary. `rowDays` in `terrainLayout.ts` picks the row length from the number of days: a year gives 19 per row and 20 rows. The camera looks from higher up and nearly head-on, so the grid reads as a square.

A position no longer says which month or weekday it is. Each row is labelled with its first date, alternate months have a tinted floor, and hovering a day still names its weekday.

This replaces 0009's layout. Its other choices still hold: a daily work terrain instead of a competency one, no view picker, and square-root column heights.

### Consequences

- Good: the terrain is centred and its columns are larger at the same window size.
- Good: the layout follows the number of days, so another window length needs no layout change.
- Bad: weekday habits, such as never practising on Sundays, no longer show as a line of empty squares.
- Bad: the window moves forward each day, so a day's square shifts by one every day.

### Confirmation

`src/features/journey/terrain/terrainLayout.test.ts` checks the row length, the order, and that month changes skip nothing. `src/features/journey/terrain/DailyWorkTerrain.test.tsx` checks that a year fits the view with the first day at the top left.

## More Information

[`terrainLayout.ts`](../../src/features/journey/terrain/terrainLayout.ts), [`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx) and [0009](0009-daily-work-3d-terrain.md).
