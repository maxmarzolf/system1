"""Service layer for per-card learner target adaptation and persistence.

Coordinates:
- Tier 1 deterministic AST naming adaptation (``core.target_adaptation``).
- Tier 2 LLM viability gate + idiom completion (``core.generator.target_adaptation``).
- Overlaying persisted per-card variants onto catalog/deck cards across all modalities.
- Persisting verified variants only when the learner completes a ghost rep or passes total recall.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import code_checks
from app.core.generator.target_adaptation import evaluate_idiom_adaptation
from app.core.target_adaptation import (
    adapt_target_deterministic,
    extract_naming_map,
    normalize_code,
)
from app.models import AdaptTargetRequest, AdaptTargetResponse, CardVariantResetResponse
from app.repositories import card_learner_variant_repository

logger = logging.getLogger(__name__)


async def _safe_fetch_variants(card_ids: list[str]) -> dict[str, dict[str, Any]]:
    try:
        return await card_learner_variant_repository.fetch_variants_for_cards(card_ids)
    except (AssertionError, Exception) as error:
        logger.debug("Skipping learner variant lookup: %s", error)
        return {}


async def fetch_saved_variant_target(card_id: str | None) -> str | None:
    """Return the persisted learner target for ``card_id``, or ``None`` if unset or DB unavailable."""
    if not card_id or not card_id.strip():
        return None
    try:
        row = await card_learner_variant_repository.fetch_variant(card_id)
    except (AssertionError, Exception) as error:
        logger.debug("Skipping learner variant fetch for %s: %s", card_id, error)
        return None
    if not row:
        return None
    target = normalize_code(row.get("adapted_target") or "")
    return target or None


def _overlay_drill_target(drill: dict[str, Any], adapted_target: str) -> dict[str, Any]:
    """Return a copy of ``drill`` with its code targets overlaid by ``adapted_target``."""
    updated = dict(drill)
    updated["solution"] = adapted_target
    template_targets = dict(drill.get("templateTargets") or {})
    template_targets["algorithm"] = adapted_target
    template_targets["inline"] = adapted_target
    template_targets["coreShape"] = adapted_target
    updated["templateTargets"] = template_targets
    return updated


async def apply_learner_variants(drills: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Overlay persisted per-card learner variants onto a list of drill dicts (canonical stays untouched)."""
    if not drills:
        return drills
    card_ids = [str(drill.get("id") or "") for drill in drills if drill.get("id")]
    variants = await _safe_fetch_variants(card_ids)
    if not variants:
        return drills
    result: list[dict[str, Any]] = []
    for drill in drills:
        card_id = str(drill.get("id") or "")
        variant = variants.get(card_id)
        if variant and variant.get("adapted_target"):
            result.append(_overlay_drill_target(drill, str(variant["adapted_target"])))
        else:
            result.append(drill)
    return result


async def adapt_target(body: AdaptTargetRequest) -> AdaptTargetResponse:
    """Adapt ``referenceTarget`` to the learner's naming and (when viable) idiom.

    Does NOT persist on its own: persistence happens only once the learner completes a ghost rep
    or passes total recall with the adapted target (the verified-sound guardrail).
    """
    reference = normalize_code(body.referenceTarget)
    learner_code = body.learnerCode or ""
    if not reference or not learner_code.strip():
        return AdaptTargetResponse(adaptedTarget=reference, adaptedBy="none", viable=True)

    tier1 = adapt_target_deterministic(reference, learner_code)
    has_naming = bool(tier1.naming_map) and tier1.adapted_target != reference

    if not tier1.divergent:
        return AdaptTargetResponse(
            adaptedTarget=tier1.adapted_target,
            adaptedBy="naming" if has_naming else "none",
            viable=True,
            namingMap=tier1.naming_map,
        )

    if not body.allowLlm:
        return AdaptTargetResponse(
            adaptedTarget=tier1.adapted_target,
            adaptedBy="naming" if has_naming else "none",
            viable=False,
            namingMap=tier1.naming_map,
            reason="Structural divergence skipped while LLM adaptation is disabled.",
        )

    # Tier 2: LLM viability gate + idiom completion, anchored on the Tier 1 named reference.
    idiom = await evaluate_idiom_adaptation(
        card_title=body.cardTitle,
        prompt=body.prompt,
        reference_target=tier1.adapted_target,
        learner_code=learner_code,
        provider=body.llmProvider,
    )
    if idiom is not None and idiom.viable and idiom.adapted_target:
        return AdaptTargetResponse(
            adaptedTarget=idiom.adapted_target,
            adaptedBy="idiom",
            viable=True,
            namingMap=tier1.naming_map,
            reason=idiom.reason,
        )

    # Dead-end misconception or LLM unavailable: reject structural adaptation, keep verified Tier 1 names.
    return AdaptTargetResponse(
        adaptedTarget=tier1.adapted_target,
        adaptedBy="naming" if has_naming else "none",
        viable=False if (idiom is not None and not idiom.viable) else True,
        namingMap=tier1.naming_map,
        reason=idiom.reason if idiom is not None else "",
    )


async def persist_verified_variant(
    *,
    card_id: str | None,
    canonical_reference: str | None,
    verified_code: str | None,
    modality: str,
) -> None:
    """Persist a verified learner variant after a passing recall or completed ghost rep."""
    normalized_card_id = (card_id or "").strip()
    if not normalized_card_id:
        return
    candidate = normalize_code(verified_code or "")
    if not candidate or code_checks.is_blank(candidate) or not code_checks.parses(candidate):
        return
    canonical = normalize_code(canonical_reference or "")
    if canonical and code_checks.missing_return(canonical, candidate):
        return

    try:
        if canonical and candidate == canonical:
            # Learner returned to canonical style; clear any previous variant.
            await card_learner_variant_repository.delete_variant(normalized_card_id)
            return

        naming_map = extract_naming_map(canonical, candidate) if canonical else {}
        if canonical and code_checks.structural_match(canonical, candidate):
            source = "naming"
        elif modality == "ghost-rep":
            source = "completed_ghost"
        else:
            source = "passed_recall"

        await card_learner_variant_repository.upsert_variant(
            card_id=normalized_card_id,
            adapted_target=candidate,
            source=source,
            naming_map=naming_map,
        )
    except (AssertionError, Exception) as error:
        logger.debug("Skipping learner variant persistence for %s: %s", normalized_card_id, error)


async def reset_card_variant(card_id: str) -> CardVariantResetResponse:
    removed = await card_learner_variant_repository.delete_variant(card_id)
    return CardVariantResetResponse(cardId=card_id.strip(), reset=removed)
