from __future__ import annotations

from typing import cast

from app.repositories.base import acquire_connection
from app.repositories.types import ProblemPracticeRow

_PROBLEM_PRACTICE_SELECT = """
    SELECT
        p.slug,
        p.title,
        p.difficulty,
        p.description,
        p.code,
        p.tags,
        p.leetcode_examples,
        p.algorithm_slug,
        a.name AS algorithm_name,
        p.display_order
    FROM problem p
    JOIN algorithm a ON a.slug = p.algorithm_slug
"""

_CORE_PRACTICE_FILTER = "p.source_type IN ('core-catalog', 'core-meta')"


async def fetch_problem_practice_rows(algorithm_slug: str) -> list[ProblemPracticeRow]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            f"""
            {_PROBLEM_PRACTICE_SELECT}
            WHERE {_CORE_PRACTICE_FILTER}
              AND p.algorithm_slug = $1
            ORDER BY p.display_order ASC
            """,
            algorithm_slug,
        )
    return [cast(ProblemPracticeRow, dict(row)) for row in rows]


async def fetch_problem_practice_rows_by_tag(
    tag_slug: str, count: int, *, exclude_algorithms: list[str] | None = None
) -> list[ProblemPracticeRow]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            f"""
            {_PROBLEM_PRACTICE_SELECT}
            WHERE {_CORE_PRACTICE_FILTER}
              AND p.tags && ARRAY[$1]::text[]
              AND NOT (p.algorithm_slug = ANY($3::text[]))
            ORDER BY p.display_order ASC
            LIMIT $2
            """,
            tag_slug,
            count,
            exclude_algorithms or [],
        )
    return [cast(ProblemPracticeRow, dict(row)) for row in rows]


async def fetch_random_problem_practice_rows(
    count: int, *, exclude_algorithms: list[str] | None = None
) -> list[ProblemPracticeRow]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            f"""
            {_PROBLEM_PRACTICE_SELECT}
            WHERE {_CORE_PRACTICE_FILTER}
              AND NOT (p.algorithm_slug = ANY($2::text[]))
            ORDER BY random()
            LIMIT $1
            """,
            count,
            exclude_algorithms or [],
        )
    return [cast(ProblemPracticeRow, dict(row)) for row in rows]
