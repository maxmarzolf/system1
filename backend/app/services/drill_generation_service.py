from __future__ import annotations

from collections.abc import AsyncIterator

from app.core.generator import (
    GeneratorRuntime,
    GeneratorTuning,
    SkillMapDrillGenerator,
)
from app.core.llm import (
    call_llm_json as _call_llm_json,
    llm_provider_available as _llm_provider_available,
    llm_provider_label as _llm_provider_label,
    resolve_available_llm_provider as _resolve_available_llm_provider,
)
from app.models import SkillMapDrillsRequest
from app.services import app_settings_service
from app.services.contracts import PersistSkillMapDrills, SkillMapProgressSummary

import logging

logger = logging.getLogger(__name__)

def _make_skill_map_drill_generator(
    persist_skill_map_drills: PersistSkillMapDrills,
) -> SkillMapDrillGenerator:
    runtime = GeneratorRuntime(
        call_llm_json=_call_llm_json,
        persist_skill_map_drills=persist_skill_map_drills,
        logger=logger,
    )
    return SkillMapDrillGenerator(
        runtime=runtime,
        tuning=GeneratorTuning.from_settings(),
    )


async def _with_server_specimen(body: SkillMapDrillsRequest) -> SkillMapDrillsRequest:
    """Generated cards use the specimen style set on /admin, not what the request carries."""
    generation = await app_settings_service.generation()
    return body.model_copy(update={"specimenTuning": generation.specimen.model_dump()})


async def coach_skill_map_drills(
    body: SkillMapDrillsRequest,
    progress_summary: SkillMapProgressSummary,
    persist_skill_map_drills: PersistSkillMapDrills,
):
    body = await _with_server_specimen(body)
    provider = _resolve_available_llm_provider(body.llmProvider)
    skill_map_drill_generator = _make_skill_map_drill_generator(persist_skill_map_drills)
    return await skill_map_drill_generator.generate_response(
        body=body,
        progress_summary=progress_summary,
        provider=provider,
        provider_label=_llm_provider_label(provider),
        provider_available=_llm_provider_available(provider),
    )


async def coach_skill_map_drills_stream(
    body: SkillMapDrillsRequest,
    progress_summary: SkillMapProgressSummary,
    persist_skill_map_drills: PersistSkillMapDrills,
) -> AsyncIterator[str]:
    body = await _with_server_specimen(body)
    provider = _resolve_available_llm_provider(body.llmProvider)
    skill_map_drill_generator = _make_skill_map_drill_generator(persist_skill_map_drills)
    return skill_map_drill_generator.stream_response(
        body=body,
        progress_summary=progress_summary,
        provider=provider,
        provider_label=_llm_provider_label(provider),
        provider_available=_llm_provider_available(provider),
    )
