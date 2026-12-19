---
status: accepted
date: 2026-12-19
---

# Clicking a section selects its submission, and clicking the selected one zooms back out

## Context and Problem Statement

[0015](0015-section-click-selects.md) made every click on the open column select a submission, so the terrain itself had no way back to the whole grid. Leaving the zoomed-in view meant reaching for the inspector's close button or Escape.

## Decision Drivers

- Let the pointer stay on the terrain both to open a day and to leave it
- Keep selecting a submission a single click
- Don't let a double-click open a day and close it at once

## Considered Options

- Close when the section that is already selected is clicked
- Close when empty floor or background is clicked
- Add a zoom-out button to the terrain

## Decision Outcome

Chosen: **close when the section that is already selected is clicked**. It doesn't matter how long ago it was selected, or whether a section click, a pill or opening the day selected it: the beacon marks the selected section, and clicking there closes the day with the usual half-second glide. On a day with one submission, that means clicking the column again.

0015 rejected this because a stray double-click would close the day. Instead, a click on the selected section is ignored while the camera is still gliding in.

Clicking the background was rejected because it is easy to do by accident, such as at the end of a short drag.

The rest of 0015 still holds: the inspector owns the selection, and the terrain passes it the clicked submission through `sectionPick`.

Hovering a section describes that submission alone (date, score and algorithm), because a section now acts as one submission. Other columns still describe their whole day.

### Consequences

- Good: a day can be opened, read and closed without leaving the terrain.
- Good: the close button, Escape, and Enter on the focused terrain work as before.
- Bad: the first submission is selected when a day opens, so clicking its section closes the day instead of selecting it.

### Confirmation

`src/features/journey/terrain/DailyWorkTerrain.test.tsx` checks selecting, closing on the selected section, the tooltip, and that a click during the glide in is ignored. `src/features/journey/terrain/terrainLayout.test.ts` checks that the selected section is recovered for every submission.

## More Information

[`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), [`terrainLayout.ts`](../../src/features/journey/terrain/terrainLayout.ts), [0014](0014-score-sections.md) and [0015](0015-section-click-selects.md).
