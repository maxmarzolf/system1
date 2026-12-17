# Database schema

Postgres. The schema is built by [Alembic](https://alembic.sqlalchemy.org/) migrations written as raw SQL in [`backend/app/migrations/versions/`](../backend/app/migrations/versions/); there are no ORM models. Revision `0001` is the baseline ([`0001_baseline.sql`](../backend/app/migrations/versions/0001_baseline.sql), frozen), and each later revision is one change on top of it. Startup (`connect()` in `backend/app/database.py`) takes a Postgres advisory lock, runs `alembic upgrade head`, seeds the catalog if it changed, and seeds any missing default signals for every modality. See [Migrations](#migrations) below.

The tables fall into four groups:

- **Content catalog:** what you practice. Seeded from code at boot whenever the code catalogs change.
- **Questions:** the question each answer answered, exactly as asked, one table per question type.
- **Practice records:** what you did. Written by `POST /api/attempts`.
- **Signal registry and settings:** how every modality's answers are graded, and the server-side grading, generation and practice settings. Signals are seeded once (insert-if-missing), then owned by `/admin`. See [grading.md](grading.md). The separate `signal_static` table holds a curated skill checklist.

## Entity relationships

Solid lines are foreign keys. Dotted lines are references by value that the database does not enforce.

```mermaid
erDiagram
    algorithm ||--o{ recall_question : "algorithm_slug"
    playlist ||--o{ playlist_problem_order : ""
    recall_question ||--o{ playlist_problem_order : "recall_question_id"

    mcq_question |o--o{ submission : "mcq_question_id"
    recall_question |o--o{ submission : "recall_question_id"
    ghost_question |o--o{ submission : "ghost_question_id"
    microdrill_question |o--o{ submission : "microdrill_question_id"
    ladder_question |o--o{ submission : "ladder_question_id"
    recall_question |o..o{ recall_question : "problem_slug (source slug)"
    recall_question |o..o{ ghost_question : "problem_slug (source slug)"
    algorithm |o--o{ recall_question : "algorithm_slug"
    algorithm |o--o{ ghost_question : "algorithm_slug"

    algorithm |o--o{ mcq_question : "algorithm_slug"
    algorithm |o..o{ signal_definition : "scope (or 'general')"
    signal_definition ||..o{ signal_definition_revision : "subject = key"
    signal_definition ||--|{ signal_definition_version : "definition_id"
    submission ||--o| submission_evaluation : "submission_id"
    submission ||--o{ submission_signal : "submission_id"
    submission ||--o| submission_legacy_question_context : "submission_id"
    signal_definition ||--o{ submission_signal : "signal_definition_id"
    algorithm |o--o{ microdrill_question : "algorithm_slug"
    algorithm |o--o{ ladder_question : "algorithm_slug"

    algorithm {
        varchar slug PK
        varchar name
        int display_order
    }
    playlist {
        varchar slug PK
        varchar title
        bool show_on_skill_map
        bool static_deck
    }
    playlist_problem_order {
        varchar playlist_slug PK,FK
        varchar order_slug PK
        bigint recall_question_id PK,FK
        int position "unique per playlist + order"
        jsonb metadata "tier, family, ..."
    }
    mcq_question {
        varchar id PK
        text question
        text explanation
        jsonb choices "[{id, text}], in served order"
        varchar correct_choice_id
        varchar algorithm_slug FK "nullable"
        varchar fingerprint UK
        jsonb legacy_card "card older clients sent, nullable"
        timestamptz created_at
        jsonb generation_trace "LLM exchanges that made it"
    }
    recall_question {
        bigserial id PK
        varchar problem_slug "catalog slug or snapshot source slug"
        varchar algorithm_slug FK "what it practises, nullable"
        text title
        text question "served to learner and Jev"
        text target "referenceSolution for catalog rows"
        varchar target_kind "catalog or snapshot target kind"
        jsonb card "card and catalog metadata, nullable"
        varchar card_id "deck card it was made from, nullable; not hashed"
        char content_hash UK "snapshot hash or stable catalog key hash"
        timestamptz created_at
    }
    ghost_question {
        bigserial id PK
        varchar problem_slug "source catalog slug, nullable"
        varchar card_id
        text question
        text target
        char content_hash UK
    }
    microdrill_question {
        varchar id PK
        varchar algorithm_slug FK "nullable"
        text question
        text reference "the correct solution"
        jsonb metadata "template, answers, cardTitle…"
        varchar card_id "deck card it was generated for, nullable"
        jsonb generation_trace
        timestamptz created_at
    }
    ladder_question {
        varchar id PK
        varchar algorithm_slug FK "same shape as microdrill_question"
        text prompt
        text reference
        jsonb metadata "starterCode, rungIndex…"
        varchar card_id
    }
    submission {
        bigserial id PK
        varchar mcq_question_id FK "exactly one question FK is set"
        bigint recall_question_id FK
        bigint ghost_question_id FK
        varchar microdrill_question_id FK
        varchar ladder_question_id FK
        text answer
        bool successful
        bool live_coach_used
        jsonb flow_context "flow bookkeeping (anchorCardId…), nullable"
        timestamptz created_at
    }
    submission_legacy_question_context {
        bigint submission_id PK,FK
        jsonb context "0021's original per-answer question copies"
    }
    signal_definition {
        bigserial id UK "what submission_signal points at"
        varchar modality PK "mcq | total-recall | ghost-rep | microdrill | ladder"
        varchar key PK "unique per modality; 'correctness' is the correctness question"
        varchar scope "general or algorithm slug"
        text label
        text description "admin only, never sent to Jev"
        varchar source "jev | deterministic"
        varchar primitive "choice | score | noul"
        varchar implementation "deterministic only"
        text instructions
        json criteria "JSON, not JSONB: keeps label order"
        jsonb score_map
        varchar role "dimension | modifier | diagnostic | correctness"
        varchar axis
        varchar applies_when "always | correct | incorrect"
        bool needs_correctness
        float weight
        varchar status "active | archived"
        int version "optimistic lock"
    }
    submission_evaluation {
        bigint submission_id PK, FK
        varchar verdict "sound | close | needs-work"
        float overall_score
        jsonb scores "the other score axes"
        varchar correctness_source "jev | deterministic-…"
        varchar correctness_label "1 | 0"
        float correctness_confidence
        bool answer_key_agreement
        text_arr flags
        varchar engine
        varchar model
        varchar spec_algorithm
        int spec_version
        varchar spec_hash
        jsonb feedback "documents: feedback, jev_trace, llm_trace, spec_snapshot"
        jsonb extra "anything the columns can't hold, verbatim"
    }
    submission_signal {
        bigserial id PK
        bigint submission_id FK
        bigint signal_definition_id FK
        int definition_version "as graded"
        varchar role "as graded"
        float weight "as graded"
        varchar status "scored | not_applicable | unavailable"
        float score "0-100, null unless scored"
        varchar value_kind "null | text | number | integer | boolean"
        text value_text
        float value_number
        bool value_boolean
        float confidence
        varchar source "jev | deterministic | llm-grader | answer-key"
        varchar model
    }
    signal_static {
        varchar signal_key PK "sliding-window-01-01, ..."
        varchar algorithm_slug
        smallint section_order
        text section_title
        smallint item_order
        text signal_text
    }
    signal_definition_revision {
        bigserial id PK
        varchar subject
        varchar action "seed | create | update | archive | restore | revert"
        jsonb before
        jsonb after
        timestamptz created_at
    }
    signal_definition_version {
        bigint definition_id PK, FK
        int version PK "counts content changes"
        jsonb content "the writable columns"
        varchar action "seed | create | update | revert"
        int restored_from "for a revert, nullable"
        timestamptz created_at
    }
    app_setting {
        varchar key PK "grading | generation | practice"
        jsonb value
        int version "optimistic lock"
        timestamptz updated_at
    }
```

## Content catalog

| Table | Holds | Written by |
|---|---|---|
| `algorithm` | One row per algorithm family (sliding window, heap, …). Signals scoped to an algorithm refer to its slug. | Seed (overwrites) |
| `recall_question` (catalog rows) | Practice cards and their authoritative `question` and `target` reference. Catalog rows have `target_kind = 'catalog'`; core and playlist rows are seeded, and generated rows are inserted during practice. | Seed / generation |
| `playlist`, `playlist_problem_order` | Ordered decks of catalog recall questions. A playlist can have several named orders (`order_slug`). | Seed |

### Content rules

- **`recall_question` is the home for Total Recall content:** rows with `target_kind = 'catalog'` supply the displayed question and reference target. Other rows snapshot the exact question attached to a submission.
- **Catalog metadata lives in `card`:** `sourceType` records `core-catalog`, `core-meta`, `static-playlist` or `generated-llm`; generated cards also retain `generationContext`.
- **Playlists only organize:** `playlist_problem_order.recall_question_id` references `recall_question.id` and does not copy content.
- **Answer questions keep a snapshot:** noncatalog `recall_question` and `ghost_question` rows store the card and graded target, so history remains stable when catalog content changes.
- **Resetting practice history** deletes submissions, answer snapshots and `generated-llm` catalog questions, but preserves core and playlist catalog rows.
- The Python and TypeScript catalogs in code (`backend/app/core/*catalog*.py`, `src/shared/data/`) are seed inputs and offline fallbacks; reads at runtime go through the repositories.
- **Seeding is skipped when nothing changed:** the seed hashes the code catalogs plus the seeding code and stores the hash in `seed_state` (key `catalog`). A boot with a matching hash writes nothing. To force a reseed, `DELETE FROM seed_state WHERE key = 'catalog'` and restart.
- **Retired core catalog rows used by answer snapshots are kept:** the seed checks their source slugs before deletion and logs a warning.

## Questions

Every answer points at the question it answered, in one table per question type. Answer snapshot rows are never edited. Every question table has `algorithm_slug`: the algorithm the question practises, which is the algorithm its answers count toward everywhere (the Journey grid, Submission Detail, Competency and the coach).

| Table | Holds | Written by |
|---|---|---|
| `mcq_question` | A generated MCQ: its `choices` array (four `{id, text}` objects, in served order), the answer key (`correct_choice_id`), and the algorithm it was generated for (`algorithm_slug`, when known). `fingerprint` deduplicates identical questions. `generation_trace` holds the LLM exchanges that generated it (prompt, payload, reply, usage, timing, failed attempts); `[]` for questions made before migration 0010. `legacy_card` keeps the card older clients sent with an answer (before 0021). MCQ grading scopes signals by `algorithm_slug`, falling back to the submitted card tags when needed. | Generated during practice |
| `recall_question`, `ghost_question` (answer snapshots) | A Total Recall or Ghost question exactly as asked. `target` is the exact text graded against, `target_kind` the template it came from, `card` the card as shown, and `algorithm_slug` the practised algorithm. `content_hash` deduplicates identical snapshots. | `POST /api/attempts`, just before the submission |
| `microdrill_question`, `ladder_question` | A generated microdrill or Ladder rung: the task (`question` for microdrills, `prompt` for Ladder), the correct solution (`reference`), modality details in `metadata` (a microdrill's template, blank answers and `cardTitle`; a rung's starter code, technique and index) and `generation_trace`. An answer to a drill the server never stored (an older client's copy) stores the browser's copy as a new row with `metadata = {"fromClient": true}`. Migration 0021 also creates question rows for older answers with no stored exercise, marked `fromLegacySubmission`; their exact drill prompt was not saved, so the card prompt is used. | Generated during practice |

## Practice records

`submission` holds one row per answer, across every modality. Practice also writes the recall or ghost question it answered (if not stored yet) in the same transaction.

- It holds only facts about the answer, plus **one foreign key to the question it answered**: `mcq_question_id`, `recall_question_id`, `ghost_question_id`, `microdrill_question_id` or `ladder_question_id`. `submission_one_question_check` requires exactly one. Every question FK is `ON DELETE RESTRICT`.
- **The modality is the question's table** (mcq, total-recall, ghost-rep, microdrill, ladder); it isn't stored. Readers get it as `modality` from `SUBMISSION_WITH_QUESTION`. The request's `modality` still picks the context builder and signal spec the grading pipeline uses (see [grading.md](grading.md)).
- Answers aren't grouped by session or interaction: the browser's per-answer id and the session id were never read and are not stored. A flow's run id is kept in `flow_context`.
- The deck card practised is a fact about the question, so it is stored there: `card_id` on `recall_question`, `ghost_question`, `microdrill_question` and `ladder_question` (each indexed), set when the question row is written and filled on an existing row that has none. Readers get `card_key`: the question's `card_id`, else the MCQ, drill or rung id. The coach looks practice up by card with `question_repository.answers_for_card_sql`, which goes through those indexes.
- Legacy `categoryTags`, or the submitted card's tags when that field is absent, can scope grading when the question has no stored algorithm. These tags are not stored on new submissions.
- Readers select from `question_repository.SUBMISSION_WITH_QUESTION`, a subquery that joins the five question tables and gives back the question facts by their old names (`correct_answer`, `generated_card`, `problem_slug`, `card_title`, `card_key`…) plus `algorithm_slug`, the algorithm the answer counts toward, and `elapsed_ms`, read from the answer's `completionTime` signal row (0 when the time was never measured).
- `flow_context` (flow bookkeeping: `anchorCardId`, run, stage…) describes how the answer was given. Facts the client used to send alongside the answer (`modality_context`) repeated the modality, the answer, the question or `live_coach_used`; the one anything read, the missed-line count, is now the `missedLines` signal. `submission_legacy_question_context` keeps the original context for older answers whose saved question copies could differ from their shared question row.
- **`submission_evaluation`** (one row per graded submission) holds the evaluation's facts as columns: verdict, overall score (other score axes in `scores`), who decided correctness and with what label and confidence, answer-key agreement, flags, engine and model, and the spec reference. Feedback, the Jev and LLM traces and the spec snapshot are JSONB documents, read whole. `extra` keeps anything the columns can't express, verbatim, so nothing an old evaluation stored is lost.
- **`submission_signal`** (one row per signal per graded submission) points at its `signal_definition` and records the `definition_version`, `role` and `weight` it was graded with; its `status` (scored, not applicable or unavailable); its 0–100 `score`; the raw answer in one typed column (`value_text`, `value_number` or `value_boolean`, named by `value_kind`; a check allows at most one); `confidence`, `note` and `evidence`; and who produced it (`source`: `jev`, `deterministic`, `llm-grader` for the retired LLM grader, or `answer-key`) and `model`. The correctness result is a row too (its definition is the modality's `correctness` row). The `completionTime` row holds the answer's elapsed time in `value_number` (ms); answers measured before the timing signal graded them have one outside the grade (`not_applicable`, `in_results` false, no score). `grade`, `rubric_placement`, `in_results`, `position` and `extra` let the evaluation JSON be rebuilt exactly.
- Readers never assemble the JSON themselves: `submission_signal_repository.fetch_evaluations` / `attach_signals` rebuild it with `contracts/evaluation_rows.join_evaluation`, and writes split it with `split_evaluation`. Evaluations stored before the pipeline (LLM-assessed recall) are rows like any other, with `source = 'llm-grader'`.
- The Journey page reads from this table. The Journey day view groups rows by date in the viewer's time zone.

## Signal registry and settings

The registry tables make grading data-driven for every modality. See [backend-architecture.md](backend-architecture.md) for the code side.

- **`signal_static`:** 159 ordered, self-contained sliding-window skill statements in 13 sections, derived from the curated checklist. Each statement has a stable key. This is reference content; it does not change live grading unless a future feature explicitly reads it.
- **`signal_definition`:** one row per signal, keyed by `(modality, key)`, so modalities can share keys with the same meaning (`nearMiss`, `completionTime`). A signal is either a Jev question (`source = 'jev'`, with a `primitive`) or a deterministic implementation registered in code (`source = 'deterministic'`, with an `implementation` such as `completionTime`). The `signal_definition_source_fields_check` constraint enforces that split.
  - `scope` is `general` (applies to every item of the modality) or an algorithm slug (applies only to that algorithm's items). It is checked in code, not by a foreign key.
  - Signals are archived, never deleted: past evaluations refer to their keys.
  - Every write must send the current `version`. A stale version is a 409.
  - Each modality's **correctness question** is its `correctness` row (role `correctness`): wording, weight and `source` (`jev`, or `deterministic` to let the modality's exact check decide) are editable through Admin's correctness editor; its labels are always `"1"` and `"0"`. It never appears in the signal lists.
  - Signal keys found in old evaluations with no definition (the retired LLM grader's `syntax`) have **archived** definitions, so every stored signal points at one.
- **`signal_definition_revision`:** an append-only log of every seed, create, update, archive, restore and revert, with before and after snapshots. `subject` is `<modality>:<key>`, so the correctness question's history is `<modality>:correctness`.
- **`signal_definition_version`:** every version of every definition, the correctness question included, with its content (the writable columns). **A version is a content change:** an edit or a restored older version makes the next one; archiving, restoring the status and a save that changes nothing keep the number. `submission_signal.definition_version` names the version an answer was graded with, so its content is always here. Restoring version N (`POST /api/admin/signals/{modality}/{key}/versions/{N}/restore`) writes N's content as a new version with `action = 'revert'` and `restored_from = N`; the status is kept.

- **`app_setting`:** one JSON document per settings section (`grading`, `generation`, `practice`), validated by `services/app_settings_service.py` and versioned like signals (409 if stale). A missing section uses the defaults. `practice` also holds `disabledModalities` and `disabledAlgorithms`, the modalities and algorithms switched off for practice (see [backend-architecture.md](backend-architecture.md#switching-modalities-and-algorithms-off)).

The pipeline reads the active definitions and settings on every submission, so an edit in `/admin` applies to the next answer without a restart.

## Migrations

Alembic, raw SQL, on the app's asyncpg driver (`postgresql+asyncpg`). Files:

- `backend/alembic.ini`: CLI config. The URL comes from `DATABASE_URL` (`app.config.settings`).
- `backend/app/migrations/env.py`: async environment; holds a transaction-level advisory lock while upgrading, and runs every pending revision in one transaction.
- `backend/app/migrations/versions/`: one file per revision. `execute_script()` (from `app/migrations/runner.py`) runs a multi-statement SQL string, `DO $$` blocks included.
- `alembic_version`: the applied revision, managed by Alembic.

The app upgrades to head on every start, so in normal use you never run Alembic by hand. To change the schema:

```bash
cd backend
alembic revision -m "add foo to bar" --rev-id 0008   # next number in sequence
# write the SQL in upgrade() (and downgrade() if it is reversible)
alembic upgrade head                                 # or just restart the backend
alembic current                                      # which revision a database is on
```

Rules:

- **Never edit an applied revision** (the baseline included). Add a new one.
- **Write revisions to be safe if their change already exists** (`IF NOT EXISTS`, `IF EXISTS`, guarded `UPDATE`s), so databases that predate a change, or were patched by hand, upgrade cleanly.
- **Keep data fixes in revisions, not in startup code:** a revision runs once per database; startup code runs on every boot.
- Revision numbers are zero-padded and sequential (`--rev-id`), so `versions/` reads in order.

Databases created before Alembic need nothing special: the baseline is all `IF NOT EXISTS`, and revisions `0002`–`0006` replay the old in-place upgrades (add `algorithm.signal_spec`, drop `submission.migration_key`, stamp evaluations missing `signalSpec`, add `signal_definition.description`, backfill `submission.problem_slug`). `0007` adds `seed_state`.

Cleanup revisions:

- **`0008`** drops columns nothing read: `submission.user_id`, `target_source`, `target_control`, `format_control` and `updated_at`; `problem.prompt` and `llm_used`; `playlist_problem_order.tier` and `family`. It also drops unused submission indexes, and adds an expression index for the card-id lookup.
- **`0009`** normalizes `multiple_choice_problem`:
  - the choices become one `choices` array, and the answer key is stored once;
  - `question_help_text` is renamed `explanation`;
  - timestamps become `TIMESTAMPTZ`;
  - a nullable `algorithm_slug` links each MCQ to its algorithm.
- **`0010`** adds `multiple_choice_problem.generation_trace`.

The unified grading pipeline:

- **`0011`** opens the signal registry to every modality:
  - `signal_definition` is keyed by `(modality, key)`;
  - revision subjects become `<modality>:<key>`;
  - `signal_evaluation_directive.correctness_source` is added;
  - `submission.modality` allows `ladder`.
- **`0012`** adds `generated_exercise` and `submission.exercise_id`.
- **`0013`** adds `app_setting`, and drops `algorithm.signal_spec` (recall signals are `signal_definition` rows now).
- **`0014`** removes the seeded `problem_skill`, `problem_technique`, `skill`, and `technique` tables. Core problems keep their algorithm family and general tags; no submission referenced those tables.
- **`0015`** backfills legacy MCQ, exercise, and ghost rep modalities, then removes `submission.question_type`, `template_mode`, and `support_layer` with their indexes. Daily-work reads use the `skill-map` tag; practice history uses card IDs, flow anchors, and tags.

Relational signals:

- **`0016`** adds `signal_definition.id` and the `correctness` role, turns each `signal_evaluation_directive` row into a `correctness` definition (same version; history moves to `<modality>:correctness`), archives definitions for orphan keys in old evaluations, creates `submission_evaluation` and `submission_signal`, adds `submission.elapsed_ms`, `flow_context` and `modality_context`, and backfills all of them by splitting each stored evaluation with the app's own `split_evaluation`.
- **`0017`** checks, from the JSON itself, that every evaluation has its row and every signal its row (it stops the upgrade if not), then drops `submission.signals` and `signal_evaluation_directive`.

Static skill statements:

- **`0018`** creates `signal_static` and inserts the 102 sliding-window skill statements from the supplied checklist.
- **`0019`** replaces those statements with 159 standalone atomic concepts and removes `signal_static.section_intro`.

Question tables:

- **`0020`** removes `submission.category_tags` and its GIN index. Per-answer context tags are no longer available after this revision.
- **`0021`** renames `multiple_choice_problem` to `mcq_question`, splits `generated_exercise` into `microdrill_question` and `ladder_question`, creates `recall_question` and `ghost_question`, and adds the five question FKs to `submission`. It reconstructs available tags from saved card snapshots for the backfill, saves legacy per-answer MCQ answer text and card snapshots plus drill source problem slugs in `modality_context`, and gives older drills without a stored exercise a question row. It then enforces exactly one question per submission.
- **`0022`** checks that each old question fact can be rebuilt from the question row or its preserved legacy context, then drops the old question columns from `submission` and drops `generated_exercise`.
- **`0023`** gives `recall_question` and `ghost_question` an `algorithm_slug` (the source problem's), gives questions still without one the algorithm their retained card tags name, rehashes recall and ghost questions without tags and merges duplicates, then drops question and submission tag columns. Answers now count toward their question's algorithm.

Elapsed time and submission columns:

- **`0024`** restores any archived `completionTime` definition, checks every timing row that holds a value against `submission.elapsed_ms` (it stops the upgrade on a mismatch), fills the value of rubric-only timing rows that had none, gives every other measured answer a timing row outside its grade, checks every time reads back from the signal rows, then drops `submission.elapsed_ms`. Stored evaluations read back unchanged.
- **`0025`** checks every submission's `modality` matches its question FK (it stops the upgrade on a mismatch), then drops `submission_question_modality_check`, `submission_modality_check`, and the `modality`, `session_id` and `interaction_id` columns.
- **`0026`** archives any context containing 0021's legacy question copies in `submission_legacy_question_context`. It adds `card_id` (indexed) to the recall, ghost, microdrill and ladder question tables and fills it from their answers, stopping if a question was answered from different cards or if any answer's card key would change. Answers that carried `missedLineCount` get a `missedLines` signal row outside their grade holding that count (creating the definition from frozen defaults if needed). It then drops `idx_submission_card_id_created_at` and `submission.modality_context` and `card_id`.
- **`0027`** creates `signal_definition_version` and allows `revert` in the revision log. It rebuilds each definition's versions from its revision log, newest first (the live row, then each update's `before` over the version after it), stopping if an update's `after` disagrees with the version it made or an answer was graded with a version the log can't place. Archive and restore no longer count, so versions are renumbered, with `submission_signal.definition_version` and the revision log's version numbers (ghost-rep `completionTime` went from 3 to 1).
- **`0028`** adds catalog fields to `recall_question`, removes the old problem foreign keys and playlist ordering rows, and drops `problem` without copying its content. Startup seeds core and static questions directly into `recall_question`; new generated questions are written there directly.
- **`0029`** clears catalog rows from any database where an earlier `0028` run copied them, then forces a fresh seed from code. Existing answer snapshots remain untouched.
- **`0030`** keeps only the original 11 `recall_question` columns, moves catalog metadata into `card`, identifies catalog rows with `target_kind = 'catalog'`, and points playlist items at `recall_question.id`.
- **`0031`** names the learner-facing text `question` in `recall_question`, `ghost_question`, `microdrill_question`, and `mcq_question`.
