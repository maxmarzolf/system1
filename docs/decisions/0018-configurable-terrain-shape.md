---
status: accepted
date: 2026-12-19
---

# Make Journey's terrain shape (rectangular or square) an Admin setting

## Context and Problem Statement

[0017](0017-rectangular-calendar-grid.md) returned Journey's 3D terrain to the rectangular weeks × weekdays calendar grid of [0009](0009-daily-work-3d-terrain.md) and rejected a layout toggle, while keeping the score-coloured sections ([0014](0014-score-sections.md)) and click-to-select / click-selected-to-zoom-out interactions ([0016](0016-selected-section-click-closes.md)). Both overview shapes have clear trade-offs: the rectangular strip preserves weekday rows and month columns, while the near-square grid of [0013](0013-square-day-grid.md) fills the screen with larger columns. Being able to switch between them from Admin settings lets the rectangular shape stay the default without throwing away the square view.

## Decision Drivers

- Keep the rectangular weeks × weekdays calendar grid as the default shape
- Let the user switch between `rectangular` and `square` from `/admin` Settings alongside the other server-side app settings
- Keep every inspection feature (score sections, section tooltips and clicks, smooth camera glides, zoom-out on clicking the selected section) identical across both shapes
- Avoid adding a new database migration or a control inside Journey's floating HUD

## Considered Options

- Add a `journey` section (`terrainShape: "rectangular" | "square"`) to server-side Admin settings (`app_setting`) and serve it via `GET /api/catalog/journey-settings`
- Store the shape in browser `localStorage` on `/tune`
- Add an inline toggle button inside Journey's 3D HUD dock

## Decision Outcome

Chosen: **add a `journey` section (`terrainShape: "rectangular" | "square"`) to server-side Admin settings and serve it via `GET /api/catalog/journey-settings`**. `app_settings_service.py` registers `JourneySettingsModel` under `"journey"` (default `"rectangular"`), which stores cleanly as a versioned JSON row in the existing `app_setting` table with no migration. `SettingsView.tsx` renders a **Journey** section with a `Terrain shape` selector, and saving updates TanStack Query's `journeySettings` cache immediately so returning to `/` switches shape without a reload.

`dailyWorkTerrainLayout(activity, shape)` and `DailyWorkTerrain` switch only the floor grid, axis labels, and overview framing between `rectangular` and `square`; the column rendering, score sections, raycasting, camera glides, and HUD drawers are shared unchanged. Putting the setting in Admin rather than Journey's HUD keeps the 3D stage uncluttered and matches where the other Journey parameters (`competencyDecayPerDay`, `competencyFreeFallDays`) already live.

### Consequences

- Good: rectangular remains the default while square is one setting away in Admin → Settings.
- Good: zero schema migration and zero duplication of inspection, section-splitting, or glide logic.
- Bad: `terrainLayout.ts` and `DailyWorkTerrain.tsx` carry two overview framing and axis-label branches that must both stay tested.

### Confirmation

`backend/tests/test_app_settings.py` checks default loading, validation, saving, and `GET /api/catalog/journey-settings`; `src/features/admin/AdminPage.test.tsx` checks editing and saving `Terrain shape` and immediate cache propagation; `src/features/journey/terrain/terrainLayout.test.ts`, `DailyWorkTerrain.test.tsx`, and `JourneyPage.test.tsx` check both shapes and the fallback to rectangular.

## More Information

[`app_settings_service.py`](../../backend/app/services/app_settings_service.py), [`catalog.py`](../../backend/app/endpoints/catalog.py), [`SettingsView.tsx`](../../src/features/admin/components/SettingsView.tsx), [`terrainLayout.ts`](../../src/features/journey/terrain/terrainLayout.ts), [`DailyWorkTerrain.tsx`](../../src/features/journey/terrain/DailyWorkTerrain.tsx), [`JourneyPage.tsx`](../../src/features/journey/JourneyPage.tsx), [0013](0013-square-day-grid.md) and [0017](0017-rectangular-calendar-grid.md).
