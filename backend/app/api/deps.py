from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decode_access_token
from app.db.models import User, WorkspaceMember
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


def cookie_request_origin_is_trusted(request: Request, frontend_url: str) -> bool:
    """Require exact origin validation for cookie-authenticated state changes.

    Safe HTTP methods do not mutate server state and may be initiated by normal
    browser navigations that omit the Origin header (for example, CSV downloads).
    """
    if request.method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return True
    return request.headers.get("origin") == frontend_url


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    bearer_token = credentials.credentials if credentials else None
    cookie_token = request.cookies.get(settings.auth_cookie_name)

    # Cookie-authenticated browser requests must originate from our configured UI.
    if not bearer_token and cookie_token:
        if not cookie_request_origin_is_trusted(request, settings.frontend_url):
            raise HTTPException(status_code=403, detail="Untrusted request origin")

    token = bearer_token or cookie_token
    user_id = decode_access_token(token) if token else None
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is unavailable",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def require_workspace_member(
    workspace_id: UUID,
    user: User,
    db: AsyncSession,
) -> WorkspaceMember:
    result = await db.execute(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id,
            WorkspaceMember.user_id == user.id,
        )
    )
    membership = result.scalar_one_or_none()
    if membership is None:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return membership


def workspace_role_allowed(role: str, allowed_roles: set[str]) -> bool:
    return role in allowed_roles


async def require_workspace_role(
    workspace_id: UUID,
    user: User,
    db: AsyncSession,
    allowed_roles: set[str],
) -> WorkspaceMember:
    membership = await require_workspace_member(workspace_id, user, db)
    if not workspace_role_allowed(membership.role, allowed_roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your workspace role does not allow this action",
        )
    return membership
