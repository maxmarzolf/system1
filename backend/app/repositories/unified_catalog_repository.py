from __future__ import annotations

import json
from typing import Any

from app.contracts.catalog_ids import problem_slug_candidates
from app.repositories.base import acquire_connection


async def fetch_static_playlist_drills(playlist_slug: str, order_slug: str) -> list[dict[str, Any]]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            """
            SELECT p.problem_slug AS id, p.card->>'questionType' AS question_type,
                   p.title, p.card->>'difficulty' AS difficulty,
                   p.question AS prompt, p.target AS solution, p.card->>'missing' AS missing,
                   p.card->>'hint' AS hint,
                   ARRAY(SELECT jsonb_array_elements_text(COALESCE(p.card->'tags', '[]'::jsonb))) AS tags,
                   p.card->'generationContext' AS metadata, ppo.metadata AS playlist_metadata
            FROM playlist_problem_order ppo
            JOIN recall_question p ON p.id = ppo.recall_question_id
            WHERE ppo.playlist_slug = $1 AND ppo.order_slug = $2
            ORDER BY ppo.position ASC
            """,
            playlist_slug,
            order_slug,
        )
    return [dict(row) for row in rows]


async def fetch_playlist_catalog_rows() -> list[dict[str, Any]]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            """
            SELECT pl.slug, pl.title, pl.description, pl.show_on_skill_map,
                   pl.static_deck, p.problem_slug AS id, p.title AS item_title,
                   p.card->'generationContext' AS item_metadata
            FROM playlist pl
            JOIN playlist_problem_order ppo
              ON ppo.playlist_slug = pl.slug AND ppo.order_slug = 'curated'
            JOIN recall_question p ON p.id = ppo.recall_question_id
            ORDER BY pl.slug ASC, ppo.position ASC
            """
        )
    return [dict(row) for row in rows]


async def delete_static_playlist_aliases(slugs: list[str]) -> None:
    if not slugs:
        return

    async with acquire_connection() as conn:
        await conn.execute(
            """
            DELETE FROM playlist
            WHERE static_deck = TRUE
              AND slug = ANY($1::text[])
            """,
            slugs,
        )


async def upsert_generated_recall_question(
    *, card_id: str, question_type: str, title: str, difficulty: str,
    prompt: str, solution: str, missing: str, hint: str, tags: list[str],
    generation_context_json: str,
) -> None:
    card = {
        "difficulty": difficulty,
        "sourceType": "generated-llm",
        "questionType": question_type,
        "missing": missing,
        "hint": hint,
        "tags": tags,
        "leetcodeExamples": [],
        "generationContext": json.loads(generation_context_json),
    }
    async with acquire_connection() as conn:
        await conn.execute(
            """
            INSERT INTO recall_question (
                problem_slug, algorithm_slug, title, question, target,
                target_kind, card, content_hash
            )
            VALUES (
                $1,
                COALESCE((SELECT slug FROM algorithm WHERE slug = ANY($5::text[]) LIMIT 1), 'meta'),
                $2, $3, $4, 'catalog', $6::jsonb,
                md5('catalog:' || $1::varchar) || md5('catalog-v2:' || $1::varchar)
            )
            ON CONFLICT (content_hash) DO UPDATE SET
                problem_slug = EXCLUDED.problem_slug,
                algorithm_slug = EXCLUDED.algorithm_slug, title = EXCLUDED.title,
                question = EXCLUDED.question, target = EXCLUDED.target,
                target_kind = EXCLUDED.target_kind, card = EXCLUDED.card
            """,
            card_id, title, prompt, solution, tags, json.dumps(card),
        )


