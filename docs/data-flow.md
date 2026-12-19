# Data flow

How data moves through System 1: from the practice screen, through the grading pipeline, into Postgres, and back out to the Journey and Admin pages. (Tune only edits personal editor and hotkey preferences stored in the browser.) How grading decides is in [grading.md](grading.md). For the tables themselves, see [database-schema.md](database-schema.md). For the backend's layering rules, see [backend-architecture.md](backend-architecture.md).

## The whole system

```mermaid
flowchart LR
  subgraph Browser["Browser (React + Vite)"]
    Practice["/practice (PracticePage)"]
    Journey["/ (Journey)"]
    Admin["/admin"]
  end

  subgraph API["FastAPI (backend/app)"]
    Coach["/api/coach/*<br/>drill generation, session plan"]
    Attempts["POST /api/attempts"]
    Reads["GET /api/skill-map-overview<br/>/api/history/submissions · /api/history/competency"]
    Catalog["/api/catalog/*"]
    AdminAPI["/api/admin/signals/{modality}*<br/>/api/admin/settings"]
    Pipeline{{"Grading pipeline<br/>(same for every modality)"}}
  end

  subgraph External["External services"]
    LLM["LLM providers<br/>(OpenAI / Anthropic / Gemma)"]
    Jev["Jev · TypeSafe System One<br/>POST /v1/systemone"]
  end

  DB[("Postgres")]

  Practice -->|"fetch drills"| Coach
  Coach -->|"generate cards and MCQs"| LLM
  Coach <-->|"catalog, stored MCQs and exercises"| DB
  Practice -->|"submit answer"| Attempts
  Attempts --> Pipeline
  Pipeline -->|"correctness + signals"| Jev
  Pipeline -->|"written feedback (optional)"| LLM
  Pipeline -->|"submission + evaluation"| DB

  Journey --> Reads
  Reads --> DB
  Admin --> Catalog
  Catalog --> DB
  Admin --> AdminAPI
  AdminAPI <-->|"signals, correctness questions, revisions, settings"| DB
  AdminAPI -->|"Try it (nothing saved)"| Jev
```

There are three loops:

1. **Practice:** fetch a drill, answer it, get graded, and store the result.
2. **Review:** Journey reads stored submissions back as competency, daily activity and each day's evaluations.
3. **Configure:** `/admin` edits every modality's correctness question and signals, and the server-side grading, generation and practice settings. `/tune` adjusts personal editor and hotkey preferences stored in the browser.

## 1. Practice: submitting an answer

Every answer goes to `POST /api/attempts`. `submission_service.create_submission` runs the one grading pipeline (`services/evaluation/pipeline.py`) and stores what it returns. Only the context builder and the signal spec differ by modality.

```mermaid
sequenceDiagram
  autonumber
  participant UI as Practice UI
  participant API as POST /api/attempts
  participant Ctx as Context builder (per modality)
  participant P as Pipeline
  participant Jev
  participant LLM as Feedback LLM
  participant DB as Postgres

  UI->>API: draft → body (answer, modality, tags, elapsedMs, stored item id)
  API->>Ctx: build(body)
  Ctx->>DB: load stored item (mcq_question, problem, microdrill_/ladder_question)
  Ctx-->>P: state, record, exact check, overrides
  P->>DB: load spec (directive + general + algorithm signals)
  P->>Jev: pass 1: correctness + signals
  Jev-->>P: answers
  P->>P: decide (override / deterministic / Jev / fallback)
  P->>Jev: pass 2: needs_correctness signals (if any)
  P->>P: interpret signals, band verdict, rubric
  P->>LLM: write feedback from the results (if enabled)
  P-->>API: EvaluationOutcome(successful, evaluation, record)
  API->>DB: store the question if new (recall/ghost by hash), then INSERT submission (one question FK) + submission_evaluation + submission_signal rows (one transaction)
  API-->>UI: saved row + successful + evaluation
```

| Modality | Graded against | Correctness decided by | Jev calls |
|---|---|---|---|
| `mcq` | stored `mcq_question` | Jev (answer key flags disagreement; fallback) | 1–2 |
| `total-recall` | catalog `recall_question` prompt and target | Jev, after code-check overrides | 1–2 |
| `ghost-rep` | the target typed over | exact typed match (deterministic directive) | 0 |
| `microdrill` | stored `microdrill_question` | Jev, after code-check overrides | 1–2 |
| `ladder` | stored `ladder_question` | Jev, after code-check overrides | 1–2 |

