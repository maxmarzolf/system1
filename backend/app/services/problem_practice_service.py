from __future__ import annotations

import json

from app.core.core_algorithm_practice import build_core_algorithm_drill
from app.core.static_playlists import build_static_playlist_drills, normalize_static_playlist_slug
from app.core.taxonomy_catalog import ALGORITHMS
from app.repositories.problems_repository import (
    fetch_problem_practice_rows,
    fetch_problem_practice_rows_by_tag,
    fetch_random_problem_practice_rows,
)
from app.repositories.unified_catalog_repository import fetch_static_playlist_drills
from app.services import practice_availability, target_adaptation_service


class UnknownFamiliesError(ValueError):
    """A random-deck request named core algorithm families that don't exist."""


def _json_object(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


async def random_problem_drills(count: int, *, core_families_only: bool = False, family_slugs: list[str] | None = None):
    safe_count = max(1, min(int(count or 10), 30))
    if core_families_only:
        invalid = sorted(set(family_slugs or []) - (set(ALGORITHMS) - {"meta"}))
        if invalid:
            raise UnknownFamiliesError(f"Unknown core algorithm families: {', '.join(invalid)}")
    available = await practice_availability.availability()
    rows = await fetch_random_problem_practice_rows(
        safe_count,
        exclude_algorithms=sorted(available.disabled_algorithms),
        core_families_only=core_families_only,
        family_slugs=family_slugs if core_families_only else None,
    )
    drills = await target_adaptation_service.apply_learner_variants([build_core_algorithm_drill(row) for row in rows])
    return {
        "drills": drills,
        "llmUsed": False,
    }

async def problem_drills_for_tag(tag: str, count: int):
    safe_count = max(1, min(int(count or 10), 30))
    available = await practice_availability.availability()
    rows = await fetch_problem_practice_rows_by_tag(tag, safe_count, exclude_algorithms=sorted(available.disabled_algorithms))
    drills = await target_adaptation_service.apply_learner_variants([build_core_algorithm_drill(row) for row in rows])
    return {
        "drills": drills,
        "llmUsed": False,
    }

async def problem_drills_for_algorithm(algorithm_slug: str):
    await practice_availability.require(algorithm_slug=algorithm_slug)
    rows = await fetch_problem_practice_rows(algorithm_slug)
    drills = await target_adaptation_service.apply_learner_variants([build_core_algorithm_drill(row) for row in rows])
    return {
        "drills": drills,
        "llmUsed": False,
    }

async def static_playlist_drills(playlist_slug: str, order: str = "curated"):
    available = await practice_availability.availability()
    result = await _static_playlist_drills(playlist_slug, order)
    drills = await target_adaptation_service.apply_learner_variants(available.drills(result["drills"]))
    return {**result, "drills": drills}


async def _static_playlist_drills(playlist_slug: str, order: str):
    normalized_slug = normalize_static_playlist_slug(playlist_slug)
    try:
        rows = await fetch_static_playlist_drills(normalized_slug, order)
    except AssertionError:
        rows = []
    if rows:
        drills = []
        for row in rows:
            metadata = _json_object(row.get("metadata"))
            playlist_metadata = _json_object(row.get("playlist_metadata"))
            drill = {
                "id": row["id"],
                "questionType": row["question_type"],
                "title": row["title"],
                "difficulty": row["difficulty"],
                "prompt": row["prompt"],
                "solution": row["solution"],
                "missing": row["missing"],
                "hint": row["hint"],
                "tags": list(row["tags"] or []),
                **metadata,
            }
            skeleton_applicability = playlist_metadata.get("skeletonApplicability")
            if skeleton_applicability:
                drill["skeletonApplicability"] = skeleton_applicability
            drills.append(drill)
        return {"drills": drills, "llmUsed": False}

    return build_static_playlist_drills(normalized_slug, order) or {
        "drills": [],
        "llmUsed": False,
    }