async def seed_static_playlist(
    *, slug: str, title: str, description: str, show_on_skill_map: bool,
    items: list[dict[str, Any]], orderings: dict[str, list[str]],
) -> None:
    problem_rows = []
    for item in items:
        metadata = dict(item.get("metadata", {}))
        metadata.update({
            "templatePrompts": item.get("templatePrompts", {}),
            "templateTargets": item.get("templateTargets", {}),
            "plainEnglishPromptDetail": item.get("plainEnglishPromptDetail", {}),
            "skeletonApplicability": item.get("skeletonApplicability"),
        })
        examples = metadata.get("plainEnglishPromptDetail", {}).get("leetcodeExamples", [])
        prompt = str((metadata.get("templatePrompts") or {}).get("algorithm") or item["prompt"])
        target = str((metadata.get("templateTargets") or {}).get("algorithm") or item["solution"])
        target = target.replace("{{missing}}", str(item["missing"]))
        card = {
            "difficulty": item["difficulty"],
            "sourceType": "static-playlist",
            "questionType": item.get("questionType", "playlist:static"),
            "missing": item["missing"],
            "hint": item["hint"],
            "tags": item["tags"],
            "leetcodeExamples": examples,
            "generationContext": metadata,
        }
        problem_rows.append((
            item["id"], item.get("family") or "meta", item["title"],
            prompt, target, json.dumps(card),
        ))

    items_by_id = {str(item["id"]): item for item in items}
    order_rows = [
        (
            slug, order_slug, item_id, position, json.dumps(items_by_id[item_id].get("playlistMetadata", {})),
        )
        for order_slug, ordered_ids in orderings.items()
        for position, item_id in enumerate(ordered_ids)
    ]

    async with acquire_connection() as conn:
        async with conn.transaction():
            await conn.execute(
                """
                INSERT INTO playlist (slug, title, description, show_on_skill_map, static_deck, updated_at)
                VALUES ($1, $2, $3, $4, TRUE, NOW())
                ON CONFLICT (slug) DO UPDATE SET title = EXCLUDED.title,
                    description = EXCLUDED.description,
                    show_on_skill_map = EXCLUDED.show_on_skill_map,
                    static_deck = TRUE, updated_at = NOW()
                """,
                slug, title, description, show_on_skill_map,
            )
            await conn.executemany(
                """
                INSERT INTO recall_question (
                    problem_slug, algorithm_slug, title, question, target,
                    target_kind, card, content_hash
                )
                VALUES ($1, COALESCE((SELECT slug FROM algorithm WHERE slug = $2), 'meta'),
                        $3, $4, $5, 'catalog', $6::jsonb,
                        md5('catalog:' || $1::varchar) || md5('catalog-v2:' || $1::varchar))
                ON CONFLICT (content_hash) DO UPDATE SET
                    problem_slug = EXCLUDED.problem_slug,
                    algorithm_slug = EXCLUDED.algorithm_slug, title = EXCLUDED.title,
                    question = EXCLUDED.question, target = EXCLUDED.target,
                    target_kind = EXCLUDED.target_kind, card = EXCLUDED.card
                """,
                problem_rows,
            )
            await conn.execute("DELETE FROM playlist_problem_order WHERE playlist_slug = $1", slug)
            await conn.executemany(
                """
                INSERT INTO playlist_problem_order (
                    playlist_slug, order_slug, recall_question_id, position, metadata
                ) VALUES ($1, $2,
                    (SELECT id FROM recall_question WHERE problem_slug = $3 AND target_kind = 'catalog'),
                    $4, $5::jsonb)
                """,
                order_rows,
            )


async def fetch_recall_question_for_cards(card_ids: list[str | None]) -> dict[str, Any] | None:
    """The stored recall question a card was served from."""
    candidates = problem_slug_candidates(card_ids)
    if not candidates:
        return None
    async with acquire_connection() as conn:
        row = await conn.fetchrow(
            """
            SELECT problem_slug AS slug, algorithm_slug, title, question AS prompt, target,
                   card->>'missing' AS missing, card->'generationContext' AS generation_context
            FROM recall_question
            WHERE target_kind = 'catalog' AND problem_slug = ANY($1::text[])
            ORDER BY array_position($1::text[], problem_slug::text)
            LIMIT 1
            """,
            candidates,
        )
    if row is None:
        return None
    record = dict(row)
    context = record.get("generation_context")
    record["generation_context"] = json.loads(context) if isinstance(context, str) else (context or {})
    return record


async def fetch_recall_samples(limit: int = 60) -> list[dict[str, Any]]:
    """Core catalog questions, for trying a recall signal draft on /admin."""
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            """
            SELECT problem_slug AS slug, title, question AS prompt, target,
                   card->>'missing' AS missing, card->'generationContext' AS generation_context
            FROM recall_question
            WHERE target_kind = 'catalog' AND card->>'sourceType' IN ('core-catalog', 'core-meta')
            ORDER BY algorithm_slug, (card->>'displayOrder')::integer NULLS LAST, problem_slug
            LIMIT $1
            """,
            limit,
        )
    samples = []
    for row in rows:
        record = dict(row)
        context = record.get("generation_context")
        record["generation_context"] = json.loads(context) if isinstance(context, str) else (context or {})
        samples.append(record)
    return samples
