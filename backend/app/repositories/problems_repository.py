from __future__ import annotations

from typing import cast

from app.repositories.base import acquire_connection
from app.repositories.types import ProblemPracticeRow

_PROBLEM_PRACTICE_SELECT = """
    SELECT
        p.problem_slug AS slug,
        p.title,
        p.card->>'difficulty' AS difficulty,
        p.prompt,
        p.prompt AS description,
        p.target AS code,
        ARRAY(SELECT jsonb_array_elements_text(COALESCE(p.card->'tags', '[]'::jsonb))) AS tags,
        p.card->'leetcodeExamples' AS leetcode_examples,
        p.algorithm_slug,
        a.name AS algorithm_name,
        (p.card->>'displayOrder')::integer AS display_order
    FROM recall_question p
    JOIN algorithm a ON a.slug = p.algorithm_slug
"""

_CORE_PRACTICE_FILTER = "p.target_kind = 'catalog' AND p.card->>'sourceType' IN ('core-catalog', 'core-meta')"


async def fetch_problem_practice_rows(algorithm_slug: str) -> list[ProblemPracticeRow]:
    async with acquire_connection() as conn:
        rows = await conn.fetch(
            f"""
            {_PROBLEM_PRACTICE_SELECT}
            WHERE {_CORE_PRACTICE_FILTER}
              AND p.algorithm_slug = $1
            ORDER BY (p.card->>'displayOrder')::integer ASC NULLS LAST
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
              AND (p.card->'tags') ? $1::text
              AND NOT (p.algorithm_slug = ANY($3::text[]))
            ORDER BY (p.card->>'displayOrder')::integer ASC NULLS LAST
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
