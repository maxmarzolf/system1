# Backend architecture

The backend is a FastAPI app in `backend/app/`. This doc covers how the code is layered, where each kind of code goes, and the request paths through it. For diagrams of the same paths, see [data-flow.md](data-flow.md). For the tables, see [database-schema.md](database-schema.md).

## Layers

```
endpoints ──► services ──► domain ──► core ──► contracts
                 │
                 └──► repositories ──► db (pool) ──► Postgres
```

| Layer | Folder | Owns | Must not import |
|---|---|---|---|
| Endpoints | `app/endpoints/` | HTTP binding: parse the request, call one service, wrap streams in `StreamingResponse` | `app.core`, `app.repositories`, `app.database` |
| Services | `app/services/` | Use cases: orchestration, calling Jev and LLM providers, deciding what to persist, read models | `fastapi`, `starlette`, endpoints, `app.api_schemas`, `app.database` |
| Domain | `app/domain/` | Pure decisions: rubric summaries, signal validation, readiness, coaching context | services, repositories, `app.models`, `fastapi` |
| Core | `app/core/` | Engines and catalogs: the Jev client, signal plug-ins, code checks, the feedback writer, the LLM client, drill generator, taxonomy, seeded content | domain, services, repositories, `app.models`, `fastapi` |
| Contracts | `app/contracts/` | Shapes shared across layers: the `Evaluation` model, `EvaluationOutcome`, `LlmUnavailableError`, coaching request models | anything else in `app` |
| Repositories | `app/repositories/` | All SQL, and shaping rows into typed dicts | services, endpoints, domain, core, `app.models` |

Top-level modules:

- `app/main.py`: the app factory and composition root. It registers each modality's grading context builder and the error handlers.
- `app/database.py`: boot. It opens the pool, then runs migrations and seeding under an advisory lock.
- `app/db.py`: the asyncpg pool, the only database module repositories import.
- `app/config.py`: settings from the environment.
- `app/models.py`: request models. It re-exports the coaching models from `app/contracts/coaching.py`.
- `app/api_schemas.py`: response models.

**Enforced by import-linter.** The contracts in [`backend/.importlinter`](../backend/.importlinter) encode the table above, including transitive imports. Run `lint-imports` from `backend/`. CI runs it, and `tests/test_architecture_boundaries.py` runs the same contracts, so a plain `pytest` catches a violation too.

**Errors.** Services and core raise `LlmUnavailableError` (from `app/contracts/errors.py`) when a provider can't answer. `app/endpoints/errors.py` maps it to one 503 shape, `{code, message, provider, providerLabel, apiErrorCode}`. A `GenerationError` (a question that couldn't be generated) becomes a 503 with its message. Nothing below the endpoints imports `HTTPException`.

## Where code goes

- **A new endpoint:**
  - a thin handler in `app/endpoints/`;
  - its request model in `app/models.py`;
  - its response model in `app/api_schemas.py`, set as the route's `response_model`;
  - the logic in a service.

  Then run `python backend/scripts/export_openapi.py` and `npm run gen:api` to regenerate `src/api/openapi.json` and `src/api/schema.d.ts`. A backend test and CI fail if either is stale.
