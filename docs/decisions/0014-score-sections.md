---
status: accepted
date: 2026-12-19
---

# Split the inspected column into sections coloured by score

## Context and Problem Statement

Clicking a column in Journey's terrain opens the submission inspector ([0010](0010-hologram-hud-submission-inspector.md)), but the column itself showed only how many submissions the day had. Seeing how they went meant stepping through the inspector one at a time.

## Decision Drivers

- Show a whole day's results at a glance, in the terrain
- Use few enough colours to tell apart, with meanings the page already uses
- Leave the inspector and the Competency HUD as they are

## Considered Options

- One equal section per submission, coloured by its score in steps of ten
- One equal section per submission, coloured by algorithm
- Sections sized by score or by time spent

## Decision Outcome

Chosen: **one equal section per submission, coloured by score in steps of ten**. Colouring by algorithm needs 18 colours, too many to tell apart, and a legend to read them.

- **Score:** the submission's stored overall score, rounded down to 0, 10 … 100 (`scoreBucket`). Only a perfect score is 100.
- **Colour:** error at 0, warning at 50 and accent at 100, the scale the Competency HUD uses. There is no legend.
- **No score:** grey. Many older submissions were never scored, and a colour guessed from pass or miss would look like a real score.
- **Order:** the first submission is on top, as in the inspector's list. The beacon sits on the middle of the selected submission's section (`sectionFraction`).
- **Other columns:** they fade while one is split, because their colours mean submission count and not score.

The terrain reads the scores through the same `useHistorySubmissions` query as the inspector, so one request serves both and the inspector needs no new props.

### Consequences

- Good: a day's good and bad answers are visible without opening each one.
- Good: no backend change and no extra request.
- Bad: the same warm colours mean a busy day on a whole column and a low score on a split one.
- Bad: a day with only unscored submissions is a plain grey stack.
- Bad: `sectionFraction` reverses the positions the inspector reports through `onSliceChange`, so the two must change together.

### Confirmation

`src/features/journey/terrain/DailyWorkTerrain.test.tsx` checks the equal sections, their colours, the single request, that the beacon lands in each selected submission's section, and that closing restores the column. `src/features/journey/terrain/terrainLayout.test.ts` checks the buckets.

## More Information

[`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), [`terrainLayout.ts`](../../src/features/journey/terrain/terrainLayout.ts) and [0010](0010-hologram-hud-submission-inspector.md).
