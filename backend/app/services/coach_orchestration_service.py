from __future__ import annotations

from app.core.llm import resolve_llm_provider
from app.models import CoachProviderDefaultResponse, CoachSessionPlanRequest
from app.services import session_service


async def coach_provider_default():
    configured = resolve_llm_provider("")
    return CoachProviderDefaultResponse(provider=configured)


async def coach_session_plan(body: CoachSessionPlanRequest):
    return await session_service.coach_session_plan(body)
