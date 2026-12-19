# Frontend

A React 19 + TypeScript app built with Vite (`src/`). It talks to the backend only through `/api` (proxied to port 3001 in development). For how requests move through the backend, see [data-flow.md](data-flow.md).

## Pages

Routes are defined in `src/app/routes.tsx`; every page shares `TopNav` (the active page gets an underline). The navbar order lives in `src/app/navPages.ts`: Practice, Journey, Tune, Admin. Cmd/Ctrl + A or D moves left or right through that order and wraps at either end (`usePageHotkeys`). Cmd/Ctrl + Enter starts an adaptive Flow at Coach's recommended modality from any other page. `PageSweep` draws a faint sweep across the window in the direction of travel.

| Route | Component | What it does |
|---|---|---|
| `/` | `features/journey/JourneyPage.tsx` | Journey, the home page: a single full-viewport 3D daily work terrain (weeks across, Sunday–Saturday deep by default, or a near-square grid of consecutive days from Admin → Settings; extruded column height and colour = submission count on a damped square-root scale, orbitable). The bottom-left dock offers a live **Competency** status pill (overall score, trend, free-fall `!` alert) and an algorithm **Filter** popover that smoothly resizes columns. Clicking any practised column locks onto it with a half-second camera glide, splits it into one equal section per submission (first on top, coloured by overall score in steps of ten, grey when unscored) while the other columns fade (hovering a section shows its submission's date, score and algorithm; clicking it selects that submission, as its pill in the drawer does; clicking the selected section zooms back out), and adds a 3D scan-ring beacon on the selected submission's section, real-time 3D-to-2D SVG tether, and a floating frosted HUD drawer (`TerrainInspector`) showing that day's submissions across `Summary`, `Signals`, and `Model calls` tabs. Clicking the **Competency** pill glides the terrain left and opens the frosted **Competency** HUD (`CompetencyHud`): an **Overall** summary (average competency, week-trend chip — Improving, Maintaining or Regressing — and full history graph), then a weakest-first list with standing chips (Learn / Review / Strong / Not started), free-fall `!` flags, 30-day sparklines, inline 3D filter toggles, `Practise` buttons, and expandable detail rows (history graph, clickable heat strip that jumps directly into that day's tethered Submission HUD, and strongest/weakest signals) |
| `/practice` | `features/practice/PracticePage.tsx` | The practice screen: always starts an adaptive Flow at Coach's recommended modality on every entry (navbar, `Cmd/Ctrl + Enter`, `Cmd/Ctrl + A/D`, Tune's Start Flow, Journey's `Practise` links, or direct URL). The card is flat (no frame, header or Previous/Next buttons; its title shows as "TOPIC: …" under the Question or Prompt label) and has no toolbar: Cmd/Ctrl + double arrows switches modalities inside the active Flow — Total Recall (↑), Microdrill (←), Ghost (→), or MCQ (↓) — and the navbar shows the current stage |
| `/tune` | `features/tune/TunePage.tsx` | Personal preferences (random deck pool, code editor, AI completion, hotkeys), stored in the browser and saved as you change them. Links to Admin → Settings for everything server-side |
| `/admin` | `features/admin/AdminPage.tsx` | Grading and generation configuration: a rail of modalities (MCQ, Total Recall, Ghost, Microdrill, Ladder), each with its correctness question, signals by scope, history and Try; plus **Settings** (grading, generation, practice, journey). Practice settings include the Total Recall ghost script switch, which hides inline code suggestions while leaving live coaching on; Journey settings choose between the rectangular weekly calendar terrain and the near-square consecutive-day grid. See [grading.md](grading.md) |

`/coach-tuning` and `/submission-tuning` redirect to `/tune`; the old `/practice-history` redirects to `/`.

The practice screen reads its starting deck from the URL:

| Parameter | Effect |
|---|---|
| none | 10 randomly ordered eligible catalog cards (`/api/coach/problem-drills?count=10`); Tune can limit the pool to selected core algorithm families, excluding Meta |
| `focusPattern=<slug>` | That algorithm's core cards (from Journey's Practise buttons) |
| `focusTag=<tag>` | Cards with that tag |
| `playlist=<slug>` | A playlist: static decks load from the catalog; other playlists stream generated cards, with a single non-streaming request as the fallback |

## Source layout

The code is organized by feature: each page owns a folder, and code used by more than one page lives in `shared/`.

