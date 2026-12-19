from __future__ import annotations

import hashlib
import inspect
import json
import logging
from typing import Any

import asyncpg

from app.config import settings
from app.core import core_algorithms, core_meta
from app.core.core_algorithm_catalog import CORE_ALGORITHM_CATALOG, CORE_META_CATALOG
from app.core.taxonomy_catalog import ALGORITHMS
from app.db import close_pool, get_pool, open_pool  # noqa: F401 - get_pool re-exported for callers
from app.migrations.runner import upgrade_to_head
from app.repositories import unified_catalog_repository
from app.services import unified_catalog_service
from app.services.signal_registry_service import seed_signal_definitions

logger = logging.getLogger(__name__)

# Session advisory lock held for migrate + seed, so concurrent boots run them one at a time.
BOOT_LOCK_KEY = 0x5157_5345  # "SYSE"
CATALOG_SEED_KEY = "catalog"

async def connect() -> asyncpg.Pool:
    """Open the pool, then migrate and seed under an advisory lock."""
    pool = await open_pool(settings.database_url)
    async with pool.acquire() as lock_conn:
        await lock_conn.execute("SELECT pg_advisory_lock($1)", BOOT_LOCK_KEY)
        try:
            await upgrade_to_head(settings.database_url)
            await _seed_catalog(pool)
            await seed_signal_definitions()
        finally:
            await lock_conn.execute("SELECT pg_advisory_unlock($1)", BOOT_LOCK_KEY)
    return pool


async def disconnect() -> None:
    await close_pool()


async def _seed_catalog(db_pool: asyncpg.Pool) -> None:
    """Write the code catalogs (taxonomy, core questions, static playlists) when they changed.

    The hash covers the catalog data and the seeding code itself, so an
    unchanged boot reads one row and writes nothing. Delete the ``seed_state``
    row to force a reseed.
    """

    taxonomy = _taxonomy_rows()
    playlists = unified_catalog_service.build_static_playlist_seeds()
    digest = _catalog_hash(
        taxonomy,
        playlists,
        inspect.getsource(_write_taxonomy),
        inspect.getsource(unified_catalog_service),
        inspect.getsource(unified_catalog_repository.seed_static_playlist),
    )
    async with db_pool.acquire() as conn:
        stored = await conn.fetchval("SELECT hash FROM seed_state WHERE key = $1", CATALOG_SEED_KEY)
    if stored == digest:
        logger.info("Catalog seed unchanged (%s); skipping", digest[:12])
        return

    await _seed_taxonomy(db_pool, taxonomy)
    await unified_catalog_service.seed_canonical_catalog(playlists)
    async with db_pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO seed_state (key, hash, updated_at) VALUES ($1, $2, NOW())
            ON CONFLICT (key) DO UPDATE SET hash = EXCLUDED.hash, updated_at = NOW()
            """,
            CATALOG_SEED_KEY,
            digest,
        )
    logger.info("Catalog seeded (%s)", digest[:12])


def _catalog_hash(*parts: Any) -> str:
    payload = json.dumps(parts, sort_keys=True, default=_json_default, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _json_default(value: Any) -> Any:
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=str)
    return str(value)


def _taxonomy_rows() -> dict[str, list[tuple[Any, ...]]]:
    """Rows for algorithm families and core recall questions."""
    problem_rows: list[tuple[Any, ...]] = []

    catalog_sources = (
        (core_algorithms, CORE_ALGORITHM_CATALOG),
        (core_meta, CORE_META_CATALOG),
    )
    problem_index = 0
    for source_module, catalog in catalog_sources:
        for problem_slug, meta in catalog.items():
            problem_index += 1
            source_name = str(meta.get("sourceName") or problem_slug)
            code = inspect.getsource(getattr(source_module, source_name)).strip()
            problem_rows.append(
                (
                    problem_slug,
                    meta["algorithm"],
                    meta["title"],
                    meta["difficulty"],
                    meta["description"],
                    code,
                    list(meta["tags"]),
                    json.dumps(list(meta["leetcodeExamples"])),
                    problem_index,
                    "core-meta" if "core-meta" in meta["tags"] else "core-catalog",
                )
            )
    return {
        "algorithm": [
            (slug, name, order)
            for order, (slug, name) in enumerate(ALGORITHMS.items(), start=1)
        ],
        "recall_question": problem_rows,
    }


async def _seed_taxonomy(db_pool: asyncpg.Pool, rows: dict[str, list[tuple[Any, ...]]] | None = None) -> None:
    rows = rows if rows is not None else _taxonomy_rows()
    async with db_pool.acquire() as conn:
        async with conn.transaction():
            await _write_taxonomy(conn, rows)


async def _write_taxonomy(conn: asyncpg.Connection, rows: dict[str, list[tuple[Any, ...]]]) -> None:
    await conn.executemany(
        """
        INSERT INTO algorithm (slug, name, display_order, updated_at)
        VALUES ($1, $2, $3, NOW())
        ON CONFLICT (slug) DO UPDATE SET
            name = EXCLUDED.name,
            display_order = EXCLUDED.display_order,
            updated_at = NOW()
        """,
        rows["algorithm"],
    )
    catalog_rows = []
    for slug, algorithm, title, difficulty, prompt, target, tags, examples, order, source_type in rows["recall_question"]:
        card = {
            "difficulty": difficulty,
            "sourceType": source_type,
            "questionType": "skill-map",
            "missing": "# core meta complete" if source_type == "core-meta" else "# core algorithm complete",
            "hint": prompt or "Recall the reusable algorithm shape.",
            "tags": tags,
            "leetcodeExamples": json.loads(examples),
            "generationContext": {},
            "displayOrder": order,
        }
        catalog_rows.append((slug, algorithm, title, prompt, target, json.dumps(card)))
    await conn.executemany(
        """
        INSERT INTO recall_question
            (problem_slug, algorithm_slug, title, question, target,
             target_kind, card, content_hash)
            VALUES ($1, $2, $3, $4, $5, 'catalog', $6::jsonb,
                md5('catalog:' || $1::varchar) || md5('catalog-v2:' || $1::varchar))
        ON CONFLICT (content_hash) DO UPDATE SET
            problem_slug = EXCLUDED.problem_slug,
            algorithm_slug = EXCLUDED.algorithm_slug,
            title = EXCLUDED.title,
            question = EXCLUDED.question,
            target = EXCLUDED.target,
            target_kind = EXCLUDED.target_kind,
            card = EXCLUDED.card
        """,
        catalog_rows,
    )

    # Keep retired catalog questions if an answer snapshot still names them.
    current_slugs = [row[0] for row in rows["recall_question"]]
    await conn.execute(
        """
        DELETE FROM recall_question p
        WHERE p.target_kind = 'catalog'
          AND p.card->>'sourceType' IN ('core-catalog', 'core-meta')
          AND p.problem_slug <> ALL($1::text[])
          AND NOT EXISTS (SELECT 1 FROM recall_question q WHERE q.problem_slug = p.problem_slug AND q.target_kind IS DISTINCT FROM 'catalog')
          AND NOT EXISTS (SELECT 1 FROM ghost_question q WHERE q.problem_slug = p.problem_slug)
        """,
        current_slugs,
    )
    kept = await conn.fetch(
        "SELECT problem_slug AS slug FROM recall_question WHERE target_kind = 'catalog' AND card->>'sourceType' IN ('core-catalog', 'core-meta') AND problem_slug <> ALL($1::text[])",
        current_slugs,
    )
    if kept:
        logger.warning(
            "Kept %d retired core question(s) that still have submissions: %s",
            len(kept),
            ", ".join(row["slug"] for row in kept),
        )
