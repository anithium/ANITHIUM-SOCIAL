from fastapi import APIRouter

from app.services.platform_registry import list_platform_definitions

router = APIRouter(prefix="/platforms", tags=["platforms"])


@router.get("")
async def get_platforms() -> list[dict[str, object]]:
    """Return supported and planned platform capabilities for the UI."""
    return list_platform_definitions()
