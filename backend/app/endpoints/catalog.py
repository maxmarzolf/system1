from fastapi import APIRouter

from app.services import app_settings_service, catalog_service
from app.api_schemas import JourneySettings, PlaylistCatalogResponse, PracticeSettings

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("/playlists", response_model=PlaylistCatalogResponse)
async def get_playlist_catalog():
    return await catalog_service.get_playlist_catalog()


@router.get("/practice-settings", response_model=PracticeSettings)
async def get_practice_settings():
    """What the practice screen asks for, set on /admin."""
    return (await app_settings_service.practice()).model_dump()


@router.get("/journey-settings", response_model=JourneySettings)
async def get_journey_settings():
    """How Journey's 3D terrain is shaped, set on /admin."""
    return (await app_settings_service.journey()).model_dump()