On the frontend every modality hands the same `useSubmission` hook a draft (`features/practice/modalities/*/draft.ts`), and one `EvaluationResult` view shows what comes back. Adding a modality is a context builder, a defaults module and a draft builder: see [grading.md → Adding a modality](grading.md#adding-a-modality).

## 2. Grading with Jev, in detail

All signal definitions live in the database and are read on every submission, for every modality.

```mermaid
flowchart TD
  A["Answer<br/>stored item id + answer + elapsedMs"] --> B["Context builder<br/>state, exact check, overrides"]
  A --> C["Stored problem algorithm slug<br/>or default when unavailable"]
  C --> D["load_spec(modality, slug)"]
  D --> D1[("signal_definition role=correctness<br/>correctness question + source")]
  D --> D2[("signal_definition<br/>active · general + this algorithm")]
  D1 --> E["ModalitySignalSpec<br/>plugins + weights, hashed snapshot"]
  D2 --> E

  B --> G["Pass 1: one batched call<br/>correctness + signals that don't need it"]
  E --> G
  G --> H{"decide"}
  H -->|"override (empty / syntax / no return)"| H1["incorrect"]
  H -->|"deterministic correctness source"| H2["exact check"]
  H -->|"Jev answered"| H3["Jev label"]
  H -->|"Jev unavailable"| H4["exact check, flagged"]
  H1 & H2 & H3 & H4 --> I["Pass 2 (only if needed)<br/>needs_correctness signals"]
  I --> J["Interpret each answer<br/>skip if applies_when doesn't match"]
  J --> V["Band: sound / close (nearMiss ≥ threshold) / needs-work"]
  V --> K["Rubric: dimensions, modifiers,<br/>weighted score, primary failure"]
  K --> F["Feedback LLM (optional)<br/>never changes the grade"]
  F --> L["evaluation<br/>signalResults · correctness · provenance<br/>jevTrace · llmTrace · signalSpecSnapshot"]
  L --> M[("submission_evaluation<br/>+ submission_signal per signal")]
```

**Storing it.** `submission_store.create_attempt` writes everything in one transaction. The context builder's `record` names the question: an MCQ or exercise id, or (recall and ghost) the question exactly as shown, built by `contracts/question_rows.code_question`. `question_repository.link_question` stores a recall or ghost question if its `content_hash` is new (otherwise reuses the row), and stores the browser's copy of an exercise the server never saw. A recall or ghost question records the algorithm the context builder resolved (the source problem's, else the tags'). Then the `submission` row gets exactly one question FK, followed by its evaluation and signal rows. Tags are not stored. The answer's `elapsedMs` is stored only as the value of its `completionTime` signal row (unavailable, with no value, when the client didn't measure it); readers get it back as `elapsed_ms` from `SUBMISSION_WITH_QUESTION`.

Key points:

- **One question per signal.** Each Jev signal becomes one Choice, Score or Noul question. All of them go out in a single `POST /v1/systemone` call.
- **Correctness is a Jev question too**, unless the correctness definition says the modality's own check decides (Ghost). For MCQ the answer key is still checked: disagreement is flagged `answer_key_disagreement`. Low confidence is flagged `low_correctness_confidence`.
- **Code is never run.** Empty, unparsable or return-less code is incorrect whatever Jev says (`deterministic_override`).
- **A second call happens only when needed.** Signals marked `needs_correctness` are asked after correctness is known, with `answeredCorrectly` added to the state.
- **Deterministic signals** (for example `completionTime`, `syntaxValid`) are computed locally and never sent to Jev.
- **Failures degrade, they don't block.** If Jev is down, the exact check decides correctness and the Jev-backed signals are recorded as `unavailable`.
- **Every evaluation is explainable later.** It stores the exact spec snapshot and hash, Jev's request ids, the model and the raw answers.

## 3. Review: Journey

```mermaid
flowchart LR
  DB[("submission<br/>+ its question row")] --> O["read_models.overview<br/>build_skill_map_overview"]
  DB --> HD["get_history_submissions(date, algorithms, tz)"]
  DB --> SH["get_competency_terrain(tz)<br/>one aggregate query"]
  O -->|"/api/skill-map-overview?historyDays&tz"| Grid["Journey: 3D daily work terrain (three.js)"]
  SH -->|"/api/history/competency?tz"| Comp["Journey: Competency HUD<br/>(dock pill, overall, ranked list, expanded history)"]
  HD -->|"/api/history/submissions?date&algorithm&tz"| Day["Journey: Hologram submission HUD<br/>each submission's full evaluation"]
```

