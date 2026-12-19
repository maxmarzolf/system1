# Design history

The major structural changes, oldest first, and what each one replaced. Use it to understand why the code looks the way it does; for the current design, see [backend-architecture.md](backend-architecture.md) and [frontend.md](frontend.md). Commit history has the detail.

This list is closed at entry 17. Later design changes are recorded, with their reasons, in [decisions/](decisions/README.md).

## 1. Coach split into layers

The monolithic `app/core/coach.py` and the `app/routers/` folder were replaced by the current layers.

- **Endpoints:** `app/endpoints/`.
- **Services by capability:** drill generation, evaluation, feedback, history, sessions, variations, plus `coach_orchestration_service`.
  - `coach_service.py` stayed as a thin facade so endpoint call sites didn't change.
  - `services/contracts.py` became the home for payload types passed between services.
- **Domain modules:** `recall_soundness`, `llm_resilience`, `feedback_builder`.
- **Provider transport:** moved to `core/submission_llm_client.py`.
- **Streaming:** the generator returns framework-free iterators, and the endpoint wraps them.

API request and response shapes did not change.

## 2. Canonical content and schema

- **One content table:** practice content was consolidated into `problem`, with `submission` as the single attempt ledger and playlists that only reference problems.
- **Schema file instead of migrations:** one-time startup migrations were deleted (`answer` → `submission`, the `score_attempts` backfill, slug remaps, `arrays-hash-maps` retirement), along with `backend/init-scripts/` and `submission.migration_key`.
  - The schema now lives in `app/schema.sql`, applied idempotently at every startup.
  - Databases older than this must be reinitialized (see the README).

## 3. Per-algorithm recall signal specs

Four competing signal vocabularies were replaced by one spec per algorithm in `core/signal_catalog.py`, seeded into `algorithm.signal_spec`. The assessor prompt, required-signal validation, rubric, scores and variation strategy all come from the resolved spec, and each stored evaluation records which spec and version graded it.

Removed in the same change:

- `domain/coach_profiles.py`, `domain/template_evaluation.py` and its shim;
- `POST /api/coach/live-feedback` and the assessor's live mode;
- several unused request fields.

## 4. Jev grades MCQs (branch `jev-signals`)

MCQs moved from the answer key to Jev (TypeSafe System One):

- **Evaluator registry:** `services/evaluators/` now holds one evaluator per modality, so `submission_service` only dispatches and persists.
- **Jev client:** `core/jev/client.py`, a REST client built on httpx; the official SDK needed a newer pydantic.
- **Signal plug-ins:** `core/signals/` holds Jev questions built from data, plus deterministic signals registered in code.
- **Database-backed signals:** `signal_definition`, `signal_evaluation_directive` and `signal_definition_revision`, edited on `/admin` and read on every submission. Jev Choice labels keep their order because `criteria` is stored as JSON, not JSONB.
- **Algorithm scope:** MCQ algorithm resolution now maps pattern tags to algorithm slugs (`heap-priority-queue` → `heap`), so algorithm-scoped signals apply.

The frontend gained:

- **Journey:** a daily work grid in the viewer's time zone, a day detail with each stored evaluation, and the Signal Score Terrain.
- **Admin:** organized by question type and scope.
- A pinned nav, and section snapping on Journey.

Removed:

- the troubleshooting panel and the signal spec preview endpoint;
- the Tune Signals section (moved to Admin);
- the admin token;
- the never-rendered spaced-repetition panel and its backend computation;
- dead coach modules (`coach_orchestrator`, `core/attempts`, `core/admin`, `FeedbackRails`).

Added at the same time:

- a Vitest suite for the frontend, and backend coverage raised to a 90% gate;
- this docs set.

## 5. One grading pipeline for every modality (branch `feature/unified-jev-submissions`)

Every modality now follows the MCQ flow: a generated question is stored, the learner answers, Jev grades, and one result view shows the result. See [grading.md](grading.md).

Backend:

- **One signal system:** `core/signal_catalog.py` (recall specs in code, copied into `algorithm.signal_spec`) is gone. Every modality's signals are `signal_definition` rows keyed by `(modality, key)`, seeded from `core/signals/defaults.py` and edited on `/admin`. Shared keys (`nearMiss`, `completionTime`, `syntaxValid`) mean the same thing everywhere.
- **One pipeline:** `services/evaluation/` replaced `services/evaluators/`. The LLM assessor and narrator, the semantic grader and `domain/recall_soundness.py` were removed. Each modality only adds a context builder.
- **Hard code checks:** answers that are empty, don't parse or never return are incorrect whatever Jev says. Calibration (`scripts/jev_recall_calibration.py`) found Jev accepting a return-less answer.
- **Banded verdict:** `close` now means a `nearMiss` score at or above an Admin threshold, instead of an LLM's three-way verdict.
- **Feedback text** is written by an optional LLM step from Jev's results, and never changes the grade.
- **Stored exercises:** microdrills and Ladder rungs are stored in `generated_exercise` and graded against the stored copy. Ladder is its own modality (it was saved as `microdrill`).
- **Server-side settings:** `app_setting` holds grading, generation and practice settings, edited in Admin → Settings.

