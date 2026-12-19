---
status: superseded by 0016
date: 2026-12-19
---

# Clicking a section of the inspected column selects its submission

## Context and Problem Statement

[0014](0014-score-sections.md) splits the inspected column into one section per submission. Seeing a red section invites a click, but only the inspector's pills could choose a submission, and clicking the open column closed it.

## Decision Drivers

- Let the column and the inspector's pills choose a submission equally well
- Keep one owner for which submission is selected
- Leave the inspector looking and working as it does

## Considered Options

- Pass the clicked submission to the inspector, which keeps owning the selection
- Move the selection up into `DailyWorkTerrain`, and pass it down with a setter
- Select on the first click, and close when the selected section is clicked again

## Decision Outcome

Chosen: **pass the clicked submission to the inspector**. `DailyWorkTerrain` sends an optional `sectionPick` holding the submission's id, and `TerrainInspector` treats it like a click on that submission's pill: it selects it, returns to `Summary` and scrolls the pill into view. Each click sends a new object, so clicking the same section again works after a pill was used.

A click on the open column therefore never closes it. The close button, Escape, and Enter on the focused terrain still do. Closing on a second click was rejected because a stray double-click would close the day.

### Consequences

- Good: a low score can be opened straight from the column.
- Good: the selection still lives in one place, and the inspector works without the new prop.
- Bad: clicking the open column is no longer a way to close it, including on days with one submission.

### Confirmation

`src/features/journey/terrain/DailyWorkTerrain.test.tsx` checks that clicking a section selects its submission, keeps the day open and works alongside the pills.

## More Information

[`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), [`TerrainInspector.tsx`](../../src/features/journey/terrain/TerrainInspector.tsx), [0010](0010-hologram-hud-submission-inspector.md) and [0014](0014-score-sections.md).
