"""Questions get their own tables; a submission points at exactly one of them.

``submission`` held the question it answered next to the answer: the expected answer
(``correct_answer``), a JSON copy of the card shown (``generated_card``), the card id, the tags
it was filed under, and FKs to the source ``problem``, ``multiple_choice_problem`` or
``generated_exercise``. This revision gives every question type a table (0022 drops the old
columns once every value is accounted for):

- ``multiple_choice_problem`` becomes ``mcq_question``, with the question's own ``tags`` and the
  ``legacy_card`` older clients sent with each answer.
- ``generated_exercise`` splits into ``microdrill_question`` and ``ladder_question``.
- ``recall_question`` and ``ghost_question`` (new): the question exactly as asked, a *variant*
  of a ``problem`` (template target, filled blank, subset of lines). Each keeps the card as shown,
  the exact text graded against, and its tags; the same question asked twice is one row
  (``content_hash``).
- ``submission`` gets ``card_id`` (the deck card being practised), ``context_tags`` (the tags
  the practice screen added about how the answer was given) and one FK column per question
  table. Exactly one is set, and it matches the modality.

Recall and ghost questions are built and stored by a frozen copy of the code the app wrote
with at this revision (0023 later drops the tag columns and rehashes the rows).
Main's 0020 already removed per-answer category tags; this revision reconstructs
the card tags still available in ``generated_card``. Legacy MCQ answer/card copies
and drill source slugs are retained in ``modality_context`` before their columns go.

Revision ID: 0021
Revises: 0020
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from alembic import op
from sqlalchemy.util import await_only

from app.migrations.runner import execute_script

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


# ── Frozen copies of the app's question code as of this revision ──

CODE_MODALITIES = frozenset({"total-recall", "ghost-rep"})
QUESTION_COLUMNS = {
    "mcq": "mcq_question_id",
    "total-recall": "recall_question_id",
    "ghost-rep": "ghost_question_id",
    "microdrill": "microdrill_question_id",
    "ladder": "ladder_question_id",
}
_QUESTION_TABLES = {"total-recall": "recall_question", "ghost-rep": "ghost_question"}
_EXERCISE_TABLES = {"microdrill": "microdrill_question", "ladder": "ladder_question"}
CONTEXT_TAG = re.compile(r"^(source|flow|mode|template|target|inline|difficulty)-")


def card_tags(card: Any) -> list[str]:
    tags = card.get("tags") if isinstance(card, Mapping) else None
    return [str(tag) for tag in tags] if isinstance(tags, (list, tuple)) else []


def question_tags(category_tags: Sequence[str], tags_of_card: Sequence[str]) -> list[str]:
    tags, own = list(category_tags), list(tags_of_card)
    if own and tags[: len(own)] == own:
        return own
    first_context = next((index for index, tag in enumerate(tags) if CONTEXT_TAG.match(tag)), len(tags))
    return tags[:first_context]


def context_tags(category_tags: Sequence[str], tags_of_question: Sequence[str]) -> list[str]:
    tags, own = list(category_tags), list(tags_of_question)
    if tags[: len(own)] == own:
        return tags[len(own):]
    remaining, context = list(own), []
    for tag in tags:
        if tag in remaining:
            remaining.remove(tag)
        else:
            context.append(tag)
    return context


def _target_kind(category_tags: Sequence[str]) -> str | None:
    for tag in category_tags:
        if tag.startswith("template-") and len(tag) > len("template-"):
            return tag[len("template-"):]
    return None


def code_question(*, target: str, category_tags: Sequence[str], card: Any, problem_slug: str | None) -> dict[str, Any]:
    snapshot = dict(card) if isinstance(card, Mapping) else None
    return {
        "problem_slug": problem_slug,
        "title": str((snapshot or {}).get("title") or ""),
        "prompt": str((snapshot or {}).get("prompt") or ""),
        "target": target,
        "tags": question_tags(category_tags, card_tags(snapshot)),
        "target_kind": _target_kind(category_tags),
        "card": snapshot,
    }


async def code_question_id(connection, modality: str, question: dict[str, Any]) -> int:
    encoded = json.dumps(question, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return int(await connection.fetchval(
        f"""
        INSERT INTO {_QUESTION_TABLES[modality]} (problem_slug, title, prompt, target, target_kind, tags, card, content_hash)
        VALUES ((SELECT slug FROM problem WHERE slug = $1), $2, $3, $4, $5, $6::text[], $7::text::jsonb, $8)
        ON CONFLICT (content_hash) DO UPDATE SET content_hash = EXCLUDED.content_hash
        RETURNING id
        """,
        question["problem_slug"], question["title"], question["prompt"], question["target"], question["target_kind"],
        question["tags"], json.dumps(question["card"]) if question["card"] is not None else None,
        hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
    ))

_CODE_TABLE = """
CREATE TABLE IF NOT EXISTS {table} (
    id BIGSERIAL PRIMARY KEY,
    problem_slug VARCHAR(120) REFERENCES problem(slug) ON DELETE RESTRICT,
    title TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    target TEXT NOT NULL,
    target_kind VARCHAR(40),
    tags TEXT[] NOT NULL DEFAULT '{{}}',
    card JSONB CHECK (card IS NULL OR jsonb_typeof(card) = 'object'),
    content_hash CHAR(64) NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_{table}_problem_slug ON {table}(problem_slug);
"""

_EXERCISE_TABLE = """
CREATE TABLE IF NOT EXISTS {table} (
    id VARCHAR(80) PRIMARY KEY,
    algorithm_slug VARCHAR(80) REFERENCES algorithm(slug) ON DELETE SET NULL,
    prompt TEXT NOT NULL,
    reference TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(metadata) = 'object'),
    generation_trace JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(generation_trace) = 'array'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_{table}_created_at ON {table}(created_at DESC);
INSERT INTO {table} (id, algorithm_slug, prompt, reference, metadata, generation_trace, created_at)
SELECT id, algorithm_slug, prompt, reference, metadata, generation_trace, created_at
FROM generated_exercise WHERE modality = '{modality}'
ON CONFLICT (id) DO NOTHING;
"""


def _schema() -> None:
    execute_script(
        """
        ALTER TABLE multiple_choice_problem RENAME TO mcq_question;
        ALTER INDEX IF EXISTS question_pkey RENAME TO mcq_question_pkey;
        ALTER INDEX IF EXISTS idx_multiple_choice_problem_fingerprint RENAME TO idx_mcq_question_fingerprint;
        ALTER INDEX IF EXISTS idx_multiple_choice_problem_created_at RENAME TO idx_mcq_question_created_at;
        ALTER INDEX IF EXISTS idx_multiple_choice_problem_algorithm RENAME TO idx_mcq_question_algorithm;
        DO $$ BEGIN
            ALTER TABLE mcq_question RENAME CONSTRAINT multiple_choice_problem_choices_array_check TO mcq_question_choices_array_check;
        EXCEPTION WHEN undefined_object THEN NULL; END $$;
        DO $$ BEGIN
            ALTER TABLE mcq_question RENAME CONSTRAINT multiple_choice_problem_algorithm_slug_fkey TO mcq_question_algorithm_slug_fkey;
        EXCEPTION WHEN undefined_object THEN NULL; END $$;
        ALTER TABLE mcq_question
            ADD COLUMN IF NOT EXISTS tags TEXT[] NOT NULL DEFAULT '{}',
            ADD COLUMN IF NOT EXISTS legacy_card JSONB CHECK (legacy_card IS NULL OR jsonb_typeof(legacy_card) = 'object');
        """
        + _EXERCISE_TABLE.format(table="microdrill_question", modality="microdrill")
        + _EXERCISE_TABLE.format(table="ladder_question", modality="ladder")
        + _CODE_TABLE.format(table="recall_question")
        + _CODE_TABLE.format(table="ghost_question")
        + """
        ALTER TABLE submission
            ADD COLUMN IF NOT EXISTS card_id VARCHAR(80),
            ADD COLUMN IF NOT EXISTS context_tags TEXT[] NOT NULL DEFAULT '{}',
            ADD COLUMN IF NOT EXISTS mcq_question_id VARCHAR(80) REFERENCES mcq_question(id) ON DELETE RESTRICT,
            ADD COLUMN IF NOT EXISTS recall_question_id BIGINT REFERENCES recall_question(id) ON DELETE RESTRICT,
            ADD COLUMN IF NOT EXISTS ghost_question_id BIGINT REFERENCES ghost_question(id) ON DELETE RESTRICT,
            ADD COLUMN IF NOT EXISTS microdrill_question_id VARCHAR(80) REFERENCES microdrill_question(id) ON DELETE RESTRICT,
            ADD COLUMN IF NOT EXISTS ladder_question_id VARCHAR(80) REFERENCES ladder_question(id) ON DELETE RESTRICT;

        UPDATE submission SET
            card_id = generated_card_id,
            mcq_question_id = CASE WHEN modality = 'mcq' THEN multiple_choice_problem_id END,
            microdrill_question_id = CASE WHEN modality = 'microdrill' THEN exercise_id END,
            ladder_question_id = CASE WHEN modality = 'ladder' THEN exercise_id END,
            context_tags = CASE WHEN modality IN ('microdrill', 'ladder') THEN category_tags ELSE '{}' END;
        """
    )


def _constraints() -> None:
    execute_script(
        """
        ALTER TABLE submission DROP CONSTRAINT IF EXISTS submission_one_question_check;
        ALTER TABLE submission ADD CONSTRAINT submission_one_question_check CHECK (
            num_nonnulls(mcq_question_id, recall_question_id, ghost_question_id, microdrill_question_id, ladder_question_id) = 1
        );
        ALTER TABLE submission DROP CONSTRAINT IF EXISTS submission_question_modality_check;
        ALTER TABLE submission ADD CONSTRAINT submission_question_modality_check CHECK (
            (modality = 'mcq') = (mcq_question_id IS NOT NULL)
            AND (modality = 'total-recall') = (recall_question_id IS NOT NULL)
            AND (modality = 'ghost-rep') = (ghost_question_id IS NOT NULL)
            AND (modality = 'microdrill') = (microdrill_question_id IS NOT NULL)
            AND (modality = 'ladder') = (ladder_question_id IS NOT NULL)
        );

        CREATE INDEX IF NOT EXISTS idx_submission_mcq_question ON submission(mcq_question_id) WHERE mcq_question_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_submission_recall_question ON submission(recall_question_id) WHERE recall_question_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_submission_ghost_question ON submission(ghost_question_id) WHERE ghost_question_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_submission_microdrill_question ON submission(microdrill_question_id) WHERE microdrill_question_id IS NOT NULL;
        CREATE INDEX IF NOT EXISTS idx_submission_ladder_question ON submission(ladder_question_id) WHERE ladder_question_id IS NOT NULL;
        DROP INDEX IF EXISTS idx_submission_card_id_created_at;
        CREATE INDEX idx_submission_card_id_created_at
            ON submission (COALESCE(card_id, mcq_question_id, microdrill_question_id, ladder_question_id), created_at DESC);
        """
    )


def _json(value):
    """The migration connection may already decode JSON."""
    return json.loads(value) if isinstance(value, str) else value


def _restore_legacy_tags() -> None:
    """Reconstruct available card tags after main's 0020 removed the tag column.

    Per-answer context tags were already discarded and cannot be recreated.
    This temporary column lets the frozen backfill and 0022's comparison use
    the information still present on an already-migrated database.
    """
    execute_script("""
        ALTER TABLE submission ADD COLUMN IF NOT EXISTS category_tags TEXT[] NOT NULL DEFAULT '{}';
        UPDATE submission s SET category_tags = ARRAY(
            SELECT jsonb_array_elements_text(
                CASE WHEN jsonb_typeof(s.generated_card->'tags') = 'array'
                    THEN s.generated_card->'tags' ELSE '[]'::jsonb END
            )
        );
    """)


def _preserve_legacy_values() -> None:
    """Keep old per-answer facts that do not belong on a shared question row."""
    execute_script("""
        UPDATE submission SET modality_context = COALESCE(modality_context, '{}'::jsonb)
            || jsonb_build_object('legacyCorrectAnswer', correct_answer, 'legacyCard', generated_card)
        WHERE modality = 'mcq';
        UPDATE submission SET modality_context = COALESCE(modality_context, '{}'::jsonb)
            || jsonb_build_object('legacyProblemSlug', problem_slug)
        WHERE modality IN ('microdrill', 'ladder') AND problem_slug IS NOT NULL;
    """)


async def _backfill(connection) -> None:
    rows = await connection.fetch(
        """
        SELECT id, modality, category_tags, correct_answer, generated_card, problem_slug,
               multiple_choice_problem_id, exercise_id, created_at
        FROM submission ORDER BY id
        """
    )
    mcq_tags: dict[str, list[str]] = {}
    problems: list[str] = []
    for row in rows:
        modality = str(row["modality"])
        tags = [str(tag) for tag in row["category_tags"] or []]
        card = _json(row["generated_card"])
        card = card if isinstance(card, dict) else None
        if modality in CODE_MODALITIES:
            question = code_question(
                target=str(row["correct_answer"] or ""),
                category_tags=tags,
                card=card,
                problem_slug=row["problem_slug"],
            )
            question_id = await code_question_id(connection, modality, question)
            await connection.execute(
                f"UPDATE submission SET {QUESTION_COLUMNS[modality]} = $1, context_tags = $2 WHERE id = $3",
                question_id, context_tags(tags, question["tags"]), row["id"],
            )
        elif modality == "mcq":
            mcq_id = row["multiple_choice_problem_id"]
            if not mcq_id:
                problems.append(f"submission {row['id']}: an MCQ answer with no stored question")
                continue
            if mcq_id not in mcq_tags:
                # The first answer that carried the card names the question's tags and card.
                mcq_tags[mcq_id] = question_tags(tags, card_tags(card)) if card else []
                await connection.execute(
                    "UPDATE mcq_question SET tags = $1, legacy_card = $2::text::jsonb WHERE id = $3",
                    mcq_tags[mcq_id], json.dumps(card) if card else None, mcq_id,
                )
            await connection.execute(
                "UPDATE submission SET context_tags = $1 WHERE id = $2", context_tags(tags, mcq_tags[mcq_id]), row["id"],
            )
        elif modality in _EXERCISE_TABLES and not row["exercise_id"]:
            # Older microdrill answers predate stored exercises. Their exact drill prompt
            # was never saved, but the reference, source card and source problem remain.
            table = _EXERCISE_TABLES[modality]
            legacy_id = f"legacy-{modality}-{row['id']}"
            metadata = {"fromLegacySubmission": True, "cardTitle": str((card or {}).get("title") or "")}
            await connection.execute(
                f"""
                INSERT INTO {table} (id, algorithm_slug, prompt, reference, metadata, created_at)
                VALUES ($1, (SELECT algorithm_slug FROM problem WHERE slug = $2), $3, $4, $5::text::jsonb, $6)
                """,
                legacy_id, row["problem_slug"], str((card or {}).get("prompt") or ""),
                str(row["correct_answer"] or ""), json.dumps(metadata), row["created_at"],
            )
            await connection.execute(
                f"UPDATE submission SET {QUESTION_COLUMNS[modality]} = $1 WHERE id = $2",
                legacy_id, row["id"],
            )
    if problems:
        raise RuntimeError("Can't give every submission its question: " + "; ".join(problems[:20]))


def upgrade() -> None:
    _restore_legacy_tags()
    _preserve_legacy_values()
    _schema()
    connection = op.get_bind().connection.driver_connection
    await_only(_backfill(connection))
    _constraints()


def downgrade() -> None:  # pragma: no cover - forward-only
    raise NotImplementedError("0021 is forward-only")
