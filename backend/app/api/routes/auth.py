from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.rate_limit import limit_login_attempts, limit_registration_attempts
from app.core.security import create_access_token, create_refresh_token, hash_password, hash_refresh_token, verify_password
from app.db.models import RefreshToken, User, Workspace, WorkspaceMember
from app.db.session import get_db
from app.schemas.auth import LoginRequest, RegisterRequest, SessionResponse, UserResponse

router = APIRouter(prefix="/auth", tags=["authentication"])


def attach_auth_cookie(response: Response, user: User) -> None:
    token = create_access_token(user.id)
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/api/v1",
    )


async def issue_refresh_cookie(response: Response, user: User, db: AsyncSession) -> None:
    raw_token = create_refresh_token()
    now = datetime.now(timezone.utc)
    db.add(RefreshToken(user_id=user.id, token_hash=hash_refresh_token(raw_token), expires_at=now + timedelta(days=settings.refresh_token_expire_days)))
    await db.commit()
    response.set_cookie(key=settings.refresh_cookie_name, value=raw_token, max_age=settings.refresh_token_expire_days * 86400, httponly=True, secure=settings.auth_cookie_secure, samesite="lax", path="/api/v1/auth")


@router.post(
    "/register",
    response_model=SessionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_registration_attempts)],
)
async def register(
    payload: RegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> SessionResponse:
    email = str(payload.email).strip().lower()
    existing = await db.execute(select(User.id).where(User.email == email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    user = User(
        email=email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
    )
    workspace = Workspace(
        name=payload.workspace_name,
        slug=f"workspace-{uuid4().hex[:12]}",
        owner_id=user.id,
    )
    try:
        db.add(user)
        await db.flush()
        db.add(workspace)
        await db.flush()
        db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role="owner"))
        await db.commit()
        await db.refresh(user)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists") from None

    attach_auth_cookie(response, user)
    await issue_refresh_cookie(response, user, db)
    return SessionResponse(user=UserResponse.model_validate(user))


@router.post(
    "/login",
    response_model=SessionResponse,
    dependencies=[Depends(limit_login_attempts)],
)
async def login(
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> SessionResponse:
    email = str(payload.email).strip().lower()
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if (
        user is None
        or user.password_hash is None
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User account is disabled")

    attach_auth_cookie(response, user)
    await issue_refresh_cookie(response, user, db)
    return SessionResponse(user=UserResponse.model_validate(user))


@router.post("/refresh", response_model=SessionResponse)
async def refresh_session(request: Request, response: Response, db: AsyncSession = Depends(get_db)) -> SessionResponse:
    if request.headers.get("origin") != settings.frontend_url:
        raise HTTPException(status_code=403, detail="Untrusted request origin")
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Refresh session is missing")
    result = await db.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token), RefreshToken.revoked_at.is_(None)).with_for_update())
    stored = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if stored is None or stored.expires_at <= now:
        raise HTTPException(status_code=401, detail="Refresh session is invalid or expired")
    user = await db.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="User account is unavailable")
    stored.revoked_at = now
    next_token = create_refresh_token()
    db.add(RefreshToken(user_id=user.id, token_hash=hash_refresh_token(next_token), expires_at=now + timedelta(days=settings.refresh_token_expire_days)))
    await db.commit()
    attach_auth_cookie(response, user)
    response.set_cookie(key=settings.refresh_cookie_name, value=next_token, max_age=settings.refresh_token_expire_days * 86400, httponly=True, secure=settings.auth_cookie_secure, samesite="lax", path="/api/v1/auth")
    return SessionResponse(user=UserResponse.model_validate(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)) -> Response:
    raw_token = request.cookies.get(settings.refresh_cookie_name)
    if raw_token:
        result = await db.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw_token), RefreshToken.revoked_at.is_(None)))
        stored = result.scalar_one_or_none()
        if stored is not None:
            stored.revoked_at = datetime.now(timezone.utc)
            await db.commit()
    response.delete_cookie(key=settings.auth_cookie_name, path="/api/v1", httponly=True, secure=settings.auth_cookie_secure, samesite="lax")
    response.delete_cookie(key=settings.refresh_cookie_name, path="/api/v1/auth", httponly=True, secure=settings.auth_cookie_secure, samesite="lax")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response

@router.get("/me", response_model=UserResponse)
async def get_me(user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(user)