- Every reader selects from `question_repository.SUBMISSION_WITH_QUESTION`, which joins each submission to its question table and gives back the expected answer, card snapshot, title and `algorithm_slug`. **Every answer counts toward its question's algorithm** (the grid, the submission list, Competency and the coach all use it); an answer whose question names no algorithm counts nowhere.
- The browser sends its IANA time zone (`tz`), so "today" and day boundaries match what you see.
- The Competency HUD plots competency per algorithm per day. One aggregate query (`attempts_repository.fetch_competency_terrain`) computes all of it from the stored evaluations, not by asking Jev again:
  - each counted submission belongs to its question's algorithm (`algorithm_slug` from the reader join; the daily grid and the submission list use the same column, so every Journey view counts an answer in the same place);
  - a day's competency is the average of every scored rubric entry (dimensions and modifiers, including correctness and speed) from that algorithm's answers, in the viewer's time zone;
  - each day after that without practice carries the last practised day's value, decayed by the *competency decay* setting (default 2%, compounded): `last × (1 − decay)^days since`;
  - each row also carries the last practised day's average, the days since, and a **standing**: `strong` (competency ≥ 70), `learn` (the last practised average was already below 70: never got good) or `review` (it was above 70 and has decayed);
  - `free_fall` is true after more than *free-fall days* (Admin setting, default 10) without practice;
  - rows run from each algorithm's first practice to today.
- `fetch_competency_overall` averages every practised algorithm's competency per day (the terrain query, grouped by day) for the Overall row, with the change since 7 days earlier (`LAG`, or since the first day with less history) and its trend: improving above +2 points, regressing below −2, maintaining otherwise.
- Another aggregate query (`fetch_competency_signals`, sharing the same CTEs) averages each signal per algorithm over all time and returns the 3 strongest and 3 weakest; with fewer than 6 signals they are split between the two sides, never repeated.
- The response also lists known algorithms with no answers (`unpractised`). The browser only draws all of it: the Overall row and the ranked list with its expanded rows read this one response.
- The 3D daily work terrain reads `/api/skill-map-overview`, extruding each practised day into a column whose height (on a damped square-root curve) and color reflect submission count. Filtering by algorithm animates each column to its matching submission count (flattening non-matching days).
- Clicking a column (or a practised day inside an expanded Competency row) opens `TerrainInspector`, a floating HUD drawer tethered to the 3D column that reads `/api/history/submissions` and renders the stored evaluation (`SubmissionSignalDetails.tsx`) and traces (`ModelCallDetails.tsx`).

## 4. Configure: signals and settings in /admin

```mermaid
sequenceDiagram
  autonumber
  participant Admin as /admin
  participant API as /api/admin/signals/{modality}
  participant Rules as signal_definition_rules
  participant DB as Postgres
  participant Jev

  Admin->>API: GET (catalog: directive, signals, algorithms, implementations)
  API->>DB: read definitions (correctness row = directive)
  API-->>Admin: signals with Jev question preview and weight share

  Admin->>API: POST "try" (draft, stored item id, answer)
  API->>Rules: validate draft
  API->>Jev: one question, a real stored item of the modality
  Jev-->>Admin: raw answer + interpreted score (nothing saved)

  Admin->>API: PUT /signals/{key} (draft, version)
  API->>Rules: validate (422 with field errors)
  API->>DB: UPDATE … WHERE version = $v (409 if stale)
  API->>DB: INSERT signal_definition_version (the new content)
  API->>DB: INSERT signal_definition_revision
  API-->>Admin: saved signal
  Note over DB: The next submission in that modality reads the new definition.
```

Settings (`GET/PUT /api/admin/settings/{section}`) work the same way: one versioned `app_setting` row per section, 422 with field errors, 409 if stale. The pipeline and generators read them on each request; the practice screen reads its section from `/api/catalog/practice-settings` and Journey reads its section from `/api/catalog/journey-settings`.

## Drill generation (for completeness)

Practice cards come from `/api/coach/*`:

- Catalog drills (`problem-drills`, `playlist-drills`) are read straight from the seeded catalog.
- Generated drills (`skill-map-drills`, `skill-map-drills-stream`, `micro-drill`, `multiple-choice-drills`) call the configured LLM provider. Recall cards are stored in `recall_question` before they are served. Generated MCQs are stored in `mcq_question` (with the algorithm their tags name), deduplicated by fingerprint, so an MCQ answer always has a stored answer key to check against. Microdrills and Ladder rungs are stored in `microdrill_question` and `ladder_question`, and their answers are graded against the stored copy.
