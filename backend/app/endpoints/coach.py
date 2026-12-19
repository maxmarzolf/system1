from fastapi import APIRouter, HTTPException, Query, WebSocket
from fastapi.responses import StreamingResponse

from app.models import (
    AdaptTargetRequest,
    AdaptTargetResponse,
    CardVariantResetResponse,
    FlowMicroDrillRequest,
    FlowMicroDrillResponse,
    FlowControlRequest,
    FlowControlResponse,
    SlidingWindowLadderRequest,
    SlidingWindowLadderResponse,
    InlineCompletionRequest,
    InlineCompletionResponse,
    CoachPracticeHistoryRequest,
    CoachPracticeHistoryResponse,
    CoachProviderDefaultResponse,
    CoachSessionPlanRequest,
    CoachSessionPlanResponse,
    MultipleChoiceDrillsRequest,
    MultipleChoiceDrillsResponse,
    SkillMapDrillsRequest,
    SkillMapDrillsResponse,
)
from app.services import inline_completion_service, live_coach_service, micro_drill_service, sliding_window_ladder_service
from app.services import coach_orchestration_service, flow_control, history_service
from app.services import problem_practice_service, target_adaptation_service

router = APIRouter(prefix="/api/coach", tags=["coach"])


@router.websocket("/live-coaching")
async def coach_live_coaching(websocket: WebSocket):
    await live_coach_service.live_coach(websocket)


@router.post("/inline-completion", response_model=InlineCompletionResponse)
async def coach_inline_completion(body: InlineCompletionRequest):
    try:
        return await inline_completion_service.generate_inline_completion(body)
    except inline_completion_service.InlineCompletionProviderUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except inline_completion_service.InlineCompletionGenerationError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@router.get("/provider-default", response_model=CoachProviderDefaultResponse)
async def coach_provider_default():
    return await coach_orchestration_service.coach_provider_default()


@router.post("/session-plan", response_model=CoachSessionPlanResponse)
async def coach_session_plan(body: CoachSessionPlanRequest):
    return await coach_orchestration_service.coach_session_plan(body)


@router.post("/history", response_model=CoachPracticeHistoryResponse)
async def coach_practice_history(body: CoachPracticeHistoryRequest):
    return await history_service.coach_practice_history(body)


@router.post("/flow-control", response_model=FlowControlResponse)
async def coach_flow_control(body: FlowControlRequest):
    return await flow_control.recommend(body)


@router.post("/skill-map-drills", response_model=SkillMapDrillsResponse)
async def coach_skill_map_drills(body: SkillMapDrillsRequest):
    return await coach_orchestration_service.coach_skill_map_drills(body)


@router.post("/skill-map-drills-stream")
async def coach_skill_map_drills_stream(body: SkillMapDrillsRequest):
    stream = await coach_orchestration_service.coach_skill_map_drills_stream(body)
    return StreamingResponse(stream, media_type="text/event-stream")


@router.get("/problem-drills", response_model=SkillMapDrillsResponse)
async def coach_random_problem_drills(
    count: int = Query(default=10, ge=1, le=30),
    tag: str | None = Query(default=None),
    core_families_only: bool = Query(default=False, alias="coreFamiliesOnly"),
    family: list[str] = Query(default=[]),
):
    if tag and tag.strip():
        return await problem_practice_service.problem_drills_for_tag(tag.strip(), count)
    try:
        return await problem_practice_service.random_problem_drills(
            count, core_families_only=core_families_only, family_slugs=family if core_families_only else None
        )
    except problem_practice_service.UnknownFamiliesError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/problem-drills/{algorithm_slug}", response_model=SkillMapDrillsResponse)
async def coach_problem_drills(algorithm_slug: str):
    return await problem_practice_service.problem_drills_for_algorithm(algorithm_slug)


@router.get("/playlist-drills/{playlist_slug}", response_model=SkillMapDrillsResponse)
async def coach_static_playlist_drills(
    playlist_slug: str,
    order: str = Query(default="curated"),
):
    return await problem_practice_service.static_playlist_drills(playlist_slug, order)


@router.post("/multiple-choice-drills", response_model=MultipleChoiceDrillsResponse)
async def coach_multiple_choice_drills(body: MultipleChoiceDrillsRequest):
    return await coach_orchestration_service.coach_multiple_choice_drills(body)


@router.post("/micro-drill", response_model=FlowMicroDrillResponse)
async def coach_micro_drill(body: FlowMicroDrillRequest):
    try:
        return await micro_drill_service.generate_flow_micro_drill(body)
    except micro_drill_service.MicroDrillGenerationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/sliding-window-ladder", response_model=SlidingWindowLadderResponse)
async def coach_sliding_window_ladder(body: SlidingWindowLadderRequest):
    try:
        return await sliding_window_ladder_service.generate_ladder_question(body)
    except sliding_window_ladder_service.LadderGenerationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.post("/adapt-target", response_model=AdaptTargetResponse)
async def coach_adapt_target(body: AdaptTargetRequest):
    return await target_adaptation_service.adapt_target(body)


@router.delete("/card-variant/{card_id}", response_model=CardVariantResetResponse)
async def coach_reset_card_variant(card_id: str):
    return await target_adaptation_service.reset_card_variant(card_id)
