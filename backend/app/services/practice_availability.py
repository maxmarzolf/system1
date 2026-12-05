"""Which modalities and algorithms practice may use, from the ``practice`` settings on /admin.

A switched-off modality or algorithm is never offered, generated or graded: decks leave it out,
the adaptive flow skips it, and a request for it raises ``PracticeDisabledError`` (a 409).
Past answers are untouched; history and Journey still show them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.contracts.errors import PracticeDisabledError
from app.core.signals.defaults import DEFAULT_ALGORITHM
from app.core.taxonomy import algorithm_slug_for_tags
from app.repositories import signal_definition_repository
from app.services import app_settings_service

MODALITY_LABELS = {
    "mcq": "Multiple choice",
    "total-recall": "Total recall",
    "ghost-rep": "Ghost reps",
    "microdrill": "Microdrills",
    "ladder": "The ladder",
}


@dataclass(frozen=True)
class Availability:
    disabled_modalities: frozenset[str] = frozenset()
    disabled_algorithms: frozenset[str] = frozenset()

    def modality_enabled(self, modality: str) -> bool:
        return modality not in self.disabled_modalities

    def algorithm_enabled(self, algorithm_slug: str | None) -> bool:
        # An answer or card with no known algorithm is never blocked by an algorithm switch.
        return not algorithm_slug or algorithm_slug == DEFAULT_ALGORITHM or algorithm_slug not in self.disabled_algorithms

    def drill_enabled(self, drill: dict[str, Any]) -> bool:
        tags = [str(tag) for tag in drill.get("tags") or []]
        return self.algorithm_enabled(drill.get("algorithmSlug") or algorithm_slug_for_tags(tags))

    def drills(self, drills: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        return [drill for drill in drills if self.drill_enabled(drill)]


async def availability() -> Availability:
    practice = await app_settings_service.practice()
    return Availability(frozenset(practice.disabledModalities), frozenset(practice.disabledAlgorithms))


async def algorithm_slugs_by_name() -> dict[str, str]:
    """Algorithm display names (lowercased) and slugs, both mapped to the slug."""
    rows = await signal_definition_repository.fetch_algorithms()
    return {**{row["name"].strip().lower(): row["slug"] for row in rows}, **{row["slug"]: row["slug"] for row in rows}}


def ensure_enabled(available: Availability, modality: str | None = None, algorithm_slug: str | None = None) -> None:
    if modality and not available.modality_enabled(modality):
        label = MODALITY_LABELS.get(modality, modality)
        raise PracticeDisabledError("modality_disabled", modality, f"{label} is switched off in /admin.")
    if not available.algorithm_enabled(algorithm_slug):
        raise PracticeDisabledError("algorithm_disabled", str(algorithm_slug), f"{algorithm_slug} is switched off in /admin.")


async def require(modality: str | None = None, algorithm_slug: str | None = None) -> Availability:
    """Raise if ``modality`` or ``algorithm_slug`` is switched off; returns the availability for further filtering."""
    available = await availability()
    ensure_enabled(available, modality, algorithm_slug)
    return available