Frontend:

- `shared/modality.ts` (one vocabulary), `shared/evaluation/` (types, readers, `EvaluationResult`), `features/practice/submission/` (one submit path and save state), and `features/practice/modalities/{mcq,recall,microdrill,ladder}/`. ESLint forbids a modality importing another.
- Admin has a rail of modalities, each with the same signal editor, plus Settings. Tune keeps only editor, AI completion and hotkey preferences. The specimen, MCQ, submission and playlist tuning modules were removed.

History before this change mixes evaluations from the old LLM assessor with Jev's under the same keys. The stored spec reference (modality, version, hash) tells them apart.

## 6. Journey terrain shows competency per algorithm

The terrain's X axis was every signal key (Solution Structure, nearMiss, windowState…), and its height was shortfall, so peaks were weak spots. That mixed unrelated measures and didn't point at anything to practise. It now shows **competency per algorithm per day**: the average of every scored signal from that algorithm's answers that day, and peaks are strong. On days without practice, the last value fades by an Admin setting (default 2% a day, compounded). One aggregate query computes it (`GET /api/history/competency`); the browser's Gaussian smoothing (`signalTerrain.ts`) was removed, and `GET /api/history/signals` with it.

The Competency section beside it was added to make the data readable for decisions: a list ranked weakest first, labelled Learn (never strong) / Review (was strong, has faded) / Strong, with a trend line and a Practise button, and a 2D heatmap of algorithms by day whose practised days open the day detail. The learn/review/strong label comes from the same query. The separate heatmap was later folded into the list: long decay made most of it orange and red, so each row now carries a free-fall `!` (or a `-` when never practised) and expands into its own history graph, heat strip and strongest/weakest signals.

## 7. The Dashboard page is gone

Journey's Competency section replaced it: the ranked list with Practise buttons covers what the Dashboard's readiness cards did. The page, its route and nav entry, its components and styles, and its backend readiness summaries (`/api/skill-map-overview` now returns only the daily work grid's algorithms and activity; the per-card inventory query and `compact_evaluation` went with it) were removed. The readiness helpers in `domain/` remain, because the coach still uses them.

## 8. Daily work history and day detail merged

The swimlane grid (a row per algorithm, with Week / Month / All-Time ranges) became a contribution-style grid of the last year that only marks whether you practised each day, with algorithm tags under it. The day detail moved into the same card as its **Submission Detail** subsection. `GET /api/history/day` became `GET /api/history/submissions`, which also takes algorithm slugs, so selecting algorithms with no day lists their submissions across the year.

## 9. Signals are relational

`submission.signals` held each answer's whole evaluation as one JSON document while the Admin page managed signal definitions as rows. Now each graded answer has a `submission_evaluation` row and one `submission_signal` row per signal, pointing at the `signal_definition` that produced it, with the version and weight it was graded with, a typed raw value, and its source (Jev, a code check, the answer key, or the retired LLM grader). The correctness question became each modality's `correctness` definition row, replacing `signal_evaluation_directive`. Migration 0016 moved every stored evaluation into the tables with the same split function the app writes with, which round-trips each one exactly; 0017 checked the copy and dropped the JSON. The APIs return the same shapes, so the frontend didn't change.

## 10. Questions have their own tables

`submission` stored the question next to the answer: the expected answer, a JSON copy of the card shown, the card id, tags that mixed the question's topic with how it was practised, and FKs to the source problem, MCQ or exercise. Recall and ghost answers pointed at the *source* problem, but most were asked a variant of it (a template target, a filled blank, a subset of lines), so the problem alone couldn't say what was asked. Now each question type has a table (`mcq_question`, renamed from `multiple_choice_problem`; `recall_question` and `ghost_question`, new, one row per distinct question by content hash; `microdrill_question` and `ladder_question`, split from `generated_exercise`), and a submission holds only the answer, `card_id` and exactly one question FK. Migration 0020 had already removed per-answer tags. Migration 0021 built question rows using the card tags that remain, reconstructed older drills without a stored exercise, and retained legacy MCQ answer text and card snapshots plus drill source slugs in `modality_context`. Migration 0022 checked the reconstructed facts and dropped the old question columns. Reads go through one join that gives back the old column names, so the APIs return the same shapes.

## 11. Answers count toward their question's algorithm

Journey, Competency and the coach used to credit each answer to the first of its stored tags that named an algorithm, and keep only answers tagged `skill-map`. A question's source problem or generated exercise usually provides that algorithm directly. Now every question table has `algorithm_slug`, every reader uses it, and tags are not stored (migration 0023 filled missing algorithms from retained card tags where possible, then dropped the temporary tag columns). The coach's history request takes `algorithms` instead of `skillTags`, and its entries carry `algorithmSlug` instead of `categoryTags`. Playlists stopped being Journey rows at the same time: their answers count toward their problems' algorithms, so the Google and Skeletons rows (and Competency's `kind`, which told an algorithm from a playlist) were removed.

