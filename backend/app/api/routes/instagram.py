from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_workspace_member
from app.core.config import settings
from app.core.security import encrypt_secret
from app.db.models import SocialAccount, User
from app.db.session import get_db

router = APIRouter(prefix="/integrations/instagram", tags=["integrations"])
_STATE_COOKIE = "anithium_ig_oauth_state"
_SCOPES = "instagram_business_basic,instagram_business_content_publish"


def _state_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.app_secret_key, salt="instagram-oauth-state-v1")


@router.get("/connect")
async def connect_instagram(
    workspace_id: UUID = Query(...),
    response: Response = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    if not settings.meta_app_id or not settings.meta_app_secret:
        raise HTTPException(status_code=503, detail="Instagram integration is not configured. Add Meta app credentials first.")
    await require_workspace_member(workspace_id, user, db)
    if not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Secure token encryption is not configured.")
    state = _state_serializer().dumps({"user_id": str(user.id), "workspace_id": str(workspace_id)})
    response.set_cookie(
        key=_STATE_COOKIE,
        value=state,
        max_age=600,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/api/v1/integrations/instagram",
    )
    params = {
        "client_id": settings.meta_app_id,
        "redirect_uri": settings.meta_redirect_uri,
        "response_type": "code",
        "scope": _SCOPES,
        "state": state,
        "enable_fb_login": "0",
        "force_authentication": "1",
    }
    return {"authorization_url": "https://www.instagram.com/oauth/authorize?" + urlencode(params)}


@router.get("/callback")
async def instagram_callback(
    request: Request,
    response: Response,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    cookie_state = request.cookies.get(_STATE_COOKIE)
    response.delete_cookie(
        key=_STATE_COOKIE,
        path="/api/v1/integrations/instagram",
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
    )
    if error:
        raise HTTPException(status_code=400, detail="Instagram authorization was not completed.")
    if not code or not state or not cookie_state or state != cookie_state:
        raise HTTPException(status_code=400, detail="Invalid Instagram authorization state.")
    try:
        state_data = _state_serializer().loads(state, max_age=600)
        workspace_id = UUID(state_data["workspace_id"])
        state_user_id = UUID(state_data["user_id"])
    except (BadSignature, SignatureExpired, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Instagram authorization state is invalid or expired.") from None
    if state_user_id != user.id:
        raise HTTPException(status_code=403, detail="Instagram authorization belongs to another user.")
    await require_workspace_member(workspace_id, user, db)
    if not settings.meta_app_id or not settings.meta_app_secret or not settings.app_encryption_key:
        raise HTTPException(status_code=503, detail="Instagram integration is not fully configured.")

    timeout = httpx.Timeout(15.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        token_response = await client.post(
            "https://api.instagram.com/oauth/access_token",
            data={
                "client_id": settings.meta_app_id,
                "client_secret": settings.meta_app_secret,
                "grant_type": "authorization_code",
                "redirect_uri": settings.meta_redirect_uri,
                "code": code,
            },
        )
        if token_response.is_error:
            raise HTTPException(status_code=502, detail="Instagram authorization code exchange failed.")
        token_data = token_response.json()
        short_token = token_data.get("access_token")
        if not isinstance(short_token, str) or not short_token:
            raise HTTPException(status_code=502, detail="Instagram did not return a valid access token.")

        long_response = await client.get(
            "https://graph.instagram.com/access_token",
            params={
                "grant_type": "ig_exchange_token",
                "client_secret": settings.meta_app_secret,
                "access_token": short_token,
            },
        )
        if long_response.is_error:
            raise HTTPException(status_code=502, detail="Instagram long-lived token exchange failed.")
        long_data = long_response.json()
        access_token = long_data.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise HTTPException(status_code=502, detail="Instagram did not return a long-lived access token.")

        profile_response = await client.get(
            "https://graph.instagram.com/me",
            params={"fields": "user_id,username", "access_token": access_token},
        )
        if profile_response.is_error:
            raise HTTPException(status_code=502, detail="Unable to retrieve the authorized Instagram profile.")
        profile = profile_response.json()

    provider_id = str(profile.get("user_id") or profile.get("id") or "")
    username = profile.get("username")
    if not provider_id or not isinstance(username, str) or not username:
        raise HTTPException(status_code=502, detail="Instagram profile response was incomplete.")

    expires_in = long_data.get("expires_in")
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(expires_in)) if isinstance(expires_in, (int, float)) else None
    result = await db.execute(
        select(SocialAccount).where(
            SocialAccount.workspace_id == workspace_id,
            SocialAccount.platform == "instagram",
            SocialAccount.provider_account_id == provider_id,
        )
    )
    account = result.scalar_one_or_none()
    encrypted = encrypt_secret(access_token)
    if account is None:
        account = SocialAccount(
            workspace_id=workspace_id,
            platform="instagram",
            provider_account_id=provider_id,
            account_name="@" + username,
            access_token_encrypted=encrypted,
            token_expires_at=expires_at,
            scopes=["instagram_business_basic", "instagram_business_content_publish"],
            status="active",
        )
        db.add(account)
    else:
        account.account_name = "@" + username
        account.access_token_encrypted = encrypted
        account.token_expires_at = expires_at
        account.scopes = ["instagram_business_basic", "instagram_business_content_publish"]
        account.status = "active"
    await db.commit()
    await db.refresh(account)
    return {
        "connected": True,
        "account": {
            "id": str(account.id),
            "platform": account.platform,
            "account_name": account.account_name,
            "status": account.status,
            "token_expires_at": account.token_expires_at.isoformat() if account.token_expires_at else None,
        },
        "message": "Instagram account connected successfully.",
    }
