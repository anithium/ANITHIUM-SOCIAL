from fastapi import APIRouter

from app.api.routes import activity, analytics, auth, facebook, instagram, linkedin, media, notifications, platforms, posts, publishing, social_accounts, workspaces, x

api_router = APIRouter(prefix="/api/v1")

api_router.include_router(auth.router)
api_router.include_router(workspaces.router)
api_router.include_router(posts.router)
api_router.include_router(publishing.router)
api_router.include_router(media.router)
api_router.include_router(social_accounts.router)
api_router.include_router(analytics.router)
api_router.include_router(notifications.router)
api_router.include_router(activity.router)
api_router.include_router(instagram.router)
api_router.include_router(facebook.router)
api_router.include_router(linkedin.router)
api_router.include_router(x.router)
api_router.include_router(platforms.router)


@api_router.get("/status", tags=["system"])
async def status() -> dict[str, str]:
    return {"status": "ok", "service": "anithium-social-api"}