```
src/
  main.tsx        mounts the providers and the router
  app/            the shell: routes.tsx, navPages, TopNav, page hotkeys and sweep, theme, and styles/ (global CSS)
  api/            the typed API client (client.ts) and shared TanStack Query reads (queries.ts)
  shared/
    components/   Icon, IconToggle, Skeleton, InfoTip, settingControls
    evaluation/   the stored evaluation's types and readers, and EvaluationResult (the one result view)
    modality.ts   the modality ids, labels and order (the same ids as the backend)
    lib/          storedSetting, hotkeys, dailyWork, llmProviderDefault
    settings/     codeEditorTuning and practiceDeckTuning browser preferences
    data/         bundled catalogs, used when the API has none
  features/
    practice/     /practice    the practice screen
    journey/      /            the full-viewport 3D daily work terrain with floating Competency and Submission HUDs
    admin/        /admin       signals and settings for every modality
    tune/         /tune        personal preferences
  test/           Vitest setup and helpers
```

Inside a feature:

| Folder | Holds |
|---|---|
| `<Feature>Page.tsx` | The route component. It composes the feature's hooks and components |
| `components/` | Presentational pieces; they take props and fetch nothing |
| `hooks/` | One hook per concern (practice: `useDecks`, `usePracticeSession`, `usePracticeHotkeys`, `usePracticePanels`, `usePracticeFocus`) |
| `lib/` (or `lib.ts`) | Pure logic, unit-tested without rendering (practice: `focus`, `targets`, `cardMeta`, `primaryAction`, `inlineNotes`, `lineReview`, `types`) |
| `api.ts` | The feature's requests (practice: decks and MCQ generation; admin: the signal and settings client) |
| Sub-areas | Practice also has `modalities/` (below), `submission/` (below), `flow/` (browser navigation and the `flow_control` API client) and `editor/` (`RecallCodeEditor`, the CodeMirror editor). Journey has `terrain/` (the three.js 3D daily work terrain; `terrainLayout.ts` places either the weekly calendar grid or the near-square day grid and scales column heights) and `competency/` (the ranked list and each row's expanded detail; `competencyDisplay.ts` only orders, selects and colours server values) |

### Practice modalities

The practice screen mirrors the backend's grading pipeline: every modality submits the same way and shows the same result.

```
features/practice/
  modalities/
    mcq/          MultipleChoicePanel, useMultipleChoiceAttempt, useMultipleChoiceHotkeys, draft.ts
    recall/       RecallPanel, useRecallAttempt, LiveAiCoach, draft.ts   (Total Recall and Ghost)
    microdrill/   MicroDrillCard, MicroDrillEditor, draft.ts
    ladder/       WindowLadderPanel, windowLadderPlan, draft.ts
  submission/     submission.ts (SubmissionDraft → POST /api/attempts), useSubmission (idle → saving → graded / failed)
shared/evaluation/ evaluation.ts (readers), EvaluationResult.tsx (the result view)
```

- A modality's `draft.ts` turns its answer into a `ModalityDraft`: what was answered, the stored item id, timing and modality facts. `PracticePage` adds the flow context and provider, then calls `submitAnswer`.
- `useSubmission` holds one answer's save state and the one failure wording.
- `EvaluationResult` shows any modality's evaluation: verdict, score, who decided, overrides, flags, feedback and signals. Journey's hologram submission inspector uses it too.
- Ghost is Total Recall with the ghost support layer, so it shares the `recall/` module; the server grades it as `ghost-rep`.
- A modality never imports another modality. ESLint enforces this; shared pieces go in `submission/`, `lib/` or `shared/`.

**Where new code goes.** Code for one page goes in that page's feature folder. Once a second feature needs it, it moves to `shared/`. A feature never imports another feature, and `shared/` and `api/` never import `features/` or `app/`; ESLint (`no-restricted-imports` in `eslint.config.js`) enforces both. Use `@/` (= `src/`) for imports across modules and relative paths within one.

**Styles.** `app/styles/index.css` imports `base.css` and the numbered section files in cascade order. Later files refine earlier ones (the practice workbench layer overrides card and editor rules), so add rules to the section they belong to and keep the order.

## State

There is no global store. Server data goes through TanStack Query (`src/api/queries.ts` for shared reads, `practice/hooks/useDecks.ts` for practice decks), so two components asking for the same data make one request. Preferences live in `localStorage`, read through `shared/lib/storedSetting.ts` with a validating loader that falls back to defaults for missing or invalid values:

| Key | Holds |
|---|---|
| `system1-theme` | Light or dark high-contrast theme |
| `system1-code-editor-tuning-v1` | Editor language, IntelliSense, AI completion, style guide, folding, search panel |
| `system1-practice-deck-v1` | Whether unfiltered random decks include only selected core algorithm families, and which families are selected |
| `system1-ladder-v1:<card>:<technique>` | Ladder progress per card |

Specimen style, MCQ set size, the Google playlist order, the Total Recall ghost script switch, Journey's terrain shape and every grading setting are server-side now (Admin → Settings); the practice screen reads them with `usePracticeSettings` (`GET /api/catalog/practice-settings`) and Journey reads its terrain shape with `useJourneySettings` (`GET /api/catalog/journey-settings`).

The Admin page keeps its view in the URL (`?modality=&scope=`, or `?view=settings`), so views can be linked.

## The practice flow

A flow keeps one card as its **anchor** and moves between the four modalities around it. Attempts are tagged with `signals.flow.anchorCardId`. On start and advance, Practice requests `POST /api/coach/flow-control`; the backend reads the anchor's saved submissions and returns the next stage, phase, mastery, and generation context. The browser owns the current screen.

Every entry into `/practice` automatically starts an adaptive flow once the deck and practice settings are ready. Practice shows only the current question; Mod+Shift+Enter submits (and repeats a submitted Ghost rep or revises a missed Recall inside the Flow), while Mod+Enter advances the Flow after any submitted stage.
The double-arrow modality hotkeys always switch modalities inside the active Flow on its anchor card. The next Mod+Enter follows the backend's recommendation again.

- **Adaptive** (`backend/app/services/flow_control.py`):
  - **On a miss** (failed, scored under 65, or missed lines), it remediates: Recall goes to Ghost; Ghost and MCQ go to Microdrill; Microdrill goes back to Recall, so a fresh line-level weakness can be measured.
  - **On a success**, it first proves any modality not yet passed (MCQ, then Microdrill, then Recall), then progresses.
- **Phase:** each step computes a phase from recent scores, streak, missed lines and modality coverage (`establish`, `remediate`, `consolidate`, `challenge` or `mastered`). The phase and a short weakness summary go to MCQ and microdrill generation. Challenge questions may change constraints or edge cases but stay within the anchor card's algorithm.
- **Mastery** needs strong recent scores and passed Recall, MCQ and Microdrill attempts (Ghost only if remediation was needed). Once mastered, the flow moves to the next card in the deck.

## Keyboard shortcuts

Defined once in `shared/lib/hotkeys.ts` and listed on Tune. Mod is ⌘ on macOS and Ctrl elsewhere.

| Keys | Action |
|---|---|
| Mod+A / Mod+D | Move left or right through all navbar pages, wrapping at either end |
| Mod+Enter | From any page outside Practice, jump to Practice (which automatically starts an adaptive Flow) |
| Mod+↑ ↑ / Mod+← ← / Mod+→ → / Mod+↓ ↓ | On Practice, switch to Total Recall / Microdrill / Ghost / MCQ inside the active Flow |
| Mod+Shift+Enter | Submit Recall, Ghost, MCQ or Microdrill, repeat a submitted Ghost rep, or revise a missed Recall |
| A–D / 1–4 | Choose the first to fourth MCQ answer (MCQ only) |
| Mod+I | Reveal feedback after an incorrect MCQ; toggle inline feedback during Total Recall |
| Mod+Enter | On Practice, advance the Flow after any submitted stage (including after repeated Ghost reps), or advance a Ladder rep |
| Mod+L | Toggle AI completion |
| Enter | Next targeted line, during a Ghost Rep |
| Tab / Shift+Tab | Indent or outdent |

## Tests

Vitest with React Testing Library and jsdom. Tests sit next to the code they test (`PracticePage.test.tsx` beside `PracticePage.tsx`); helpers are in `src/test/`.

| Helper | Use |
|---|---|
| `test/setup.ts` | jest-dom matchers, cleanup, and jsdom gaps: `matchMedia`, `ResizeObserver`, and Range geometry for CodeMirror |
| `test/fetch.ts` → `mockFetch(routes)` | Stubs `fetch` by method and URL. Unmatched requests return 404, so a missing mock fails loudly. Supports JSON bodies, computed responses and raw text (server-sent events) |
| `test/app.ts` | Practice screen helpers: drill and MCQ fixtures, `typeCode` (writes into the live CodeMirror view), `pressKey`, `flush` |

Patterns worth reusing:

- **Real CodeMirror runs in jsdom.** Edit it through `EditorView.findFromDOM(...)` and `view.dispatch`.
- **The terrain** swaps `THREE.WebGLRenderer` for a fake and stubs the 2D canvas and `IntersectionObserver`. Scene building, the camera, controls and hover raycasting all run for real.
- **Flow tests** exercise direct stage changes and asynchronous generation of MCQ and Microdrill content.

Coverage floors are set in `vitest.config.ts` (93% of statements). Raise them as coverage grows.
