# System 1

System 1 is a practice app for coding-interview algorithms. You recall code from memory, get graded, and track where you're weak over time.

- **Practice** (`/practice`): always runs as an adaptive **Flow** anchored on the loaded deck (whether opened via `Cmd/Ctrl + Enter`, navbar, `Cmd/Ctrl + A/D`, Tune, Journey's `Practise` buttons, or a direct URL). Cmd/Ctrl + double arrows switches modalities inside the active Flow — Total Recall (↑), Microdrill (←), Ghost (→), or MCQ (↓); `Cmd/Ctrl + Shift + Enter` submits (and repeats submitted Ghost reps or revises a missed Recall); `Cmd/Ctrl + Enter` advances the Flow at Coach's recommended modality. Optional supports: Ghost Reps, Inline notes, AI completion, and a Sliding Window Ladder.
- **Journey** (`/`, the home page): a single full-viewport 3D *daily work terrain* (weeks across, weekdays deep by default, or consecutive days in a near-square grid via Admin → Settings; extruded column height and color showing submissions per day) with floating frosted HUDs for algorithm filtering, live **Competency** (overall score/trend, weakest-first rankings, history graphs, signals, and `Practise` links), and 3D-tethered submission inspection (full stored evaluations and traces on any clicked day).
- **Tune** (`/tune`): personal preferences: choose the core algorithm families in random practice decks, code editor, AI completion, hotkeys.
- **Admin** (`/admin`): configure grading and generation. For each modality, edit the correctness question and the signals Jev uses, and try a draft against a stored item; under Settings, edit grading thresholds, written feedback, code style for generated cards, MCQ models, practice defaults, Total Recall ghost script visibility, and Journey's terrain shape (rectangular vs square).

Grading:

- Every modality is graded the same way by **Jev** ([TypeSafe System One](https://docs.typesafe.ai)). One call asks whether the answer was correct, plus one question per signal defined in `/admin`.
- Code is never run. Empty, unparsable or return-less code is incorrect whatever Jev says. If Jev is unavailable, an exact check decides.
- Ghost reps are checked exactly, with no Jev call.
- An optional LLM step writes coaching text from Jev's results and never changes the grade.
- See [docs/grading.md](docs/grading.md).

## Stack

| Layer | Technology | Port |
|---|---|---|
| Frontend | React 19, Vite, TypeScript, react-router, CodeMirror, three.js | 5173 |
| Backend | Python 3.12, FastAPI, asyncpg (raw SQL) | 3001 |
| Database | PostgreSQL 16 | 5433 on the host, 5432 in Docker |
| Runtime | Docker Compose (`flashcard-postgres`, `flashcard-backend`, `flashcard-frontend`) | n/a |

## Getting started

```bash
npm install
```

```bash
docker compose up -d --build
```

Open http://localhost:5173 (Journey; press Enter to start practicing). Or run the Vite dev server yourself (`npm run dev:client`) against the containers.

For pgAdmin, register the database with host `127.0.0.1`, port `5433`, database `flashcard_db`, username `flashcard_user`, and password `flashcard_password`. Port 5432 on the host may belong to a separate local PostgreSQL installation.

Configuration lives in `backend/.env` (gitignored). The backend reads it only when the container is **created**, so after editing it run `docker compose up -d backend`, not `restart`.

| Variable | Purpose |
|---|---|
| `TYPESAFE_API_KEY` | Jev, for grading every modality. Without it, grading falls back to the exact checks (the answer key for MCQs, a structural match for code) and flags the evaluation. |
| `JEV_MODEL` | Pinned Jev model (default `jev-1.13.0`). Also `TYPESAFE_BASE_URL`, `JEV_TIMEOUT_SECONDS`, `JEV_ENABLED`. |
| `LLM_DEFAULT` | Default coach provider: `openai`, `claude` or `gemma`. |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `COACH_GEMMA_API_KEY` | Provider keys (each also has a `COACH_*` alias). |
| `COACH_OPENAI_MODEL`, `COACH_ANTHROPIC_MODEL`, `COACH_GEMMA_MODEL` | Provider models; `*_BASE_URL` overrides exist too. |
| `COACH_MCQ_ANTHROPIC_MODEL`, `COACH_MCQ_OPENAI_MODEL`, `COACH_MCQ_GEMMA_MODEL` | Default models for MCQ generation only (default `claude-haiku-4-5` for Claude; empty uses the provider model). Admin → Settings → Generation overrides them. An unavailable model falls back to the provider model. |
| `COACH_LIVE_MODEL` | OpenAI model for live recall coaching (default `gpt-6-astra`). |
| `COACH_GENERATOR_*` | Question generation: the timeout for MCQs and recall cards, and the temperature and prompt length for recall cards. |
| `ADMIN_RESET_TOKEN` | Confirmation token for `npm run reset:practice-history`. |

AI Completion also opens a live coaching WebSocket while a recall answer is being typed or reviewed after submission. The browser connects to `/api/coach/live-coaching`; the backend uses `COACH_OPENAI_API_KEY` (or `OPENAI_API_KEY`). The coaching prompt is in `backend/app/services/live_coach_service.py`, and the panel is in `src/LiveAiCoach.tsx`.

## How it fits together

```
React pages ──► FastAPI endpoints ──► services ──► domain / core ──► repositories ──► Postgres
                                         │
                                         ├──► Jev (grading, /admin "Try it")
                                         └──► LLM providers (question generation, feedback)
```

- Every answer goes to `POST /api/attempts`, and **one grading pipeline** handles every modality. Only the per-modality context builder (which loads the stored item) and the modality's signals differ. The result is stored as one `submission` row.
- **Signals and settings live in the database** and are read on every submission, so a save in `/admin` applies to the next answer with no restart. Signals are archived, never deleted; every change is versioned and logged.
- **Default signals** are defined in `backend/app/core/signals/` and seeded from there; after that, `/admin` owns them.
- **Generated questions** (recall cards, MCQs, microdrills, Ladder rungs) each have one generator in `backend/app/core/generator/`, all built on one base class. See [Generating questions](docs/backend-architecture.md#generating-questions).
- The schema is managed by **Alembic** with raw-SQL revisions in `backend/app/migrations/versions/`. The backend runs `alembic upgrade head` at startup (under a Postgres advisory lock), then seeds the catalog only when its code changed (a hash in `seed_state`). New schema change: `cd backend && alembic revision -m "..." --rev-id <next>`, then restart or `alembic upgrade head`. Details in [docs/database-schema.md](docs/database-schema.md#migrations).

Docs ([index](docs/README.md)):

| Doc | What it covers |
|---|---|
| [docs/grading.md](docs/grading.md) | How answers are graded, without reading the code |
| [docs/data-flow.md](docs/data-flow.md) | Diagrams of every flow: practice, grading with Jev, review, `/admin` |
| [docs/backend-architecture.md](docs/backend-architecture.md) | Layers and enforced rules, where new code goes, module map, request paths |
| [docs/frontend.md](docs/frontend.md) | Pages, URL parameters, stored settings, the practice flow engine, test helpers |
| [docs/database-schema.md](docs/database-schema.md) | ER diagram, content rules, what a stored evaluation holds |
| [docs/decisions/](docs/decisions/README.md) | Why each design was chosen, one record per decision |
| [docs/history.md](docs/history.md) | Major changes before the decision records began, and what they replaced |

### Backend layering rules

`endpoints → services → domain → core → contracts`, with SQL only in `repositories/`. The [import-linter](https://import-linter.readthedocs.io/) contracts in `backend/.importlinter` enforce this in CI and in pytest. [docs/backend-architecture.md](docs/backend-architecture.md) lists the rules and says where new code goes.

### Key modules

| Path | Role |
|---|---|
| `backend/app/core/jev/` | Jev REST client (`POST /v1/systemone`) |
| `backend/app/core/signals/` | Signal plug-ins: Jev questions built from DB rows; deterministic signals (e.g. `completionTime`) registered in code; each modality's defaults |
| `backend/app/services/evaluation/` | The grading pipeline: context builders, Jev passes, verdict, feedback |
| `backend/app/services/signal_registry_service.py` | Loads a modality's active spec for an algorithm; seeds defaults (insert-if-missing) |
| `backend/app/services/signal_admin_service.py`, `app_settings_service.py` | `/admin`: signals per modality (list, create, edit, archive, restore, try) and settings |
| `backend/app/contracts/` | Shapes shared across layers, including the versioned `Evaluation` |
| `backend/app/services/read_models/` | Journey: daily activity, submissions and competency |
| `src/api/` | The typed API client: `client.ts` (openapi-fetch typed from the generated `schema.d.ts`, one `ApiError` for every error shape) and `queries.ts` (TanStack Query hooks for shared reads) |
| `src/app/` | The shell: routes, TopNav, theme and the global styles (`app/styles/`, imported in cascade order) |
| `src/features/` | One folder per page: `practice/` (the practice screen: `modalities/`, `submission/`, flow and editor), `journey/` (incl. the 3D daily work terrain), `admin/`, `tune/` |
| `src/shared/` | Components, helpers, settings and catalogs used by more than one page |

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Health check |
| POST | `/api/attempts` | Submit an answer; returns the evaluation |
| GET | `/api/skill-map`, `/api/skill-map-overview?historyDays=&tz=` | Algorithm catalog; the 3D daily work terrain's algorithms and activity |
| GET | `/api/history/submissions?date=&algorithm=&tz=`, `/api/history/competency?tz=` | Submissions for a day, algorithms over the last year, or both; competency per algorithm per day |
| GET | `/api/catalog/playlists`, `/api/catalog/signal-specs` | Playlists; recall signal specs |
| GET | `/api/coach/problem-drills[/{algorithm}]`, `/api/coach/playlist-drills/{slug}` | Catalog drills |
| POST | `/api/coach/skill-map-drills[-stream]`, `/api/coach/multiple-choice-drills`, `/api/coach/micro-drill` | Generated drills |
| POST | `/api/coach/sliding-window-ladder` | Follow-up drills |
| POST | `/api/coach/inline-completion`, `/api/coach/session-plan`, `/api/coach/history`, `/api/coach/flow-control` | Editor suggestions, session plan, practice history, adaptive flow recommendation |
| GET | `/api/coach/provider-default` | Configured coach provider |
| GET, POST | `/api/admin/signals/{modality}` | List or create a modality's signals |
| PUT | `/api/admin/signals/{modality}/{key}`, `/api/admin/signals/{modality}/directive` | Edit a signal; edit the correctness question |
| POST | `/api/admin/signals/{modality}/{key}/archive`, `/restore` | Archive or restore |
| POST, GET | `/api/admin/signals/{modality}/preview`, `/try`, `/samples`, `/revisions/{subject}` | Preview the Jev question; try a draft; sample stored items; change history |
| GET, PUT | `/api/admin/settings`, `/api/admin/settings/{section}` | Read all settings; save one section (`grading`, `generation`, `practice`, `journey`) |
| GET | `/api/catalog/practice-settings` | The practice section, for the practice screen |
| GET | `/api/catalog/journey-settings` | The journey section, for the Journey terrain |
| POST | `/api/admin/reset-practice-history` | Clear submissions and generated problems |

## Testing

Both suites run in CI (`.github/workflows/tests.yml`) and fail if coverage drops below its floor: **90%** for the backend and **93% of statements** for the frontend. Run them before every commit, and add or update a test with every change.

### Frontend: Vitest, React Testing Library, jsdom

```bash
npm test
```

```bash
npm run test:coverage
```

`npm run test:watch` reruns on save. Tests sit next to the code they test; shared helpers are in `src/test/`:

- `mockFetch` stubs the API by route.
- `test/app.ts` has practice-screen helpers: drill fixtures, typing into CodeMirror, hotkeys.

WebGL is replaced with a fake renderer, so the terrain's scene, camera and hover logic run for real without a GPU. The HTML coverage report is written to `coverage/index.html`.

### Backend: pytest

Run from `backend/`. With the Docker Postgres running, point tests at it with `DATABASE_URL`:

```bash
cd backend && DATABASE_URL=postgresql://flashcard_user:flashcard_password@localhost:5433/flashcard_db ../.venv/bin/python -m coverage run -m pytest -q && ../.venv/bin/python -m coverage report
```

Unit tests only (no database):

```bash
cd backend && ../.venv/bin/python -m pytest -q -m "not integration"
```

A live call to Jev (uses `TYPESAFE_API_KEY`):

```bash
cd backend && ../.venv/bin/python -m pytest -q -m jev_live
```

Layer boundaries:

```bash
cd backend && ../.venv/bin/lint-imports
```

After changing a route or response model, export the OpenAPI document, then regenerate the frontend API types (a backend test and CI fail if either is stale):

```bash
.venv/bin/python backend/scripts/export_openapi.py
```

```bash
npm run gen:api
```

Notes:

- LLM and Jev calls are always faked in tests; nothing reaches a provider except `-m jev_live`.
- Integration tests use your local database and restore what they change. They skip when Postgres isn't reachable; CI provides Postgres and fails if any integration test skips.
- `app/core/core_algorithms.py` and `core_meta.py` are excluded from coverage: they are the practice answer bank, read as source text.

## Operations

### Reset practice history

Clears `submission` and generated problems; the seeded catalog stays:

```bash
npm run reset:practice-history
```

### Reinitialize the database

Postgres data is a bind mount at `backend/data/postgres`, so `docker compose down -v` doesn't clear it:

```bash
docker compose down && rm -rf backend/data/postgres && docker compose up -d --build
```

### Troubleshooting

- **Backend unhealthy:** check `docker compose logs backend --tail=300` and `curl -i http://localhost:3001/api/health`. Schema errors on startup usually mean a database that predates the current schema; reinitialize it.
- **A result is flagged "Jev unavailable":** check `TYPESAFE_API_KEY` in `backend/.env`, then `docker compose up -d backend`.
- **Recall feedback unavailable:** check the provider key for `LLM_DEFAULT` and the provider's billing. Anthropic reports exhausted credits as `invalid_request_error`.

## Commits

Claude Code is configured (`.claude/settings.json`) not to add attribution trailers to commits or pull requests.