## 12. Elapsed time is a signal

Each answer's time was stored twice: in `submission.elapsed_ms` and as the value of its `completionTime` signal row. Now it lives only in the signal row, and migration 0024 moved every measured time there (older answers that the timing signal hadn't graded got a row outside their grade) and dropped the column. Signals that need the app to measure something, like speed, declare the measurement they read; without it they are unavailable rather than scored, which fixed unmeasured answers scoring 100 for speed. The timing signal can no longer be archived, only reweighted.

## 13. Submissions lose modality, session and interaction ids

`submission.modality` restated which question FK an answer has (each modality has its own question table), so readers now derive it from the FK. `session_id` was never a session (a copy of the interaction id or the flow's run id, then `'0000'` once nothing sent one), and `interaction_id` was a per-answer id the browser minted that nothing read. Migration 0025 checked every modality against its question and dropped the three columns. The practice screen stopped minting interaction ids, and `/api/coach/history` entries no longer carry `sessionId` or `interactionId`.

## 14. Submissions lose modality_context and card_id

`submission.modality_context` held facts the practice screen sent with each answer. Almost all of them repeated the modality, the answer text, the question or `live_coach_used`, and nothing read them. The exception was the missed-line count, which the adaptive flow uses to pick ghost remediation. The server now computes it from the answer and the reference as the diagnostic `missedLines` signal, and the client sends only the flow's signals. `submission.card_id` named the deck card practised, which is a fact about the question, so it moved onto the recall, ghost, microdrill and ladder question rows. Migration 0026 filled the question rows' card ids from their answers, checked every answer still files under the same card, turned the stored missed-line counts into `missedLines` rows outside their grades, and dropped both columns. `flow_context` stays: the adaptive flow reads it.

## 15. Modalities and algorithms can be switched off

Going straight to practice could produce any modality for any algorithm; the only way to narrow it was to target one algorithm from Journey. There was no way to turn a modality or algorithm off, for testing or because it was broken. The practice settings on /admin now list every modality and algorithm with a switch. One server guard (`practice_availability`) enforces them: a switched-off one is left out of decks and skipped by the adaptive flow, and asking for it directly (generating, grading, its own deck) is refused with a 409. The practice page, Tune's Flow editor and Journey hide or disable it too. Nothing is deleted; past answers still show.

## 16. Signal versions count content changes and can be restored

Signal versions skipped numbers: archiving and restoring a signal bumped its version without changing what it grades with, so ghost-rep `completionTime` went 1, 2, 3 with the same content, and nothing kept each version's content to go back to. Now a version is a content change. Archive, restore and a save that changes nothing keep the number, and `signal_definition_version` stores every version's content. Migration 0027 rebuilt the versions from the revision log and renumbered `completionTime` (and the 7 answers graded with it) to v1. Admin's Versions panel lists each version with what it changed and how many answers it graded, and restores any older one as a new version, the correctness question included.

## 17. Each question type has one generator module

Generating a question was spread out and shaped differently for each type. MCQ split its prompt into its own module, recall cards built a 40-sentence prompt inside a context builder, and microdrills and Ladder rungs wrote theirs inline in their services, next to the call, the reply check and the storage. Now `core/generator/` has one module per type (`recall`, renamed from `skill_map`; `mcq`, with `mcq_prompt` merged in; `microdrill`; `ladder`), each owning its prompt, payload, call settings and reply check, and the services only guard, store and serve. Each prompt is named text pieces assembled by `prompt_pieces.render`, so it can move into the database later. The prompts the models see are byte-identical; microdrills now retry an unusable reply instead of failing on the first. Then every prompt gained the same two shared pieces (`common.py`): treat the payload as data, not instructions (only the Ladder said so before), and one PEP 8 rule (the microdrill had none). Generated recall cards also fell back to templates about half the time: the model often wrote the full solution instead of putting `{{missing}}` where the missing line goes, and the reply check threw the card away. When `missing` is exactly one whole line of the solution, that line now becomes the placeholder.