- **SQL:** a function in the relevant repository. Its row type goes in `app/repositories/types.py`.
- **A payload passed between services** (callbacks, summaries, drill payloads): a `TypedDict` in `app/services/contracts.py`.
- **A shape that crosses layers** (core, domain and services all read it): a Pydantic model or dataclass in `app/contracts/`.
- **A new submission modality:** a defaults module in `app/core/signals/` and a `ContextBuilder` in `app/services/evaluation/contexts/`, registered in `register_default_context_builders`. The pipeline does the rest. Steps are in [grading.md → Adding a modality](grading.md#adding-a-modality).
- **A new deterministic signal:** a `DeterministicSignal` registered in `app/core/signals/deterministic.py`. It then appears as an implementation in `/admin` for every modality.
- **A new Jev signal, for any modality or algorithm:** no code. Create it in `/admin`.
- **A new grading, generation or practice setting:** a field on the section's Pydantic model in `services/app_settings_service.py`, and a control in `features/admin/components/SettingsView.tsx`.
- **A new generated question type:** a `QuestionGenerator` subclass. See [Generating questions](#generating-questions).
- **Slugs, tag aliases, tag → algorithm mapping:** `app/core/taxonomy.py`. Don't write another slugify.
- **An LLM call:** use `app/core/llm.py`:
  - `complete_json` raises `LlmUnavailableError`;
  - `call_llm_json` returns `None` on failure;
  - `call_llm_json_for_submission` returns an error tuple.

  Call `require_available_provider` first when the feature can't work without a model.
- **Schema changes:** a new Alembic revision in `app/migrations/versions/` (`cd backend && alembic revision -m "..." --rev-id <next>`).
  - Write it as raw SQL with `execute_script()`, safe to run on a database that already has the change.
  - Startup applies it (`alembic upgrade head`).
  - Never edit an applied revision. One-time data fixes are revisions too.

  See [database-schema.md → Migrations](database-schema.md#migrations).

## Module map

| Area | Modules |
|---|---|
| Contracts | `contracts/evaluation.py` (`Evaluation`, builders, `from_stored`/`to_stored`), `contracts/submission.py` (`SubmissionRecord`, `EvaluationOutcome`), `contracts/errors.py`, `contracts/coaching.py`, `contracts/coerce.py`, `contracts/catalog_ids.py` |
| Submissions | `services/submission_service.py` (runs the pipeline, captures LLM traces), `services/submission_store.py` (validates the `Evaluation` and writes the row) |
| Read models | `services/read_models/overview.py` (daily work activity, skill map), `services/read_models/history.py` (submissions by day and algorithm, competency), `services/read_models/common.py`, `domain/readiness.py`, `domain/rubric_summary.py` |
| Grading (every modality) | `services/evaluation/` (`pipeline`, `context`, `contexts/{mcq,code}`, `jev`, `verdict`, `feedback`), `core/jev/client.py`, `services/jev_gateway.py`, `core/signals/` (`base`, `definitions`, `deterministic`, `spec`, `seed`, `defaults`, one module per modality), `core/code_checks.py`, `core/feedback_writer.py`, `services/signal_registry_service.py`, `domain/feedback_builder.py`. See [grading.md](grading.md) |
| `/admin` | `services/signal_admin_service.py`, `services/app_settings_service.py`, `domain/signal_definition_rules.py`, `repositories/signal_definition_repository.py`, `repositories/app_setting_repository.py`, `endpoints/admin.py` |
| Questions | `contracts/question_rows.py` (question tables per modality, `CodeQuestion` and its content hash), `repositories/question_repository.py` (`SUBMISSION_WITH_QUESTION` reader join, `link_question` on write), `repositories/exercise_repository.py` (`microdrill_question` / `ladder_question`, written when generated), `repositories/multiple_choice_repository.py` (`mcq_question`) |
| Drills | `core/generator/`, one module per generated question type: `recall` (total recall cards; helpers `prompts`, `inline_notes`, `code_style`, `text`), `mcq`, `microdrill`, `ladder`, on the shared `base`, `prompt` and `inputs`. See [Generating questions](#generating-questions). The services store and serve them: `services/question_generation.py` (provider choice), `services/recall_service.py`, `services/multiple_choice_service.py`, `services/micro_drill_service.py`, `services/sliding_window_ladder_service.py`. Also `services/problem_practice_service.py` (catalog drills) and `services/inline_completion_service.py` |
| Coach orchestration | `services/coach_orchestration_service.py` serves the default provider and the session plan |
| Adaptive flow | `services/flow_control.py` reads saved submissions through `repositories/coach_repository.py` and owns mastery, next modality, next anchor, and generation context |
| Catalog content | `core/core_algorithm_catalog.py`, `core/core_algorithms.py` and `core/core_meta.py` (answer bank), `core/static_playlists.py`, `core/taxonomy_catalog.py`, `core/taxonomy.py` (slugs and aliases), `services/unified_catalog_service.py`, `services/catalog_service.py` |
| LLM providers | `core/llm.py`: provider selection, the OpenAI, Claude and Gemma adapters, the error taxonomy, streaming |
| Boot and schema | `database.py`, `db.py`, `migrations/` (Alembic env, runner, revisions) |

## Request paths

### Submitting an answer: `POST /api/attempts`

1. `endpoints/attempts.py` calls `submission_service.create_submission`.
2. `services/evaluation/pipeline.py::evaluate` grades it, the same way for every modality: the modality's context builder loads the stored item; the modality's signal spec is loaded; Jev is asked (one or two passes); correctness is decided (hard override, deterministic directive, Jev, or fallback); signals are interpreted; the verdict is banded; the rubric is built; and, if enabled, an LLM writes feedback from the results.
3. The pipeline returns an `EvaluationOutcome`: `successful`, the canonical `evaluation`, and a `SubmissionRecord` with the server-trusted answer, reference and item id.
4. `submission_store.create_attempt` validates it as an `Evaluation` and stores it as one `submission` row.

The client never supplies its own verdict or scores; the pipeline is the only place that decides `successful`. Every step, rule and setting is described in [grading.md](grading.md).

Generated MCQs, microdrills and Ladder rungs are stored when they are generated, and the client submits the stored id, so an answer is graded against exactly what was shown.

### Adaptive flow: `POST /api/coach/flow-control`

`flow_control.recommend` reads up to 20 recent saved submissions for the anchor card, including MCQ and microdrill answers tagged with that flow anchor. It derives mastery from the latest eight attempts and generation context from the latest six. A miss selects a remediation modality; a sound result proves untested modalities before progressing. Once mastered, it selects the next uncompleted card from the supplied deck order. The response includes the stage, next card id, reason, and weakest scored non-correctness signal below 80 from the latest attempt, when present.

### MCQ generation: `POST /api/coach/multiple-choice-drills`

- `services/multiple_choice_service.py` generates a set about one card (`specimen`), stores it, and serves the stored questions. `core/generator/mcq.py` is the generator.
- Each question is its own call, from a different angle (invariant, edge case, state update, common bug, tradeoff), so a set takes about as long as one question. A bad reply retries only its own question; the set fails only when a question still has no valid card.
- The model is asked only for what the server can't derive (`title`, `skill`, `question`, `choices`, `correctChoiceId`, `explanation`). The server shuffles the choices.
- Calls use the MCQ model from Admin → Settings → Generation (defaulting to `COACH_MCQ_*_MODEL`, Claude Haiku), via `LlmCall.models`; an unavailable model falls back to the provider model.

### Generating questions

Each generated question type has one module in `core/generator/`. A generator is a `QuestionGenerator` subclass (`base.py`) that turns one `GenerationInput` into one question:

| | What it is |
|---|---|
| **Input** (`inputs.py`) | `subject` (the card or rung), `task` (our settings for this question) and `user` (a `UserContext`: what we know about the learner, for now what the request sends, or for recall the pattern's saved progress) |
| **Prompt** (`prompt.py`) | A `GeneratorPrompt` of three plain-text sections: how to build the question, how to use the context, how to build the output |
| **Reply model** | A pydantic model of what the model must return. Its JSON schema goes in the prompt, and the reply is validated with it |
| **`build`** | Checks a schema can't make, then the typed question. `None` rejects the reply |

`QuestionGenerator.generate` does the rest: it sends the prompt and payload, retries a rejected reply with a note saying so, moves to the next provider, and returns the question with its model-call trace, or raises `GenerationError` (a 503). `generate_many` does this for a set, a few at a time, yielding results in order. The services add the availability guard, choose providers (`services/question_generation.py`), store the question and build the response.

| Type | Generator | `build` rejects |
|---|---|---|
| Microdrill | `MicrodrillGenerator` | blanks that don't match the answers, fenced or overlong code, a solution that isn't valid Python |
| Ladder rung | `LadderGenerator` | a starter with logic in it, a solution with another signature, a repeat of a recent question |
| MCQ | `McqGenerator` | repeated choices, or an answer that isn't one of the four |
| Recall card | `RecallGenerator` | a hidden line that isn't exactly one line of the solution, fenced code, a solution that isn't valid Python |

**To add a question type:** write its prompt, reply model, `build` and an input function, and add it to `CASES` in `tests/test_question_generators.py`, which runs the shared tests against every generator. Why it works this way: decisions [0002](decisions/0002-question-generator-base-class.md), [0003](decisions/0003-three-section-prompts.md), [0004](decisions/0004-reply-model-defines-output.md), [0005](decisions/0005-stub-user-context.md), [0006](decisions/0006-one-call-per-question.md), [0007](decisions/0007-generators-do-not-store.md) and [0008](decisions/0008-server-derives-what-it-can.md).

Ghost reps and the catalog decks aren't generated: ghost reuses the recall card, and decks come from the seeded catalog. A generated recall card's prompt detail (its plain-English question and examples) is handwritten too, in `core/focused_core_algorithm_cards.py`.

### What went into and out of the models

Every `core/llm` call logs its provider, model, latency and tokens at INFO. Inside a `capture_llm_exchanges()` block it is also recorded as an exchange: settings, system prompt, payload, raw reply, parsed reply, usage, latency, and any error (failed attempts included). API keys and headers are never recorded.

- Generation: each generated MCQ, microdrill and Ladder rung stores its exchanges, retries included, in its question row's `generation_trace` (`mcq_question`, `microdrill_question`, `ladder_question`).
- Grading: `submission_service` captures the pipeline's LLM calls (the feedback writer) into `evaluation.llmTrace`. Jev calls are in `evaluation.jevTrace` with the state and full questions sent, the answers, usage, latency and attempts.
- `GET /api/history/submissions` returns `generationTrace` with each submission; Journey's hologram submission inspector shows all three under **Model calls**.

### Editing signals and settings: `/api/admin/signals/{modality}…`, `/api/admin/settings`

`signal_admin_service` validates every write with `domain/signal_definition_rules.py` (422 with per-field errors). It writes through `signal_definition_repository`, which checks the row's `version` (409 if stale) and appends a `signal_definition_revision`. A content change also bumps `version` and stores the new version's content in `signal_definition_version`; archive, restore and a save that changes nothing keep the number. `GET …/{key}/versions` lists them and `POST …/{key}/versions/{n}/restore` makes version n's content the next version (`directive` names the correctness question).

"Try it" grades one stored item of the modality with the unsaved draft (one Jev call) and saves nothing. Settings are saved per section (`grading`, `generation`, `practice`, `journey`) in `app_setting`, versioned the same way (409 if stale). There is no admin token for now.

### Switching modalities and algorithms off

The `practice` section's `disabledModalities` and `disabledAlgorithms` switch a modality (any of the five) or an algorithm off. `services/practice_availability.py` reads them and is the one guard:

- **Refused (409, `modality_disabled` / `algorithm_disabled`, raised as `contracts.errors.PracticeDisabledError`):** grading an answer (`pipeline.evaluate`, after the context names the algorithm), generating an MCQ set, microdrill or ladder rung, and an algorithm's own deck (`/coach/problem-drills/{slug}`, or a skill-map request whose every node is off).
- **Left out:** random, tag, playlist and skill-map decks drop switched-off algorithms; the adaptive flow (`flow_control.next_stage`) passes a switched-off stage to the one after it, and never asks to prove an untested modality that is off.
- **The browser** reads the same settings (`/api/catalog/practice-settings`): the practice page skips switched-off question types and hotkeys and leaves the ladder closed, and Journey disables Practise for a switched-off algorithm.

Nothing is deleted: past answers still show in history and Journey. Unit tests run with everything on (`tests/conftest.py`); integration tests read the real settings.

### Reads for Journey

- `GET /api/skill-map-overview?historyDays=&tz=` → `read_models/overview.get_skill_map_overview`: the 3D daily work terrain's algorithms (catalog order) and its work per algorithm per day.
- `GET /api/catalog/journey-settings` → `app_settings_service.journey`: Journey's configured 3D terrain shape (`rectangular` or `square`).
- `GET /api/history/submissions?date=&algorithm=&tz=` → `read_models/history.get_history_submissions`: the daily-work submissions on one local day (oldest first), for any of the `algorithm` slugs over the last year (newest first), or both, each with its stored evaluation and local `date`.
- `GET /api/history/competency?tz=` → `read_models/history.get_competency_terrain`: competency per algorithm per day, computed by one aggregate query (`attempts_repository.fetch_competency_terrain`; see [data-flow.md](data-flow.md#3-review-journey)).

Days are computed in the viewer's time zone (`resolve_timezone`, falling back to UTC).

### Drills

- Catalog drills (`/api/coach/problem-drills…`, `/playlist-drills/…`) are read from the seeded catalog by `problem_practice_service`. The random deck accepts `coreFamiliesOnly=true` and repeatable `family=<slug>` filters. `problem_practice_service` refuses an unknown or `meta` family (the endpoint returns 422), and the repository applies the filters before random ordering.
- Generated recall decks (`/api/coach/skill-map-drills[-stream]`) go through `services/recall_service.py`: it leaves out switched-off algorithms, makes one call per card, and stores each card before serving it. A card no model could write, or every card when no provider is available, is a template card.
- The streaming endpoint sends each card, in deck order, as soon as it is ready: server-sent `drill` events, then `done` (or `error`). When the page drops a deck it cancels the request, and no more cards are generated. The service yields plain strings and the endpoint wraps them.

### Reset practice history: `POST /api/admin/reset-practice-history`

`admin_service.reset_practice_history` checks `ADMIN_RESET_TOKEN`, then `admin_repository` truncates `submission` with its `submission_evaluation` and `submission_signal` rows and the `recall_question` / `ghost_question` rows, and deletes generated problems.

## The stored evaluation

A graded submission is stored relationally: `submission` (with `flow_context`), one `submission_evaluation` row, and one `submission_signal` row per signal pointing at its `signal_definition` (see [database-schema.md](database-schema.md#practice-records)). `contracts/evaluation_rows.py` splits the evaluation JSON into those rows (`split_evaluation`) and joins them back exactly (`join_evaluation`); `repositories/submission_signal_repository.py` writes them in the submission's transaction and reads them back (`fetch_evaluations`, `attach_signals`), so services still see `row["signals"]` with `elapsed_ms` (from the `completionTime` signal row), `evaluation` and `flow`.

The evaluation holds:

- the versioned verdict and a `signalSpec` reference;
- score, primary failure, dimensions, modifiers, recommended action, coaching feedback and provenance.

Jev evaluations also store:

- `correctness` (label, confidence, probabilities, `answerKeyAgreement`);
- `signalResults` (every plug-in's raw answer, score and status);
- `signalSpecSnapshot`;
- `jevTrace` (model, request ids, questions, answers).

Their `signalSpec` adds `modality` and `hash`.

Dimension and modifier keys are the spec's signal keys, in spec order. Because the spec is stored with each evaluation, old grades stay explainable after the signals change.

## Tests

- **Unit tests** fake every Jev and LLM call: a `FakeJevGateway`, an `httpx.MockTransport`, or a patched `urlopen`.
- **Integration tests** (`-m integration`) use Postgres and restore any rows they change.
- **`-m jev_live`** makes one real Jev call.

Coverage must stay at or above 90% (`backend/.coveragerc`). See the README for commands.
